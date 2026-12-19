from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _login_and_project(client: Any, name: str = "M3 Lyrics") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload_audio(client: Any, project_id: str, *, filename: str = "clicks.wav", data: bytes | None = None) -> dict[str, Any]:
    payload = data if data is not None else (FIXTURES / "clicks.wav").read_bytes()
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": (filename, payload, "audio/wav")},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def _create_track(
    client: Any,
    project_id: str,
    *,
    title: str = "Track",
    artist: str = "Artist",
    filename: str = "clicks.wav",
    data: bytes | None = None,
) -> dict[str, Any]:
    audio = _upload_audio(client, project_id, filename=filename, data=data)
    response = client.post(
        f"/api/projects/{project_id}/tracks",
        json={"asset_id": audio["id"], "title": title, "artist": artist},
    )
    assert response.status_code == 201, response.text
    return response.json()["track"]


def _manual_document(track_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "document_id": "l1",
        "track_id": track_id,
        "language": "ru",
        "source": "manual",
        "version": 1,
        "raw_text": "первая строка\nвторая строка",
        "normalized_text": "первая строка\nвторая строка",
        "lines": [
            {
                "index": 0,
                "start_ms": 1000,
                "end_ms": 4000,
                "text": "первая строка",
                "raw_text": "первая строка",
                "confidence": 1.0,
                "flags": [],
                "words": [
                    {"index": 0, "start_ms": 1000, "end_ms": 2200, "text": "первая", "confidence": 1.0},
                    {"index": 1, "start_ms": 2200, "end_ms": 4000, "text": "строка", "confidence": 1.0},
                ],
            },
            {
                "index": 1,
                "start_ms": 4500,
                "end_ms": 7000,
                "text": "вторая строка",
                "raw_text": "вторая строка",
                "confidence": 1.0,
                "flags": [],
                "words": [],
            },
        ],
        "flags": {},
    }


def _manifest(client: Any, project_id: str) -> dict[str, Any]:
    response = client.get(f"/api/projects/{project_id}")
    assert response.status_code == 200, response.text
    return response.json()["manifest"]


