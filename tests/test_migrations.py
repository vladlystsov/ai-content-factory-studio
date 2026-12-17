from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app.db.models import Base

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_TABLES = {
    "users",
    "sessions",
    "oauth_tokens",
    "oauth_states",
    "workspaces",
    "projects",
    "assets",
    "tracks",
    "jobs",
}


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_alembic_upgrade_matches_models_and_downgrades(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'migrated.sqlite3').as_posix()}"
    cfg = _config(url)
    command.upgrade(cfg, "head")

    engine = create_engine(url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert tables == EXPECTED_TABLES

    project_columns = {col["name"] for col in inspector.get_columns("projects")}
    assert {
        "drive_folder_id",
        "manifest_drive_file_id",
        "manifest_revision",
        "synced_revision",
        "sync_status",
        "last_synced_at",
        "remote_files_json",
    } <= project_columns
    session_indexes = {idx["name"] for idx in inspector.get_indexes("sessions")}
    assert {"ix_sessions_token_hash", "ix_sessions_user_id"} <= session_indexes

    # The migration and the SQLAlchemy models must not drift apart.
    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        diff = compare_metadata(context, Base.metadata)
    assert diff == []
    engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(url)
    tables_after = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert tables_after == set()
    engine.dispose()
