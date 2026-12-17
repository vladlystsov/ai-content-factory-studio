from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.assets.service import (
    asset_project_rel_path,
    infer_kind_and_mime,
    sanitize_filename,
)
from app.db.models import Asset, Track
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _login_and_project(client: Any, name: str = "M2 Project") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload(
    client: Any,
    project_id: str,
    *,
    filename: str = "clicks.wav",
    data: bytes | None = None,
    content_type: str = "audio/wav",
    **form: str,
) -> Any:
    payload = data if data is not None else (FIXTURES / "clicks.wav").read_bytes()
    return client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": (filename, payload, content_type)},
        data=form,
    )


def _manifest(client: Any, project_id: str) -> dict[str, Any]:
    response = client.get(f"/api/projects/{project_id}")
    assert response.status_code == 200, response.text
    return response.json()["manifest"]


def test_sanitize_filename_and_kind_inference(tmp_path: Path) -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename(r"C:\Music\My Track (final).MP3") == "My Track (final).MP3"
    assert sanitize_filename("   ") == "file"
    assert sanitize_filename("без расширения") == "без расширения"
    assert len(sanitize_filename("a" * 300 + ".wav")) == 120

    assert infer_kind_and_mime("track.wav", content_type="audio/wav") == ("audio", "audio/wav")
    assert infer_kind_and_mime("clip.MP4", content_type="video/mp4") == ("video", "video/mp4")
    assert infer_kind_and_mime("font.woff2", content_type="font/woff2") == ("font", "font/woff2")
    assert infer_kind_and_mime("track.mp3", content_type="application/octet-stream") == (
        "audio",
        "audio/mpeg",
    )
    assert infer_kind_and_mime("font.ttf", content_type="application/octet-stream") == (
        "font",
        "font/ttf",
    )
    assert infer_kind_and_mime("track.mp3", content_type="text/plain") == ("audio", "audio/mpeg")
    assert asset_project_rel_path("u1", "p1", "u1/projects/p1/audio/a.wav") == "audio/a.wav"
    assert asset_project_rel_path("u1", "p1", r"u1\projects\p1\audio\a.wav") == "audio/a.wav"
    assert asset_project_rel_path("u1", "p1", "u9/projects/p1/audio/a.wav") == (
        "u9/projects/p1/audio/a.wav"
    )
    assert asset_project_rel_path("u2", "p1", "u1/projects/p1/audio/a.wav") == (
        "u1/projects/p1/audio/a.wav"
    )

    import pytest

    for name, kwargs in [
        ("unknown.xyz", {}),
        ("noext", {}),
        ("track.wav", {"kind": "video"}),
        ("track.wav", {"kind": "bogus"}),
    ]:
        with pytest.raises(ValueError):
            infer_kind_and_mime(name, **kwargs)  # type: ignore[arg-type]