def test_lyrics_get_save_roundtrip_manifest_and_export(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        track = _create_track(client, project_id)
        track_id = track["id"]

        missing = client.get(f"/api/tracks/{track_id}/lyrics")
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "lyrics_not_found"

        initial_manifest = _manifest(client, project_id)
        assert initial_manifest.get("lyrics") is None
        revision_before = initial_manifest["revision"]

        saved = client.put(f"/api/tracks/{track_id}/lyrics", json=_manual_document(track_id))
        assert saved.status_code == 200, saved.text
        payload = saved.json()
        lyrics = payload["lyrics"]
        assert lyrics["document_id"] == "l1"
        assert lyrics["track_id"] == track_id
        assert lyrics["version"] == 1
        assert lyrics["source"] == "manual"
        assert [line["text"] for line in lyrics["lines"]] == ["первая строка", "вторая строка"]
        assert payload["version"] == 1
        assert payload["path"] == f"lyrics/{track_id}/lyrics.json"
        assert "[ti:Track]" in payload["lrc"]
        assert "[ar:Artist]" in payload["lrc"]
        assert "[00:01.00]первая строка" in payload["lrc"]
        assert "[00:04.50]вторая строка" in payload["lrc"]
        assert payload["manifest"]["lyrics"] == {
            "document_id": "l1",
            "path": f"lyrics/{track_id}/lyrics.json",
            "lrc_path": f"lyrics/{track_id}/lyrics.lrc",
            "version": 1,
        }
        assert payload["manifest"]["revision"] == revision_before + 1
        assert payload["sync"] is not None

        project_dir = workspace / user_id / "projects" / project_id
        json_path = project_dir / "lyrics" / track_id / "lyrics.json"
        lrc_path = project_dir / "lyrics" / track_id / "lyrics.lrc"
        assert json_path.is_file()
        assert lrc_path.is_file()
        stored = json.loads(json_path.read_text(encoding="utf-8"))
        assert stored["document_id"] == "l1"
        assert stored["version"] == 1
        assert lrc_path.read_text(encoding="utf-8") == payload["lrc"]

        fetched = client.get(f"/api/tracks/{track_id}/lyrics")
        assert fetched.status_code == 200
        assert fetched.json()["lyrics"] == lyrics
        assert fetched.json()["lrc"] == payload["lrc"]

        # Second save bumps version and keeps a backup of v1.
        edited = _manual_document(track_id)
        edited["lines"][1]["text"] = "вторая строка (правка)"
        edited["lines"][1]["raw_text"] = "вторая строка (правка)"
        updated = client.put(f"/api/tracks/{track_id}/lyrics", json=edited)
        assert updated.status_code == 200, updated.text
        updated_payload = updated.json()
        assert updated_payload["lyrics"]["version"] == 2
        assert updated_payload["lyrics"]["lines"][1]["text"] == "вторая строка (правка)"
        assert updated_payload["manifest"]["lyrics"]["version"] == 2
        assert (project_dir / "lyrics" / track_id / "lyrics.v1.json").is_file()
        assert "[00:04.50]вторая строка (правка)" in updated_payload["lrc"]

        # Export formats.
        lrc_export = client.get(f"/api/tracks/{track_id}/lyrics/export", params={"format": "lrc"})
        assert lrc_export.status_code == 200, lrc_export.text
        assert lrc_export.text == updated_payload["lrc"]
        assert "attachment" in lrc_export.headers["content-disposition"]
        assert f"lyrics-{track_id[:8]}.lrc" in lrc_export.headers["content-disposition"]

        enhanced = client.get(
            f"/api/tracks/{track_id}/lyrics/export",
            params={"format": "lrc", "enhanced": "true"},
        )
        assert enhanced.status_code == 200
        assert "<00:01.00>первая <00:02.20>строка" in enhanced.text

        srt_export = client.get(f"/api/tracks/{track_id}/lyrics/export", params={"format": "srt"})
        assert srt_export.status_code == 200, srt_export.text
        assert "00:00:01,000 --> 00:00:04,000" in srt_export.text
        assert "2\n00:00:04,500 --> 00:00:07,000\nвторая строка (правка)" in srt_export.text
        assert f"lyrics-{track_id[:8]}.srt" in srt_export.headers["content-disposition"]

        ass_export = client.get(f"/api/tracks/{track_id}/lyrics/export", params={"format": "ass"})
        assert ass_export.status_code == 200, ass_export.text
        assert "[Script Info]" in ass_export.text
        assert "Dialogue: 0,0:00:01.00,0:00:04.00,Default,,0,0,0,,первая строка" in ass_export.text
        assert "Dialogue: 0,0:00:04.50,0:00:07.00,Default,,0,0,0,,вторая строка (правка)" in ass_export.text
        assert f"lyrics-{track_id[:8]}.ass" in ass_export.headers["content-disposition"]

        # Export can be imported back (LRC and SRT round-trip).
        # LRC has no per-line end tag: the parser derives end_ms from the next line.
        lrc_roundtrip = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("roundtrip.lrc", lrc_export.content, "text/plain")},
        )
        assert lrc_roundtrip.status_code == 200, lrc_roundtrip.text
        roundtrip_lines = lrc_roundtrip.json()["lyrics"]["lines"]
        assert [line["start_ms"] for line in roundtrip_lines] == [1000, 4500]
        assert [line["text"] for line in roundtrip_lines] == [
            "первая строка",
            "вторая строка (правка)",
        ]
        assert all(line["end_ms"] > line["start_ms"] for line in roundtrip_lines)
        assert lrc_roundtrip.json()["lyrics"]["version"] == 3

        srt_roundtrip = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("roundtrip.srt", srt_export.content, "text/plain")},
        )
        assert srt_roundtrip.status_code == 200, srt_roundtrip.text
        srt_lines = srt_roundtrip.json()["lyrics"]["lines"]
        assert [(line["start_ms"], line["end_ms"], line["text"]) for line in srt_lines] == [
            (1000, 4000, "первая строка"),
            (4500, 7000, "вторая строка (правка)"),
        ]
        assert srt_roundtrip.json()["lyrics"]["version"] == 4

        # Manifest persisted on disk with the latest version.
        manifest_file = project_dir / "project.json"
        manifest_json = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert manifest_json["lyrics"]["version"] == 4

        # Unknown track and bad format.
        assert client.get("/api/tracks/unknown/lyrics").status_code == 404
        assert client.put("/api/tracks/unknown/lyrics", json=_manual_document("unknown")).status_code == 404
        assert client.get(f"/api/tracks/{track_id}/lyrics/export", params={"format": "pdf"}).status_code == 422


