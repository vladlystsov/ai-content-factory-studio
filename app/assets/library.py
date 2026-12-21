from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.config import Settings

# Strict license allowlist: only public-domain / permissive assets may enter
# the shared library cache (Concat-inspired manifest mechanic, original code).
ALLOWED_LICENSES = frozenset({"CC0", "CC0-1.0", "OFL-1.0", "OFL-1.1", "Apache-2.0"})
LICENSE_ALIASES = {
    "cc0": "CC0",
    "cc0-1.0": "CC0-1.0",
    "ofl-1.0": "OFL-1.0",
    "ofl-1.1": "OFL-1.1",
    "apache-2.0": "Apache-2.0",
}
ALLOWED_KINDS = frozenset({"audio", "font", "video", "image"})
CATEGORY_KINDS: dict[str, str] = {
    "sounds": "audio",
    "music": "audio",
    "effects": "audio",
    "fonts": "font",
    "video": "video",
    "image": "image",
}
ASSET_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
SAFE_NAME_PATTERN = re.compile(r"[^A-Za-z0-9._-]+")

MAX_MANIFEST_BYTES = 1_000_000
MAX_LIBRARY_ASSET_BYTES = 200 * 1024 * 1024
CHUNK_SIZE = 256 * 1024
MANIFEST_TTL_SEC = 600.0

_DOWNLOAD_LOCKS_GUARD = threading.Lock()
_DOWNLOAD_LOCKS: dict[str, threading.Lock] = {}


def _download_lock(key: str) -> threading.Lock:
    with _DOWNLOAD_LOCKS_GUARD:
        lock = _DOWNLOAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _DOWNLOAD_LOCKS[key] = lock
        return lock


