from __future__ import annotations

import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config import TrackCategory

_SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    category TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | processing | done | failed
    output_dir TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(file_hash, category)
);
CREATE INDEX IF NOT EXISTS idx_processed_hash ON processed_files(file_hash);
CREATE INDEX IF NOT EXISTS idx_processed_path ON processed_files(file_path);
CREATE INDEX IF NOT EXISTS idx_processed_status ON processed_files(status);
"""


@dataclass
class ProcessedRecord:
    id: int
    file_path: str
    file_hash: str
    category: str
    file_size: int
    mtime: float
    status: str
    output_dir: Optional[str]
    error: Optional[str]
    created_at: str
    updated_at: str


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(_SCHEMA)
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def compute_file_hash(path: Path, chunk_size: int = 1024 * 1024) -> str:
        """SHA-256 hash of file contents (streamed)."""
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def is_processed(self, file_hash: str, category: TrackCategory) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT status FROM processed_files WHERE file_hash = ? AND category = ?",
                    (file_hash, category.value),
                ).fetchone()
                if not row:
                    return False
                return row["status"] == "done"
            finally:
                conn.close()

    def get_by_hash(self, file_hash: str, category: TrackCategory) -> Optional[ProcessedRecord]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM processed_files WHERE file_hash = ? AND category = ?",
                    (file_hash, category.value),
                ).fetchone()
                return self._row_to_record(row) if row else None
            finally:
                conn.close()

    def get_by_path(self, file_path: str) -> Optional[ProcessedRecord]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM processed_files WHERE file_path = ? ORDER BY id DESC LIMIT 1",
                    (file_path,),
                ).fetchone()
                return self._row_to_record(row) if row else None
            finally:
                conn.close()

    def mark_processing(self, *, file_path: Path, file_hash: str, category: TrackCategory) -> int:
        now = _utc_now()
        stat = file_path.stat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO processed_files (file_path, file_hash, category, file_size, mtime, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'processing', ?, ?)
                    ON CONFLICT(file_hash, category) DO UPDATE SET
                        file_path=excluded.file_path,
                        file_size=excluded.file_size,
                        mtime=excluded.mtime,
                        status='processing',
                        error=NULL,
                        updated_at=excluded.updated_at
                    """,
                    (
                        str(file_path),
                        file_hash,
                        category.value,
                        stat.st_size,
                        stat.st_mtime,
                        now,
                        now,
                    ),
                )
                conn.commit()
                # For upsert, lastrowid may not be the existing row; fetch explicitly.
                row = conn.execute(
                    "SELECT id FROM processed_files WHERE file_hash = ? AND category = ?",
                    (file_hash, category.value),
                ).fetchone()
                return int(row["id"]) if row else int(cur.lastrowid)
            finally:
                conn.close()

    def mark_done(self, file_hash: str, category: TrackCategory, output_dir: str) -> None:
        now = _utc_now()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE processed_files
                    SET status='done', output_dir=?, error=NULL, updated_at=?
                    WHERE file_hash=? AND category=?
                    """,
                    (output_dir, now, file_hash, category.value),
                )
                conn.commit()
            finally:
                conn.close()

    def mark_failed(self, file_hash: str, category: TrackCategory, error: str) -> None:
        now = _utc_now()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE processed_files
                    SET status='failed', error=?, updated_at=?
                    WHERE file_hash=? AND category=?
                    """,
                    (error[:4000], now, file_hash, category.value),
                )
                conn.commit()
            finally:
                conn.close()

    def list_recent(self, limit: int = 50) -> list[ProcessedRecord]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM processed_files ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [self._row_to_record(r) for r in rows]
            finally:
                conn.close()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ProcessedRecord:
        return ProcessedRecord(
            id=int(row["id"]),
            file_path=str(row["file_path"]),
            file_hash=str(row["file_hash"]),
            category=str(row["category"]),
            file_size=int(row["file_size"]),
            mtime=float(row["mtime"]),
            status=str(row["status"]),
            output_dir=row["output_dir"],
            error=row["error"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


FOLDER_DB_NAME = ".pipeline_state/processed_files.sqlite3"


def default_db_path(base_sync_dir: Path) -> Path:
    # Keep DB near the output so it travels with the project workspace logically,
    # but out of the watched input folders.
    return base_sync_dir / FOLDER_DB_NAME