def test_lyrics_validate_flags_and_invalid_payload(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        track = _create_track(client, project_id)
        track_id = track["id"]

        document = _manual_document(track_id)
        document["lines"] = [
            {
                "index": 0,
                "start_ms": 0,
                "end_ms": 1000,
                "text": "а" * 95,
                "confidence": 0.2,
                "flags": ["approximate_timing"],
                "words": [],
            },
            {
                "index": 1,
                "start_ms": 1050,
                "end_ms": 1500,
                "text": "",
                "raw_text": "",
                "confidence": 1.0,
                "flags": [],
                "words": [],
            },
        ]
        validated = client.post(f"/api/tracks/{track_id}/lyrics/validate", json=document)
        assert validated.status_code == 200, validated.text
        payload = validated.json()
        flags = payload["flags"]
        assert flags["too_fast_lines"] == [0]
        assert flags["too_long_lines"] == [0]
        assert flags["low_confidence_lines"] == [0]
        assert flags["approximate_lines"] == [0]
        assert flags["empty_lines"] == [1]
        assert flags["overlapping_lines"] == []
        codes = {issue["code"] for issue in payload["issues"]}
        assert {"too_fast", "too_long", "low_confidence", "approximate_timing", "empty_line"} <= codes
        assert payload["lyrics"]["lines"][0]["index"] == 0
        # Validate does not persist or bump the document version.
        assert client.get(f"/api/tracks/{track_id}/lyrics").status_code == 404

        # Small overlap (<= 50ms) is normalized away by shifting the second line.
        small_overlap = _manual_document(track_id)
        small_overlap["lines"][1]["start_ms"] = 3980
        small_overlap["lines"][1]["end_ms"] = 7000
        normalized = client.post(f"/api/tracks/{track_id}/lyrics/validate", json=small_overlap)
        assert normalized.status_code == 200, normalized.text
        assert normalized.json()["lyrics"]["lines"][1]["start_ms"] == 4000

        # Large overlap rejected by the contract.
        big_overlap = _manual_document(track_id)
        big_overlap["lines"][1]["start_ms"] = 3900
        rejected = client.put(f"/api/tracks/{track_id}/lyrics", json=big_overlap)
        assert rejected.status_code == 422

        # Wrong track id inside the document is rejected by the service.
        wrong_track = _manual_document("someone-else")
        wrong_track["lines"][0]["end_ms"] = 4000
        wrong_track["lines"][1]["start_ms"] = 4500
        wrong_track["lines"][1]["end_ms"] = 7000
        wrong = client.put(f"/api/tracks/{track_id}/lyrics", json=wrong_track)
        assert wrong.status_code == 200
        assert wrong.json()["lyrics"]["track_id"] == track_id


def test_lyrics_import_formats_encoding_and_errors(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        track = _create_track(client, project_id)
        track_id = track["id"]

        lrc_text = (
            "[ti:Импорт]\n"
            "[ar:Исполнитель]\n"
            "[offset:500]\n"
            "[00:10.00]<00:10.00>Привет <00:10.50>мир\n"
            "[00:12.00]Вторая строка\n"
        )
        imported = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("lyrics.lrc", lrc_text.encode("utf-8-sig"), "text/plain")},
        )
        assert imported.status_code == 200, imported.text
        body = imported.json()
        lyrics = body["lyrics"]
        assert lyrics["source"] == "imported"
        assert lyrics["document_id"]
        assert lyrics["track_id"] == track_id
        assert lyrics["version"] == 1
        assert [line["start_ms"] for line in lyrics["lines"]] == [9500, 11500]
        assert [line["text"] for line in lyrics["lines"]] == ["Привет мир", "Вторая строка"]
        assert [word["text"] for word in lyrics["lines"][0]["words"]] == ["Привет", "мир"]
        assert "[ti:Track]" in body["lrc"]
        assert "Привет мир" in body["lrc"]
        assert body["manifest"]["lyrics"]["version"] == 1

        # CP1251 .txt import distributes lines over the track duration (12s fixture).
        txt_payload = "Первая строка\n\nВторая строка\n".encode("cp1251")
        txt = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("text.txt", txt_payload, "text/plain")},
        )
        assert txt.status_code == 200, txt.text
        txt_lyrics = txt.json()["lyrics"]
        assert txt_lyrics["version"] == 2
        assert len(txt_lyrics["lines"]) == 2
        assert all("approximate_timing" in line["flags"] for line in txt_lyrics["lines"])
        assert txt_lyrics["flags"]["approximate_lines"] == [0, 1]
        assert txt_lyrics["lines"][0]["start_ms"] == 0
        assert txt_lyrics["lines"][1]["start_ms"] >= txt_lyrics["lines"][0]["end_ms"]

        srt_text = (
            "1\n"
            "00:00:01,000 --> 00:00:03,500\n"
            "<i>Первая строка</i>\n"
            "\n"
            "2\n"
            "00:00:04,000 --> 00:00:06,250\n"
            "Вторая строка\n"
            "с переносом\n"
        )
        srt = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("subs.srt", srt_text.encode("utf-8"), "text/plain")},
        )
        assert srt.status_code == 200, srt.text
        srt_lyrics = srt.json()["lyrics"]
        assert [line["text"] for line in srt_lyrics["lines"]] == [
            "Первая строка",
            "Вторая строка с переносом",
        ]
        assert [(line["start_ms"], line["end_ms"]) for line in srt_lyrics["lines"]] == [
            (1000, 3500),
            (4000, 6250),
        ]

        # Unsupported extension, empty file and oversized payload -> typed 400.
        bad_ext = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("lyrics.pdf", b"%PDF", "application/pdf")},
        )
        assert bad_ext.status_code == 400
        assert bad_ext.json()["detail"]["code"] == "invalid_lyrics_format"

        empty = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("empty.txt", b"\n\n  \n", "text/plain")},
        )
        assert empty.status_code == 400
        assert empty.json()["detail"]["code"] == "invalid_lyrics_format"

        broken_srt = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("broken.srt", b"no timestamps here\n", "text/plain")},
        )
        assert broken_srt.status_code == 400
        assert broken_srt.json()["detail"]["code"] == "invalid_lyrics_format"

        too_big = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("big.txt", b"a" * (2 * 1024 * 1024 + 1), "text/plain")},
        )
        assert too_big.status_code == 400
        assert too_big.json()["detail"]["code"] == "invalid_lyrics"

        # Generate creates a timed draft (section-based) when no lyrics exist.
        generated = client.post(f"/api/tracks/{track_id}/lyrics/generate")
        assert generated.status_code == 200
        draft = generated.json()
        assert draft["lyrics"]["track_id"] == track_id
        assert len(draft["lyrics"]["lines"]) >= 1

        # Missing track import.
        missing = client.post(
            "/api/tracks/nope/lyrics/import",
            files={"file": ("lyrics.lrc", b"[00:01.00]x\n", "text/plain")},
        )
        assert missing.status_code == 404