class LibraryError(Exception):
    """Domain error for the asset library (mapped to API errors by the router)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class LibraryAsset(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    category: str
    kind: str | None = None
    file: str
    url: str | None = None
    bytes: int = Field(default=0, ge=0)
    sha256: str
    license: str
    source: str = ""
    author: str = ""
    description: str = ""
    duration_sec: float | None = Field(default=None, ge=0)
    preview_url: str | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        clean = value.strip()
        if not ASSET_ID_PATTERN.match(clean):
            raise ValueError("invalid asset id")
        return clean

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("asset name is empty")
        return clean[:160]

    @field_validator("category")
    @classmethod
    def _validate_category(cls, value: str) -> str:
        clean = value.strip().lower()
        if clean not in CATEGORY_KINDS:
            raise ValueError("unknown category")
        return clean

    @field_validator("kind")
    @classmethod
    def _validate_kind(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip().lower()
        if clean not in ALLOWED_KINDS:
            raise ValueError("unknown kind")
        return clean

    @field_validator("file")
    @classmethod
    def _validate_file(cls, value: str) -> str:
        clean = value.strip().replace("\\", "/")
        if not clean or clean.startswith("/") or ".." in clean.split("/"):
            raise ValueError("invalid relative file path")
        if any(ord(ch) < 32 for ch in clean):
            raise ValueError("invalid characters in file path")
        return clean

    @field_validator("url", "preview_url")
    @classmethod
    def _validate_optional_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip()
        if not clean:
            return None
        parsed = urlparse(clean)
        if parsed.scheme and parsed.scheme not in ("http", "https"):
            raise ValueError("unsupported url scheme")
        return clean

    @field_validator("sha256")
    @classmethod
    def _validate_sha256(cls, value: str) -> str:
        clean = value.strip().lower()
        if not SHA256_PATTERN.match(clean):
            raise ValueError("invalid sha256")
        return clean

    @field_validator("license")
    @classmethod
    def _validate_license(cls, value: str) -> str:
        clean = value.strip()
        normalized = LICENSE_ALIASES.get(clean.lower())
        if normalized is None or normalized not in ALLOWED_LICENSES:
            raise ValueError("license_not_allowed")
        return normalized

    @property
    def resolved_kind(self) -> str:
        kind = self.kind or CATEGORY_KINDS[self.category]
        if self.category == "fonts" and kind != "font":
            raise ValueError("fonts category requires kind=font")
        if self.category in ("sounds", "music", "effects") and kind != "audio":
            raise ValueError("audio category requires kind=audio")
        if kind not in ALLOWED_KINDS:
            raise ValueError("unknown kind")
        return kind

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "kind": self.resolved_kind,
            "file": self.file,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "license": self.license,
            "author": self.author,
            "source": self.source,
            "description": self.description,
            "duration_sec": self.duration_sec,
        }


class LibraryManifest(BaseModel):
    version: int = 1
    name: str = "Asset Library"
    assets: list[LibraryAsset] = Field(default_factory=list)


def parse_manifest(raw: bytes) -> tuple[LibraryManifest, int]:
    """Parse manifest entries, skipping any entry that fails validation.

    Invalid licenses, bad sha256 values, path traversal attempts or unknown
    categories are dropped entirely; the returned counter reports how many.
    """
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LibraryError("library_manifest_invalid", f"Манифест библиотеки не является JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise LibraryError("library_manifest_invalid", "Манифест библиотеки должен быть JSON-объектом")
    raw_assets = payload.get("assets", [])
    if not isinstance(raw_assets, list):
        raise LibraryError("library_manifest_invalid", "Поле assets манифеста должно быть списком")
    version = payload.get("version", 1)
    name = payload.get("name", "Asset Library")
    manifest = LibraryManifest(
        version=version if isinstance(version, int) else 1,
        name=name.strip() if isinstance(name, str) and name.strip() else "Asset Library",
    )
    seen: set[str] = set()
    skipped = 0
    for item in raw_assets:
        if not isinstance(item, dict):
            skipped += 1
            continue
        try:
            entry = LibraryAsset.model_validate(item)
            _ = entry.resolved_kind
        except (ValidationError, ValueError):
            skipped += 1
            continue
        if entry.id in seen:
            skipped += 1
            continue
        seen.add(entry.id)
        manifest.assets.append(entry)
    return manifest, skipped


def fetch_bytes(url: str, *, max_bytes: int, timeout: float = 20.0) -> bytes:
    req = Request(url, headers={"User-Agent": "acf-studio/1.0 (asset-library)"})
    try:
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL comes from trusted settings
            data = resp.read(max_bytes + 1)
    except OSError as exc:
        raise LibraryError(
            "library_manifest_unavailable", f"Не удалось загрузить манифест библиотеки: {exc}"
        ) from exc
    if len(data) > max_bytes:
        raise LibraryError("library_file_too_large", "Манифест библиотеки превышает допустимый размер")
    return data


def stream_to_file(url: str, destination: Path, *, max_bytes: int, timeout: float = 60.0) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    req = Request(url, headers={"User-Agent": "acf-studio/1.0 (asset-library)"})
    try:
        with urlopen(req, timeout=timeout) as resp, destination.open("wb") as handle:  # noqa: S310
            while True:
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise LibraryError(
                        "library_file_too_large", "Файл библиотеки превышает допустимый размер"
                    )
                digest.update(chunk)
                handle.write(chunk)
    except LibraryError:
        raise
    except OSError as exc:
        raise LibraryError("library_download_failed", f"Не удалось скачать ассет: {exc}") from exc
    return size, digest.hexdigest()


class LibraryService:
    """Manifest-driven asset catalog with lazy, sha256-verified on-disk cache.

    Layout: `<workspace>/cache/assets/manifest.json` + `manifest.meta.json`
    and `<workspace>/cache/assets/<sha256>/<filename>` for downloaded files.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def manifest_url(self) -> str | None:
        raw = (self.settings.asset_manifest_url or "").strip()
        return raw or None

    @property
    def cache_root(self) -> Path:
        return self.settings.workspace_root / "cache" / "assets"

    @property
    def manifest_path(self) -> Path:
        return self.cache_root / "manifest.json"

    @property
    def manifest_meta_path(self) -> Path:
        return self.cache_root / "manifest.meta.json"

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def _read_cached_manifest(self) -> tuple[bytes, dict[str, Any]] | None:
        if not self.manifest_path.is_file() or not self.manifest_meta_path.is_file():
            return None
        try:
            raw = self.manifest_path.read_bytes()
            meta = json.loads(self.manifest_meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(meta, dict) or meta.get("url") != self.manifest_url:
            return None
        return raw, meta

    def _write_cached_manifest(self, raw: bytes) -> None:
        meta = {"url": self.manifest_url, "fetched_at": time.time()}
        self._atomic_write(self.manifest_path, raw)
        self._atomic_write(self.manifest_meta_path, json.dumps(meta).encode("utf-8"))

    def _load_manifest(self, *, refresh: bool = False) -> tuple[LibraryManifest, str, bool, int]:
        url = self.manifest_url
        if not url:
            raise LibraryError(
                "library_not_configured",
                "Библиотека ассетов не настроена: укажите ACF_ASSET_MANIFEST_URL",
            )
        cached = self._read_cached_manifest()
        fresh = bool(
            cached
            and time.time() - float(cached[1].get("fetched_at") or 0.0) < MANIFEST_TTL_SEC
        )
        if cached and fresh and not refresh:
            manifest, skipped = parse_manifest(cached[0])
            return manifest, "cache", False, skipped
        try:
            raw = fetch_bytes(url, max_bytes=MAX_MANIFEST_BYTES)
        except LibraryError:
            if cached is None:
                raise
            manifest, skipped = parse_manifest(cached[0])
            return manifest, "cache", True, skipped
        manifest, skipped = parse_manifest(raw)
        self._write_cached_manifest(raw)
        return manifest, "remote", False, skipped

    def catalog(self, *, refresh: bool = False) -> dict[str, Any]:
        if not self.manifest_url:
            return {
                "configured": False,
                "name": "",
                "version": 0,
                "source": "none",
                "stale": False,
                "skipped": 0,
                "assets": [],
            }
        manifest, source, stale, skipped = self._load_manifest(refresh=refresh)
        assets: list[dict[str, Any]] = []
        for entry in manifest.assets:
            data = entry.public_dict()
            data["cached"] = self.is_cached(entry)
            assets.append(data)
        return {
            "configured": True,
            "name": manifest.name,
            "version": manifest.version,
            "source": source,
            "stale": stale,
            "skipped": skipped,
            "assets": assets,
        }

    def find(self, asset_id: str) -> LibraryAsset:
        manifest, _source, _stale, _skipped = self._load_manifest()
        for entry in manifest.assets:
            if entry.id == asset_id:
                return entry
        raise LibraryError(
            "library_asset_not_found", f"Ассет «{asset_id}» не найден в манифесте библиотеки"
        )

    def cache_file(self, entry: LibraryAsset) -> Path:
        raw_name = PurePosixPath(entry.file).name or entry.id
        safe_name = SAFE_NAME_PATTERN.sub("_", raw_name).strip("._") or entry.id
        return self.cache_root / entry.sha256 / safe_name

    def is_cached(self, entry: LibraryAsset) -> bool:
        path = self.cache_file(entry)
        if not path.is_file():
            return False
        try:
            size = path.stat().st_size
        except OSError:
            return False
        if entry.bytes > 0:
            return size == entry.bytes
        return size > 0

    def resolve_url(self, entry: LibraryAsset) -> str:
        base = self.manifest_url or ""
        target = urljoin(base, entry.url or entry.file)
        parsed = urlparse(target)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise LibraryError("library_download_failed", "Недопустимый URL ассета в манифесте")
        return target

    def ensure_downloaded(self, entry: LibraryAsset) -> tuple[Path, bool]:
        destination = self.cache_file(entry)
        lock = _download_lock(str(destination))
        with lock:
            if self.is_cached(entry):
                return destination, False
            url = self.resolve_url(entry)
            destination.parent.mkdir(parents=True, exist_ok=True)
            tmp = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
            cap = MAX_LIBRARY_ASSET_BYTES
            if entry.bytes > 0:
                cap = min(cap, entry.bytes)
            try:
                size, digest = stream_to_file(url, tmp, max_bytes=cap)
                if size == 0:
                    raise LibraryError("library_download_failed", "Скачанный файл пустой")
                if entry.bytes > 0 and size != entry.bytes:
                    raise LibraryError(
                        "library_size_mismatch",
                        f"Размер файла «{entry.name}» не совпадает с манифестом ({size} ≠ {entry.bytes})",
                    )
                if digest != entry.sha256:
                    raise LibraryError(
                        "library_sha256_mismatch",
                        f"SHA-256 файла «{entry.name}» не совпадает с манифестом",
                    )
                os.replace(tmp, destination)
            except BaseException:
                tmp.unlink(missing_ok=True)
                with contextlib.suppress(OSError):
                    destination.parent.rmdir()
                raise
            tmp.unlink(missing_ok=True)
            return destination, True
