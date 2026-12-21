from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any
from urllib.request import Request

import pytest

import app.assets.library as library_module
from app.assets.library import LibraryError, fetch_bytes, parse_manifest
from tests.helpers import fake_client

BASE_URL = "https://library.test/manifest.json"


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._stream = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class FakeRemote:
    """Offline stand-in for urllib.request.urlopen used by LibraryService."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.calls: list[str] = []
        self.fail: set[str] = set()

    def __call__(self, request: Request, timeout: float = 0.0) -> _FakeResponse:
        url = request.full_url if isinstance(request, Request) else str(request)
        self.calls.append(url)
        if url in self.fail or "*" in self.fail:
            raise OSError("network disabled in tests")
        if url not in self.files:
            raise OSError(f"404 {url}")
        return _FakeResponse(self.files[url])


def _manifest(assets: list[Any], *, name: str = "Test Library") -> bytes:
    return json.dumps(
        {"version": 1, "name": name, "assets": assets}, ensure_ascii=False
    ).encode("utf-8")


def _sound(
    asset_id: str,
    digest: str,
    *,
    file: str = "audio/sound.wav",
    url: str = "files/sound.wav",
    size: int = 10,
    **overrides: Any,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": asset_id,
        "name": asset_id.title(),
        "category": "sounds",
        "kind": "audio",
        "file": file,
        "url": url,
        "bytes": size,
        "sha256": digest,
        "license": "CC0",
    }
    data.update(overrides)
    return data


def test_parse_manifest_filters_unsafe_and_invalid_entries() -> None:
    raw = _manifest(
        [
            _sound(
                "good-sound",
                "a" * 64,
                license="cc0",
                author="Author",
                duration_sec=1.5,
            ),
            {
                "id": "good-font",
                "name": "Font",
                "category": "fonts",
                "file": "fonts/font.ttf",
                "bytes": 0,
                "sha256": "b" * 64,
                "license": "OFL-1.1",
            },
            _sound("good-effect", "c" * 64, category="effects", license="CC0-1.0"),
            _sound("bad-license", "d" * 64, license="CC-BY-NC-4.0"),
            _sound("bad-sha", "not-a-hash"),
            _sound("bad-path", "e" * 64, file="../secret.wav"),
            _sound("bad-url", "e" * 64, url="file:///C:/secret.wav"),
            _sound("bad-category", "f" * 64, category="stickers"),
            _sound("bad-kind", "1" * 64, category="fonts", kind="audio"),
            _sound("bad-effect-kind", "1" * 64, category="effects", kind="video"),
            _sound("good-sound", "2" * 64, name="Duplicate"),
            "not-an-object",
        ]
    )
    manifest, skipped = parse_manifest(raw)
    assert [asset.id for asset in manifest.assets] == [
        "good-sound",
        "good-font",
        "good-effect",
    ]
    assert skipped == 9
    assert manifest.name == "Test Library"
    assert manifest.assets[0].license == "CC0"
    assert manifest.assets[0].resolved_kind == "audio"
    assert manifest.assets[0].duration_sec == 1.5
    assert manifest.assets[1].resolved_kind == "font"
    assert manifest.assets[2].license == "CC0-1.0"
    assert manifest.assets[2].resolved_kind == "audio"

    # UTF-8 BOM (common on Windows) must not break manifest parsing.
    with_bom = b"\xef\xbb\xbf" + raw
    manifest_bom, skipped_bom = parse_manifest(with_bom)
    assert [asset.id for asset in manifest_bom.assets] == [asset.id for asset in manifest.assets]
    assert skipped_bom == skipped


def test_parse_manifest_rejects_malformed_documents() -> None:
    for raw in (b"not json", b"[]", b'{"assets": "nope"}'):
        with pytest.raises(LibraryError) as excinfo:
            parse_manifest(raw)
        assert excinfo.value.code == "library_manifest_invalid"


def test_catalog_requires_auth_and_reports_unconfigured(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        unauth = client.get("/api/library/assets/catalog")
        assert unauth.status_code == 401
        assert unauth.json()["detail"]["code"] == "auth_required"

        assert client.post("/api/auth/local").status_code == 200
        catalog = client.get("/api/library/assets/catalog")
        assert catalog.status_code == 200, catalog.text
        assert catalog.json() == {
            "configured": False,
            "name": "",
            "version": 0,
            "source": "none",
            "stale": False,
            "skipped": 0,
            "assets": [],
        }
        missing = client.post("/api/library/assets/anything/download")
        assert missing.status_code == 503
        assert missing.json()["detail"]["code"] == "library_not_configured"
        assert client.post("/api/library/assets/anything/download").status_code != 200


def test_catalog_download_verifies_sha256_and_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "ws"
    payload = b"RIFF--fake-audio-payload-0123456789"
    digest = hashlib.sha256(payload).hexdigest()
    raw = _manifest(
        [
            _sound(
                "click",
                digest,
                name="Click",
                file="audio/My Click (1).wav",
                url="files/click.wav",
                size=len(payload),
                duration_sec=0.4,
                author="Unit Test",
                source="https://library.test/source/click",
            ),
            _sound("bad-sha", "0" * 64, url="files/click.wav", size=len(payload)),
            _sound("bad-size", digest, url="files/click.wav", size=len(payload) + 10),
            _sound("nc", digest, license="CC-BY-4.0"),
        ]
    )
    remote = FakeRemote(
        {
            BASE_URL: raw,
            "https://library.test/files/click.wav": payload,
        }
    )
    monkeypatch.setattr(library_module, "urlopen", remote)
    with fake_client(workspace, asset_manifest_url=BASE_URL) as (client, _oauth, _drive):
        assert client.get("/api/library/assets/catalog").status_code == 401
        assert client.post("/api/auth/local").status_code == 200

        catalog = client.get("/api/library/assets/catalog")
        assert catalog.status_code == 200, catalog.text
        body = catalog.json()
        assert body["configured"] is True
        assert body["name"] == "Test Library"
        assert body["version"] == 1
        assert body["source"] == "remote"
        assert body["stale"] is False
        assert body["skipped"] == 1
        by_id = {asset["id"]: asset for asset in body["assets"]}
        assert set(by_id) == {"click", "bad-sha", "bad-size"}
        assert by_id["click"]["cached"] is False
        assert by_id["click"]["kind"] == "audio"
        assert by_id["click"]["license"] == "CC0"
        assert by_id["click"]["author"] == "Unit Test"
        assert by_id["click"]["duration_sec"] == 0.4
        assert by_id["click"]["sha256"] == digest
        assert (workspace / "cache" / "assets" / "manifest.json").is_file()
        assert remote.calls == [BASE_URL]

        # Fresh local manifest cache avoids another remote manifest request.
        again = client.get("/api/library/assets/catalog")
        assert again.status_code == 200
        assert again.json()["source"] == "cache"
        assert remote.calls == [BASE_URL]

        # Uncached files cannot be served before an explicit download.
        missing_file = client.get("/api/library/assets/click/file")
        assert missing_file.status_code == 404
        assert missing_file.json()["detail"]["code"] == "library_asset_not_cached"

        download = client.post("/api/library/assets/click/download")
        assert download.status_code == 200, download.text
        downloaded = download.json()
        assert downloaded["downloaded"] is True
        assert downloaded["bytes"] == len(payload)
        assert downloaded["file_url"] == "/api/library/assets/click/file"
        assert downloaded["asset"]["cached"] is True
        assert remote.calls[-1] == "https://library.test/files/click.wav"

        cached_file = workspace / "cache" / "assets" / digest / "My_Click_1_.wav"
        assert cached_file.is_file()
        assert cached_file.read_bytes() == payload

        # Repeated download is served from cache without network access.
        calls_before = len(remote.calls)
        second = client.post("/api/library/assets/click/download")
        assert second.status_code == 200
        assert second.json()["downloaded"] is False
        assert len(remote.calls) == calls_before

        file_resp = client.get("/api/library/assets/click/file")
        assert file_resp.status_code == 200
        assert file_resp.content == payload
        assert file_resp.headers["cache-control"] == "private, max-age=86400"
        assert file_resp.headers["content-type"].startswith("audio/")

        refreshed = client.get("/api/library/assets/catalog").json()
        cached_map = {asset["id"]: asset["cached"] for asset in refreshed["assets"]}
        assert cached_map == {"click": True, "bad-sha": False, "bad-size": False}

        bad_sha = client.post("/api/library/assets/bad-sha/download")
        assert bad_sha.status_code == 422
        assert bad_sha.json()["detail"]["code"] == "library_sha256_mismatch"
        assert not (workspace / "cache" / "assets" / ("0" * 64)).exists()

        bad_size = client.post("/api/library/assets/bad-size/download")
        assert bad_size.status_code == 422
        assert bad_size.json()["detail"]["code"] == "library_size_mismatch"

        unknown = client.post("/api/library/assets/nope/download")
        assert unknown.status_code == 404
        assert unknown.json()["detail"]["code"] == "library_asset_not_found"

        # Entries dropped by manifest validation are not downloadable either.
        skipped = client.post("/api/library/assets/nc/download")
        assert skipped.status_code == 404
        assert skipped.json()["detail"]["code"] == "library_asset_not_found"

        # Failed downloads never leave temporary .part files behind.
        assert list((workspace / "cache" / "assets").rglob("*.part")) == []
        assert list((workspace / "cache" / "assets").rglob("*.tmp")) == []


def test_catalog_falls_back_to_stale_cache_and_honours_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "ws"
    payload = b"tiny-audio"
    digest = hashlib.sha256(payload).hexdigest()
    raw = _manifest([_sound("tiny", digest, size=len(payload))])
    remote = FakeRemote(
        {
            BASE_URL: raw,
            "https://library.test/files/sound.wav": payload,
        }
    )
    monkeypatch.setattr(library_module, "urlopen", remote)
    with fake_client(workspace, asset_manifest_url=BASE_URL) as (client, _oauth, _drive):
        assert client.post("/api/auth/local").status_code == 200
        first = client.get("/api/library/assets/catalog")
        assert first.status_code == 200
        assert first.json()["source"] == "remote"

        meta_path = workspace / "cache" / "assets" / "manifest.meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["fetched_at"] = 0.0
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        remote.fail.add(BASE_URL)

        stale = client.get("/api/library/assets/catalog")
        assert stale.status_code == 200, stale.text
        stale_body = stale.json()
        assert stale_body["source"] == "cache"
        assert stale_body["stale"] is True
        assert [asset["id"] for asset in stale_body["assets"]] == ["tiny"]

        # Download still works from the cached manifest while the remote manifest is down.
        download = client.post("/api/library/assets/tiny/download")
        assert download.status_code == 200, download.text
        assert download.json()["downloaded"] is True

        # refresh=true tries the remote even if the local meta says it is fresh.
        remote.fail.discard(BASE_URL)
        meta["fetched_at"] = time.time()
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        calls_before = len(remote.calls)
        refreshed = client.get("/api/library/assets/catalog", params={"refresh": "true"})
        assert refreshed.status_code == 200
        assert refreshed.json()["source"] == "remote"
        assert refreshed.json()["stale"] is False
        assert len(remote.calls) == calls_before + 1


def test_manifest_errors_and_size_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "ws"
    remote = FakeRemote({})
    monkeypatch.setattr(library_module, "urlopen", remote)
    with fake_client(workspace, asset_manifest_url=BASE_URL) as (client, _oauth, _drive):
        assert client.post("/api/auth/local").status_code == 200

        unavailable = client.get("/api/library/assets/catalog")
        assert unavailable.status_code == 502
        assert unavailable.json()["detail"]["code"] == "library_manifest_unavailable"

        remote.files[BASE_URL] = b"{not json"
        invalid = client.get("/api/library/assets/catalog")
        assert invalid.status_code == 502
        assert invalid.json()["detail"]["code"] == "library_manifest_invalid"
        assert not (workspace / "cache" / "assets" / "manifest.json").exists()

        remote.files["https://library.test/big.json"] = b"x" * 64
        with pytest.raises(LibraryError) as excinfo:
            fetch_bytes("https://library.test/big.json", max_bytes=16)
        assert excinfo.value.code == "library_file_too_large"