def test_lyrics_returns_404_when_file_was_deleted_and_handles_inactive_track(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        first = _create_track(client, project_id, title="One")
        second_audio = _upload_audio(
            client,
            project_id,
            filename="clicks2.wav",
            data=(FIXTURES / "clicks.wav").read_bytes() + b"\x00",
        )
        second = client.post(
            f"/api/projects/{project_id}/tracks",
            json={"asset_id": second_audio["id"], "title": "Two", "artist": "Artist"},
        ).json()["track"]
        assert _manifest(client, project_id)["track"]["title"] == "Two"

        # Saving lyrics for the inactive first track keeps the active manifest pointer untouched.
        saved = client.put(f"/api/tracks/{first['id']}/lyrics", json=_manual_document(first["id"]))
        assert saved.status_code == 200, saved.text
        assert saved.json()["manifest"].get("lyrics") is None
        assert saved.json()["sync"] is None
        assert _manifest(client, project_id).get("lyrics") is None

        # Delete the stored file -> GET reports 404 lyrics_not_found.
        json_path = workspace / user_id / "projects" / project_id / "lyrics" / first["id"] / "lyrics.json"
        json_path.unlink()
        gone = client.get(f"/api/tracks/{first['id']}/lyrics")
        assert gone.status_code == 404
        assert gone.json()["detail"]["code"] == "lyrics_not_found"

        # Corrupt JSON -> typed 400.
        json_path.write_text("{broken", encoding="utf-8")
        corrupt = client.get(f"/api/tracks/{first['id']}/lyrics")
        assert corrupt.status_code == 400
        assert corrupt.json()["detail"]["code"] == "invalid_lyrics"

        # Save on active second track updates manifest.
        active = client.put(f"/api/tracks/{second['id']}/lyrics", json=_manual_document(second["id"]))
        assert active.status_code == 200, active.text
        assert active.json()["manifest"]["lyrics"]["path"] == f"lyrics/{second['id']}/lyrics.json"
        assert _manifest(client, project_id)["lyrics"]["document_id"] == "l1"


def test_generate_lyrics_draft_when_missing(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        track = _create_track(client, project_id, title="Draft Track")
        track_id = track["id"]

        # No lyrics yet -> generate should create a draft (not 500).
        generated = client.post(f"/api/tracks/{track_id}/lyrics/generate?duration_limit_sec=20")
        assert generated.status_code == 200, generated.text
        body = generated.json()
        lyrics = body["lyrics"]
        assert lyrics["track_id"] == track_id
        assert lyrics["source"] == "imported"
        assert len(lyrics["lines"]) >= 1
        assert lyrics["version"] == 1
        assert body["manifest"]["lyrics"]["version"] == 1
        # lines should be within requested window
        assert all(line["start_ms"] >= 0 for line in lyrics["lines"])
        assert all(line["end_ms"] <= 20_000 + 500 for line in lyrics["lines"])
        assert all(line["end_ms"] > line["start_ms"] for line in lyrics["lines"])

        # Second call returns existing draft (no duplicate/bump by generate).
        again = client.post(f"/api/tracks/{track_id}/lyrics/generate?duration_limit_sec=20")
        assert again.status_code == 200, again.text
        assert again.json()["lyrics"]["document_id"] == lyrics["document_id"]
        assert again.json()["lyrics"]["version"] == 1