def test_upload_dedupe_cache_repair_and_manifest(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        data = (FIXTURES / "clicks.wav").read_bytes()

        uploaded = _upload(client, project_id)
        assert uploaded.status_code == 201, uploaded.text
        body = uploaded.json()
        asset = body["asset"]
        assert body["deduped"] is False
        assert asset["kind"] == "audio"
        assert asset["role"] == "source"
        assert asset["original_name"] == "clicks.wav"
        assert asset["mime"] == "audio/wav"
        assert asset["path"] == "audio/clicks.wav"
        assert asset["size_bytes"] == len(data)
        assert asset["duration_sec"] == 12.0
        assert asset["status"] == "ready"
        assert asset["meta"]["sample_rate"] == 44100
        assert asset["meta"]["channels"] == 1
        assert asset["meta"]["has_audio"] is True
        assert len(asset["sha256"]) == 64
        assert body["sync"]["status"] == "local"
        local_file = workspace / asset["local_path"]
        assert local_file.read_bytes() == data
        cache_file = workspace / "cache" / asset["sha256"]
        assert cache_file.is_file()
        assert cache_file.read_bytes() == data
        # Temp uploads are cleaned up.
        assert not list((local_file.parent.parent / ".uploads").glob("*.part"))

        manifest = body["manifest"]
        assert [ref["id"] for ref in manifest["assets"]] == [asset["id"]]
        assert manifest["assets"][0]["path"] == "audio/clicks.wav"
        assert manifest["assets"][0]["kind"] == "audio"
        assert manifest["assets"][0]["sha256"] == asset["sha256"]
        assert "project_path" not in manifest["assets"][0].get("meta", {})

        # Same bytes again -> deduped, same asset, cache remains, no extra manifest entry.
        revision_before = manifest["revision"]
        duplicate = _upload(client, project_id, filename="renamed.wav")
        assert duplicate.status_code == 200, duplicate.text
        dup_body = duplicate.json()
        assert dup_body["deduped"] is True
        assert dup_body["asset"]["id"] == asset["id"]
        assert dup_body["manifest"]["revision"] == revision_before
        assert len(dup_body["manifest"]["assets"]) == 1

        # Delete local file, re-upload same bytes -> restored from cache.
        local_file.unlink()
        repaired = _upload(client, project_id)
        assert repaired.status_code == 200
        assert repaired.json()["deduped"] is True
        assert local_file.is_file()
        assert local_file.read_bytes() == data

        listing = client.get(f"/api/projects/{project_id}/assets")
        assert listing.status_code == 200
        assert [item["id"] for item in listing.json()["assets"]] == [asset["id"]]

        # Stream returns the stored file.
        stream = client.get(f"/api/assets/{asset['id']}/stream")
        assert stream.status_code == 200
        assert stream.content == data
        assert stream.headers["content-type"].startswith("audio/wav")

        # Delete removes DB row, file and manifest entry.
        deleted = client.delete(f"/api/assets/{asset['id']}")
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["deleted"] is True
        assert not local_file.exists()
        assert _manifest(client, project_id)["assets"] == []
        assert client.get(f"/api/assets/{asset['id']}/stream").status_code == 404
        assert client.delete(f"/api/assets/{asset['id']}").status_code == 404


def test_upload_second_file_with_same_name_gets_unique_path(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)

        first = _upload(client, project_id)
        second = _upload(client, project_id, data=b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 40)

        assert first.status_code == 201
        assert second.status_code == 201
        second_asset = second.json()["asset"]
        # Unknown/partial wav content falls back without crashing; path must not overwrite first.
        assert second_asset["path"].startswith("audio/clicks__")
        assert second_asset["path"].endswith(".wav")
        manifest = second.json()["manifest"]
        assert len(manifest["assets"]) == 2


def test_upload_validation_errors_and_auth(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True, max_upload_bytes=64) as (
        client,
        _oauth,
        _drive,
    ):
        assert _upload(client, "missing").status_code == 401

        _user_id, project_id = _login_and_project(client)
        client.post("/api/auth/logout")

        unauth = _upload(client, project_id)
        assert unauth.status_code == 401
        assert unauth.json()["detail"]["code"] == "auth_required"

        assert client.post("/api/auth/local").status_code == 200

        bad_ext = _upload(client, project_id, filename="notes.exe", content_type="application/x-msdownload")
        assert bad_ext.status_code == 400
        assert bad_ext.json()["detail"]["code"] == "invalid_asset"

        mismatch = _upload(client, project_id, filename="track.wav", kind="video")
        assert mismatch.status_code == 400
        assert mismatch.json()["detail"]["code"] == "invalid_asset"

        empty = _upload(client, project_id, filename="empty.wav", data=b"")
        assert empty.status_code == 400
        assert empty.json()["detail"]["code"] == "invalid_asset"

        too_big = _upload(client, project_id, filename="big.wav", data=b"x" * 128)
        assert too_big.status_code == 400
        assert too_big.json()["detail"]["code"] == "invalid_asset"
        assert not list((workspace / "cache").glob("*")) if (workspace / "cache").exists() else True

        bad_role = _upload(client, project_id, filename="x.wav", data=b"tiny", role="nonsense")
        assert bad_role.status_code == 400
        assert bad_role.json()["detail"]["code"] == "invalid_asset"

        missing_project = _upload(client, "does-not-exist", filename="x.wav", data=b"tiny")
        assert missing_project.status_code == 404


def test_image_upload_and_stream_missing_file(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        uploaded = _upload(client, project_id, filename="cover.png", data=png, content_type="image/png")
        assert uploaded.status_code == 201, uploaded.text
        asset = uploaded.json()["asset"]
        assert asset["kind"] == "image"
        assert asset["path"] == "images/cover.png"
        assert asset["meta"]["source"] == "none"
        assert any("ffprobe" in warning for warning in asset["meta"]["warnings"])

        (workspace / asset["local_path"]).unlink()
        stream = client.get(f"/api/assets/{asset['id']}/stream")
        assert stream.status_code == 404
        assert stream.json()["detail"]["code"] == "asset_file_missing"


def test_track_create_requires_audio_asset_in_same_project(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        _uid2, other_project = _login_and_project(client, "Other")

        image = _upload(client, project_id, filename="cover.png", data=b"pngdata", content_type="image/png").json()["asset"]
        response = client.post(f"/api/projects/{project_id}/tracks", json={"asset_id": image["id"]})
        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "invalid_track"

        audio = _upload(client, project_id).json()["asset"]
        wrong_project = client.post(
            f"/api/projects/{other_project}/tracks", json={"asset_id": audio["id"]}
        )
        assert wrong_project.status_code == 400
        assert wrong_project.json()["detail"]["code"] == "invalid_track"

        missing = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": "nope"}
        )
        assert missing.status_code == 400
        assert missing.json()["detail"]["code"] == "invalid_track"

        bad_category = client.post(
            f"/api/projects/{project_id}/tracks",
            json={"asset_id": audio["id"], "category": "weird"},
        )
        assert bad_category.status_code == 400
        assert bad_category.json()["detail"]["code"] == "invalid_track"

        assert client.post(f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}).status_code == 201


def test_track_analysis_edit_reuse_and_manifest(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload(client, project_id).json()["asset"]

        created = client.post(
            f"/api/projects/{project_id}/tracks",
            json={"asset_id": audio["id"], "title": "My Click", "artist": "Tester", "category": "beats"},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["created"] is True
        track = body["track"]
        assert track["title"] == "My Click"
        assert track["artist"] == "Tester"
        assert track["category"] == "beats"
        assert track["has_analysis"] is False
        assert track["analysis"] is None
        assert body["manifest"]["track"]["title"] == "My Click"
        assert body["manifest"]["track"]["bpm"] is None
        assert body["manifest"]["analysis"] is None
        track_id = track["id"]

        # Re-posting for the same asset returns the existing track.
        again = client.post(
            f"/api/projects/{project_id}/tracks",
            json={"asset_id": audio["id"], "artist": "Updated"},
        )
        assert again.status_code == 200
        assert again.json()["created"] is False
        assert again.json()["track"]["id"] == track_id
        assert again.json()["track"]["artist"] == "Updated"
        assert again.json()["track"]["title"] == "My Click"

        # Analysis before it exists -> 404 with a typed error.
        not_ready = client.get(f"/api/tracks/{track_id}/analysis")
        assert not_ready.status_code == 404
        assert not_ready.json()["detail"]["code"] == "analysis_not_found"

        # Unknown classifier rejected synchronously.
        bad_classifier = client.post(
            f"/api/tracks/{track_id}/analyze", json={"classifier": "mystery"}
        )
        assert bad_classifier.status_code == 400
        assert bad_classifier.json()["detail"]["code"] == "invalid_track"

        started = client.post(f"/api/tracks/{track_id}/analyze", json={})
        assert started.status_code == 202, started.text
        job = started.json()["job"]
        assert job["type"] == "analyze_track"
        assert job["status"] == "done"
        assert job["progress"] == 1.0
        assert job["stage"] == "done"
        assert job["result"]["track_id"] == track_id
        assert job["result"]["sections"] >= 1
        assert job["error"] is None

        analysis_response = client.get(f"/api/tracks/{track_id}/analysis")
        assert analysis_response.status_code == 200, analysis_response.text
        payload = analysis_response.json()
        analysis = payload["analysis"]
        assert analysis["track_id"] == track_id
        assert abs(analysis["bpm"] - 120.0) <= 2.4
        assert analysis["beat_times"]
        assert analysis["downbeats"]
        assert analysis["key"]["mode"] in ("major", "minor")
        assert analysis["sections"]
        assert analysis["genre"]["label"]
        assert analysis["mood"]["label"]
        assert analysis["vocal"]["present"] is False
        assert analysis["models"]["genre"] == "heuristic-v1"
        assert payload["path"] == f"tracks/{track_id}/track_analysis.json"
        assert payload["version"] == 1
        assert payload["analysis_version"] == "builtin-1+heuristic-v1"
        assert payload["track"]["has_analysis"] is True

        analysis_file = workspace / user_id / "projects" / project_id / payload["path"]
        assert analysis_file.is_file()
        saved = json.loads(analysis_file.read_text(encoding="utf-8"))
        assert saved["track_id"] == track_id
        assert saved["bpm"] == analysis["bpm"]
        assert saved["models"]["genre"] == "heuristic-v1"

        manifest = _manifest(client, project_id)
        assert manifest["track"]["bpm"] == analysis["bpm"]
        assert manifest["track"]["key"] == f"{analysis['key']['note']} {analysis['key']['mode']}"
        assert manifest["track"]["genre"] == analysis["genre"]["label"]
        assert manifest["analysis"] == {
            "track_id": track_id,
            "path": payload["path"],
            "version": 1,
            "analysis_version": "builtin-1+heuristic-v1",
        }

        detail = client.get(f"/api/tracks/{track_id}")
        assert detail.status_code == 200
        assert detail.json()["track"]["analysis"]["bpm"] == analysis["bpm"]

        tracks = client.get(f"/api/projects/{project_id}/tracks")
        assert tracks.status_code == 200
        assert tracks.json()["active_track_id"] == track_id
        assert tracks.json()["tracks"][0]["id"] == track_id
        assert tracks.json()["tracks"][0]["analysis_revision"] == 1

        # Manual edits update DB columns, analysis JSON/file and manifest.
        patched = client.patch(
            f"/api/tracks/{track_id}",
            json={
                "bpm": 128.5,
                "key_note": "A",
                "key_mode": "minor",
                "genre": "drill",
                "mood": "dark",
                "language": "ru",
            },
        )
        assert patched.status_code == 200, patched.text
        patched_body = patched.json()
        edited = patched_body["track"]
        assert edited["bpm"] == 128.5
        assert edited["key_note"] == "A"
        assert edited["key_mode"] == "minor"
        assert edited["genre"] == "drill"
        assert edited["mood"] == "dark"
        assert edited["language"] == "ru"
        assert edited["analysis"]["bpm"] == 128.5
        assert edited["analysis"]["key"] == {"note": "A", "mode": "minor", "confidence": 1.0}
        assert edited["analysis"]["genre"]["label"] == "drill"
        assert edited["analysis"]["mood"]["label"] == "dark"
        assert edited["analysis_revision"] == 2
        assert patched_body["manifest"]["track"]["bpm"] == 128.5
        assert patched_body["manifest"]["track"]["genre"] == "drill"
        assert patched_body["manifest"]["analysis"]["version"] == 2
        updated_file = json.loads(analysis_file.read_text(encoding="utf-8"))
        assert updated_file["bpm"] == 128.5
        assert updated_file["genre"]["label"] == "drill"

        # Analysis is reused from DB even if the JSON file is missing (re-created on read).
        analysis_file.unlink()
        reused = client.get(f"/api/tracks/{track_id}/analysis")
        assert reused.status_code == 200
        assert reused.json()["analysis"]["bpm"] == 128.5
        assert analysis_file.is_file()
        assert json.loads(analysis_file.read_text(encoding="utf-8"))["bpm"] == 128.5

        # Analysis is reused from disk when the DB copy is unavailable (e.g. after restore).
        with client.app.state.database.session_factory() as db:
            row = db.get(Track, track_id)
            assert row is not None
            row.analysis_json = None
            db.commit()
        from_file = client.get(f"/api/tracks/{track_id}/analysis")
        assert from_file.status_code == 200
        assert from_file.json()["analysis"]["mood"]["label"] == "dark"

        # Corrupt analysis file with no DB copy -> typed 404.
        with client.app.state.database.session_factory() as db:
            row = db.get(Track, track_id)
            assert row is not None
            row.analysis_json = None
            db.commit()
        analysis_file.write_text("{broken", encoding="utf-8")
        corrupt = client.get(f"/api/tracks/{track_id}/analysis")
        assert corrupt.status_code == 404
        assert corrupt.json()["detail"]["code"] == "analysis_not_found"


def test_reanalysis_bumps_revision_and_preserves_backup(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload(client, project_id).json()["asset"]
        track = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}
        ).json()["track"]
        track_id = track["id"]

        assert client.post(f"/api/tracks/{track_id}/analyze", json={}).status_code == 202
        first = client.get(f"/api/tracks/{track_id}/analysis").json()
        assert first["version"] == 1
        analysis_dir = (
            workspace / user_id / "projects" / project_id / "tracks" / track_id
        )

        client.patch(f"/api/tracks/{track_id}", json={"bpm": 90.0, "genre": "rock"})
        assert client.get(f"/api/tracks/{track_id}/analysis").json()["version"] == 2

        second = client.post(f"/api/tracks/{track_id}/analyze", json={})
        assert second.status_code == 202
        assert second.json()["job"]["status"] == "done"
        payload = client.get(f"/api/tracks/{track_id}/analysis").json()
        assert payload["version"] == 3
        assert abs(payload["analysis"]["bpm"] - 120.0) <= 2.4
        assert payload["analysis"]["genre"]["label"] != "manual"
        assert (analysis_dir / "track_analysis.v2.json").is_file()
        manifest = _manifest(client, project_id)
        assert manifest["analysis"]["version"] == 3
        assert manifest["track"]["bpm"] == payload["analysis"]["bpm"]
        jobs = client.get(f"/api/projects/{project_id}/jobs").json()["jobs"]
        assert [job["status"] for job in jobs] == ["done", "done"]


def test_patch_validation_and_inactive_track(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        first_audio = _upload(client, project_id).json()["asset"]
        second_audio = _upload(
            client, project_id, filename="clicks2.wav", data=(FIXTURES / "clicks.wav").read_bytes() + b"\x00"
        ).json()["asset"]
        first = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": first_audio["id"], "title": "One"}
        ).json()["track"]
        second = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": second_audio["id"], "title": "Two"}
        ).json()["track"]
        assert _manifest(client, project_id)["track"]["title"] == "Two"

        # Invalid edits.
        for payload in (
            {"bpm": 10},
            {"bpm": None},
            {"key_note": "H"},
            {"key_note": "A"},
            {"key_mode": "minor"},
            {"genre": "x" * 65},
            {"title": "   "},
        ):
            response = client.patch(f"/api/tracks/{first['id']}", json=payload)
            assert response.status_code in (400, 422), (payload, response.text)
            if response.status_code == 400:
                assert response.json()["detail"]["code"] in {"invalid_track", "validation_error"}

        # Editing the inactive track does not overwrite the active manifest summary.
        updated = client.patch(
            f"/api/tracks/{first['id']}", json={"bpm": 99.0, "title": "One Edited"}
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["track"]["bpm"] == 99.0
        assert updated.json()["track"]["title"] == "One Edited"
        manifest = _manifest(client, project_id)
        assert manifest["track"]["title"] == "Two"
        assert client.get(f"/api/tracks/{first['id']}").json()["track"]["title"] == "One Edited"

        # Empty PATCH is a no-op.
        noop = client.patch(f"/api/tracks/{second['id']}", json={})
        assert noop.status_code == 200
        assert noop.json()["sync"] is None

        # Clear key and genre/mood explicitly.
        with client.app.state.database.session_factory() as db:
            row = db.get(Track, second["id"])
            assert row is not None
            row.key_note = "C"
            row.key_mode = "major"
            row.genre = "pop"
            row.mood = "happy"
            db.commit()
        cleared = client.patch(
            f"/api/tracks/{second['id']}",
            json={"key_note": None, "key_mode": None, "genre": None, "mood": None},
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["track"]["key_note"] is None
        assert cleared.json()["track"]["genre"] is None
        assert cleared.json()["manifest"]["track"]["key"] is None

        assert client.patch("/api/tracks/unknown", json={"bpm": 100}).status_code == 404
        assert client.get("/api/tracks/unknown").status_code == 404


def test_failed_analysis_marks_job_failed_and_restores_project_status(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        # Valid RIFF header with garbage body -> probe succeeds, decoder rejects.
        broken_wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\xff" * 40
        audio = _upload(client, project_id, filename="broken.wav", data=broken_wav).json()["asset"]
        track = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}
        ).json()["track"]

        started = client.post(f"/api/tracks/{track['id']}/analyze", json={})
        assert started.status_code == 202
        job = started.json()["job"]
        assert job["status"] == "failed"
        assert job["stage"] == "failed"
        assert job["error"]
        assert job["result"] is None

        job_detail = client.get(f"/api/jobs/{job['id']}").json()["job"]
        assert job_detail["status"] == "failed"
        assert job_detail["finished_at"] is not None

        analysis = client.get(f"/api/tracks/{track['id']}/analysis")
        assert analysis.status_code == 404
        assert analysis.json()["detail"]["code"] == "analysis_not_found"
        project = client.get(f"/api/projects/{project_id}").json()["project"]
        assert project["status"] == "draft"

        # A missing local audio file also fails cleanly without the cache copy.
        local = tmp_path / "ws" / audio["local_path"]
        local.unlink()
        (tmp_path / "ws" / "cache" / audio["sha256"]).unlink()
        retried = client.post(f"/api/tracks/{track['id']}/analyze", json={})
        assert retried.json()["job"]["status"] == "failed"
        assert "не найден" in retried.json()["job"]["error"]


def test_delete_audio_asset_cleans_track_and_active_analysis(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload(client, project_id).json()["asset"]
        track = client.post(
            f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}
        ).json()["track"]
        assert client.post(f"/api/tracks/{track['id']}/analyze", json={}).json()["job"]["status"] == "done"
        track_file = (
            workspace
            / user_id
            / "projects"
            / project_id
            / "tracks"
            / track["id"]
            / "track_analysis.json"
        )
        assert track_file.is_file()

        deleted = client.delete(f"/api/assets/{audio['id']}")
        assert deleted.status_code == 200, deleted.text
        manifest = _manifest(client, project_id)
        assert manifest["assets"] == []
        assert manifest["track"] is None
        assert manifest["analysis"] is None
        assert not track_file.exists()
        assert client.get(f"/api/tracks/{track['id']}").status_code == 404
        assert client.get(f"/api/tracks/{track['id']}/analysis").status_code == 404
        assert client.get(f"/api/projects/{project_id}/tracks").json()["tracks"] == []
        with client.app.state.database.session_factory() as db:
            assert db.scalar(select(Asset).where(Asset.id == audio["id"])) is None
            assert db.scalar(select(Track).where(Track.id == track["id"])) is None

        # Restoring from cache is impossible after delete; uploading again creates a new asset.
        restored = _upload(client, project_id)
        assert restored.status_code == 201
        assert restored.json()["asset"]["id"] != audio["id"]
