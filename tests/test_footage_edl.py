from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"
CLIPS = FIXTURES / "clips"


def _login_and_project(client: Any, name: str = "M4 Footage") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload(
    client: Any,
    project_id: str,
    path: Path,
    *,
    filename: str | None = None,
    mime: str = "video/mp4",
) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": (filename or path.name, path.read_bytes(), mime)},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def _upload_audio(client: Any, project_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", (FIXTURES / "clicks.wav").read_bytes(), "audio/wav")},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def _create_track(
    client: Any,
    project_id: str,
    audio_asset_id: str,
    *,
    title: str = "Тестовый трек",
) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/tracks",
        json={"asset_id": audio_asset_id, "title": title, "artist": "ACF"},
    )
    assert response.status_code == 201, response.text
    return response.json()["track"]


def _manifest(client: Any, project_id: str) -> dict[str, Any]:
    response = client.get(f"/api/projects/{project_id}")
    assert response.status_code == 200, response.text
    return response.json()["manifest"]


def _edl(client: Any, track_id: str) -> dict[str, Any]:
    response = client.get(f"/api/tracks/{track_id}/edl")
    assert response.status_code == 200, response.text
    return response.json()


def test_footage_pool_analyze_flags_plan_edl_preview_and_proxy(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        clip1 = _upload(client, project_id, CLIPS / "clip_01.mp4")
        clip2 = _upload(client, project_id, CLIPS / "clip_02.mp4")
        clip3 = _upload(client, project_id, CLIPS / "clip_03.mp4")
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        track_id = track["id"]

        pool = client.get(f"/api/projects/{project_id}/footage")
        assert pool.status_code == 200, pool.text
        items = pool.json()["footage"]
        assert [item["asset_id"] for item in items] == [clip1["id"], clip2["id"], clip3["id"]]
        for item in items:
            assert item["analyzed"] is False
            assert item["analysis"] is None
            assert item["favorite"] is False
            assert item["excluded"] is False
            assert item["locked"] is False
            assert item["stream_url"] == f"/api/assets/{item['asset_id']}/stream"
            assert item["thumb_url"] == f"/api/assets/{item['asset_id']}/thumb"
            assert item["width"] == 540
            assert item["height"] == 960
            assert 3.9 <= item["duration_sec"] <= 4.1

        # Flags: lock/favorite the first clip, exclude the second.
        patched = client.patch(
            f"/api/projects/{project_id}/footage/{clip1['id']}",
            json={"favorite": True, "locked": True},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["footage"]["favorite"] is True
        assert patched.json()["footage"]["locked"] is True
        patched = client.patch(
            f"/api/projects/{project_id}/footage/{clip2['id']}",
            json={"excluded": True},
        )
        assert patched.json()["footage"]["excluded"] is True
        empty_patch = client.patch(
            f"/api/projects/{project_id}/footage/{clip1['id']}", json={}
        )
        assert empty_patch.status_code == 400
        assert empty_patch.json()["detail"]["code"] == "invalid_footage"
        audio_patch = client.patch(
            f"/api/projects/{project_id}/footage/{audio['id']}", json={"favorite": True}
        )
        assert audio_patch.status_code == 400
        assert audio_patch.json()["detail"]["code"] == "invalid_footage"
        missing_patch = client.patch(
            f"/api/projects/{project_id}/footage/nope", json={"favorite": True}
        )
        assert missing_patch.status_code == 404
        assert missing_patch.json()["detail"]["code"] == "footage_not_found"

        analyzed = client.post(f"/api/projects/{project_id}/footage/analyze")
        assert analyzed.status_code == 202, analyzed.text
        body = analyzed.json()
        assert body["job"]["type"] == "analyze_footage"
        assert body["job"]["status"] == "done"
        assert body["job"]["result"]["analyzed"] == 3
        assert body["job"]["result"]["skipped"] == 0
        assert body["job"]["result"]["total"] == 3
        assert body["job_id"] == body["job"]["id"]

        items = client.get(f"/api/projects/{project_id}/footage").json()["footage"]
        for item in items:
            assert item["analyzed"] is True
            analysis = item["analysis"]
            assert 0 <= analysis["motion"] <= 1
            assert 0 <= analysis["brightness"] <= 1
            assert 0 <= analysis["stability"] <= 1
            assert analysis["color"] in {"warm", "cool", "neutral", "monochrome", "vivid"}
            assert isinstance(analysis["faces"], int)
            assert isinstance(analysis["tags"], list) and analysis["tags"]

        cached = client.post(
            f"/api/projects/{project_id}/footage/analyze", json={"force": False}
        )
        assert cached.status_code == 202, cached.text
        cached_body = cached.json()
        assert cached_body["job"]["result"]["analyzed"] == 0
        assert cached_body["job"]["result"]["skipped"] == 3
        forced = client.post(
            f"/api/projects/{project_id}/footage/analyze",
            json={"asset_ids": [clip1["id"]], "force": True},
        )
        assert forced.json()["job"]["result"]["analyzed"] == 1
        assert forced.json()["job"]["result"]["total"] == 1

        # Auto-plan job -> storyboard EDL.
        planned = client.post(f"/api/tracks/{track_id}/footage/plan")
        assert planned.status_code == 202, planned.text
        plan_job = planned.json()["job"]
        assert plan_job["type"] == "plan_footage"
        assert plan_job["status"] == "done"
        assert plan_job["result"]["segments"] >= 1
        assert plan_job["result"]["cuts_sec"][0] == 0.0
        assert abs(plan_job["result"]["cuts_sec"][-1] - 12.0) < 0.01

        bundle = _edl(client, track_id)
        edl = bundle["edl"]
        assert bundle["path"] == f"tracks/{track_id}/edl.json"
        assert bundle["version"] == 1
        assert edl["track_id"] == track_id
        assert edl["fps"] == 30
        assert edl["resolution"] == [1080, 1920]
        assert edl["duration_sec"] == 12.0
        assert edl["fragment"] == {"start": 0.0, "end": 12.0}
        assert edl["audio"]["asset_id"] == audio["id"]
        assert edl["audio"]["in"] == 0.0
        assert edl["audio"]["out"] == 12.0
        segments = edl["video_tracks"][0]["segments"]
        assert [segment["timeline_start"] for segment in segments][0] == 0.0
        assert abs(segments[-1]["timeline_end"] - 12.0) < 1e-6
        used_ids = {segment["asset_id"] for segment in segments}
        assert clip2["id"] not in used_ids
        assert used_ids <= {clip1["id"], clip3["id"]}
        for left, right in zip(segments, segments[1:], strict=False):
            assert abs(left["timeline_end"] - right["timeline_start"]) < 1e-6
            assert abs(left["timeline_end"] * 30 - round(left["timeline_end"] * 30)) < 1e-6
        assert "in_sec" not in segments[0] and "in" in segments[0]
        assert edl["subtitles"]["hook"]["text"] == "Тестовый трек"
        assert edl["subtitles"]["style_id"] == "hook-dark-01"

        manifest = _manifest(client, project_id)
        assert manifest["edl"]["id"] == edl["edl_id"]
        assert manifest["edl"]["path"] == f"tracks/{track_id}/edl.json"
        assert manifest["edl"]["version"] == 1

        # Save an edited EDL with clip1 locked at the start -> version 2 + backup.
        edited = json.loads(json.dumps(edl))
        first = edited["video_tracks"][0]["segments"][0]
        first["asset_id"] = clip1["id"]
        first["in"] = 0.0
        first["out"] = round(first["timeline_end"], 6)
        edited["video_tracks"][0]["segments"][0] = first
        saved = client.put(f"/api/tracks/{track_id}/edl", json=edited)
        assert saved.status_code == 200, saved.text
        saved_body = saved.json()
        assert saved_body["version"] == 2
        assert saved_body["edl"]["video_tracks"][0]["segments"][0]["asset_id"] == clip1["id"]
        track_dir = workspace / user_id / "projects" / project_id / "tracks" / track_id
        assert (track_dir / "edl.json").is_file()
        assert (track_dir / "edl.v1.json").is_file()
        on_disk = json.loads((track_dir / "edl.json").read_text(encoding="utf-8"))
        assert "in" in on_disk["audio"] and "in_sec" not in on_disk["audio"]

        # Validation errors on PUT EDL.
        wrong_track = json.loads(json.dumps(edited))
        wrong_track["track_id"] = "other-track"
        bad = client.put(f"/api/tracks/{track_id}/edl", json=wrong_track)
        assert bad.status_code == 400
        assert bad.json()["detail"]["code"] == "invalid_edl"
        overflow = json.loads(json.dumps(edited))
        overflow["video_tracks"][0]["segments"][0]["out"] = 9.0
        bad = client.put(f"/api/tracks/{track_id}/edl", json=overflow)
        assert bad.status_code == 400
        assert bad.json()["detail"]["code"] == "invalid_edl"
        missing_track = client.get("/api/tracks/nope/edl")
        assert missing_track.status_code == 404
        assert missing_track.json()["detail"]["code"] == "track_not_found"

        # Re-plan keeps the locked first clip and still drops the excluded clip.
        replanned = client.post(
            f"/api/tracks/{track_id}/footage/plan", json={"keep_locked": True}
        )
        assert replanned.status_code == 202, replanned.text
        assert replanned.json()["job"]["status"] == "done"
        bundle = _edl(client, track_id)
        assert bundle["version"] == 3
        edl = bundle["edl"]
        segments = edl["video_tracks"][0]["segments"]
        assert segments[0]["asset_id"] == clip1["id"]
        assert segments[0]["timeline_start"] == 0.0
        assert segments[0]["timeline_end"] == 2.0
        assert {segment["asset_id"] for segment in segments} <= {clip1["id"], clip3["id"]}
        assert abs(segments[-1]["timeline_end"] - 12.0) < 1e-6

        previous_seed = edl["seed"]
        regenerated = client.post(
            f"/api/tracks/{track_id}/footage/plan/regenerate", json={"variant": 2}
        )
        assert regenerated.status_code == 202, regenerated.text
        assert regenerated.json()["job"]["status"] == "done"
        bundle = _edl(client, track_id)
        assert bundle["version"] == 4
        assert bundle["edl"]["seed"] == previous_seed + 1
        assert (track_dir / "edl.v2.json").is_file()
        assert (track_dir / "edl.v3.json").is_file()
        assert _manifest(client, project_id)["edl"]["version"] == 4

        # Preview data and proxy fallback.
        preview = client.get(f"/api/tracks/{track_id}/preview/data")
        assert preview.status_code == 200, preview.text
        preview_body = preview.json()
        assert preview_body["edl"]["edl_id"] == bundle["edl"]["edl_id"]
        assert preview_body["audio_url"] == f"/api/assets/{audio['id']}/stream"
        events = preview_body["subtitle_events"]
        assert events[0]["start"] == 0.0
        assert events[0]["text"] == "Тестовый трек"
        used_ids = {
            segment["asset_id"]
            for segment in preview_body["edl"]["video_tracks"][0]["segments"]
        }
        assert set(preview_body["proxy_urls"]) == used_ids
        assert all(url.endswith("/proxy") for url in preview_body["proxy_urls"].values())
        assert preview_body["proxies_ready"] is False
        # Before the proxy exists the route falls back to the original and must
        # not let the browser cache that heavy file under the proxy URL.
        fallback = client.get(f"/api/assets/{clip1['id']}/proxy")
        assert fallback.status_code == 200
        assert fallback.headers["cache-control"] == "no-store"

        proxy_job = client.post(f"/api/tracks/{track_id}/preview/proxy")
        assert proxy_job.status_code == 202, proxy_job.text
        assert proxy_job.json()["job"]["type"] == "preview_proxy"
        assert proxy_job.json()["job"]["status"] == "done"
        assert proxy_job.json()["job"]["result"]["count"] == len(used_ids)
        proxy_file = workspace / "cache" / "proxies" / clip1["id"] / "540p.mp4"
        assert proxy_file.is_file()
        streamed = client.get(f"/api/assets/{clip1['id']}/proxy")
        assert streamed.status_code == 200
        assert streamed.headers["content-type"].startswith("video/")
        assert "max-age" in streamed.headers["cache-control"]
        assert len(streamed.content) > 0
        assert client.get(f"/api/assets/{clip1['id']}/proxy", headers={"Range": "bytes=0-99"}).status_code in (200, 206)
        assert client.get("/api/assets/nope/proxy").status_code == 404
        refreshed_preview = client.get(f"/api/tracks/{track_id}/preview/data").json()
        assert refreshed_preview["proxies_ready"] is True
        # Re-running the proxy job skips already built files.
        rebuilt = client.post(f"/api/tracks/{track_id}/preview/proxy")
        assert rebuilt.status_code == 202, rebuilt.text
        assert rebuilt.json()["job"]["status"] == "done"
        assert rebuilt.json()["job"]["result"]["count"] == len(used_ids)


def test_plan_uses_lyrics_subtitles_and_requires_video_pool(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client, "M4 Lyrics Plan")
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"], title="Хук")
        track_id = track["id"]

        no_edl = client.get(f"/api/tracks/{track_id}/edl")
        assert no_edl.status_code == 404
        assert no_edl.json()["detail"]["code"] == "edl_not_found"

        lyrics = {
            "schema_version": 1,
            "document_id": "l-m4",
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
                    "words": [],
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
        saved = client.put(f"/api/tracks/{track_id}/lyrics", json=lyrics)
        assert saved.status_code == 200, saved.text

        failed = client.post(f"/api/tracks/{track_id}/footage/plan")
        assert failed.status_code == 202, failed.text
        assert failed.json()["job"]["status"] == "failed"
        assert "видео" in (failed.json()["job"]["error"] or "").lower()

        clip = _upload(client, project_id, CLIPS / "clip_01.mp4")
        excluded = client.patch(
            f"/api/projects/{project_id}/footage/{clip['id']}", json={"excluded": True}
        )
        assert excluded.status_code == 200
        excluded_plan = client.post(f"/api/tracks/{track_id}/footage/plan")
        assert excluded_plan.json()["job"]["status"] == "failed"

        included = client.patch(
            f"/api/projects/{project_id}/footage/{clip['id']}",
            json={"excluded": False, "favorite": True},
        )
        assert included.status_code == 200
        planned = client.post(f"/api/tracks/{track_id}/footage/plan", json={"variant": 1})
        assert planned.status_code == 202, planned.text
        assert planned.json()["job"]["status"] == "done"

        bundle = _edl(client, track_id)
        edl = bundle["edl"]
        assert edl["subtitles"]["hook"] == {"text": "Хук", "start": 0.0, "end": 3.2}
        events = edl["subtitles"]["events"]
        assert [event["text"] for event in events] == ["первая строка", "вторая строка"]
        assert events[0]["start"] == 1.0 and events[0]["end"] == 4.0
        assert events[1]["start"] == 4.5 and events[1]["end"] == 7.0
        assert {segment["asset_id"] for segment in edl["video_tracks"][0]["segments"]} == {
            clip["id"]
        }

        preview = client.get(f"/api/tracks/{track_id}/preview/data")
        assert preview.status_code == 200, preview.text
        preview_events = preview.json()["subtitle_events"]
        assert [event["text"] for event in preview_events] == [
            "Хук",
            "первая строка",
            "вторая строка",
        ]
        assert preview_events == sorted(
            preview_events, key=lambda event: (event["start"], event["end"])
        )

def test_lyrics_mutations_sync_edl_subtitles_and_preview(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client, "M4 Lyrics Sync")
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"], title="Hook")
        track_id = track["id"]
        _upload(client, project_id, CLIPS / "clip_01.mp4")

        planned = client.post(f"/api/tracks/{track_id}/footage/plan", json={"variant": 1})
        assert planned.status_code == 202, planned.text
        assert planned.json()["job"]["status"] == "done"

        def _doc(lines: list[tuple[int, int, str]]) -> dict[str, Any]:
            return {
                "schema_version": 1,
                "document_id": "sync-1",
                "track_id": track_id,
                "language": "en",
                "source": "manual",
                "version": 1,
                "raw_text": "\n".join(t for _, _, t in lines),
                "normalized_text": "\n".join(t for _, _, t in lines),
                "lines": [
                    {
                        "index": i,
                        "start_ms": start,
                        "end_ms": end,
                        "text": text,
                        "raw_text": text,
                        "confidence": 1.0,
                        "flags": [],
                        "words": [],
                    }
                    for i, (start, end, text) in enumerate(lines)
                ],
                "flags": {},
            }

        saved = client.put(f"/api/tracks/{track_id}/lyrics", json=_doc([(1000, 4000, "line one"), (4500, 7000, "line two")]))
        assert saved.status_code == 200, saved.text

        edl = _edl(client, track_id)["edl"]
        assert edl["subtitles"]["hook"]["text"] == "Hook"
        assert [(e["start"], e["end"], e["text"]) for e in edl["subtitles"]["events"]] == [
            (1.0, 4.0, "line one"),
            (4.5, 7.0, "line two"),
        ]
        preview = client.get(f"/api/tracks/{track_id}/preview/data")
        assert preview.status_code == 200, preview.text
        assert [(e["start"], e["end"], e["text"]) for e in preview.json()["subtitle_events"]] == [
            (0.0, 3.2, "Hook"),
            (1.0, 4.0, "line one"),
            (4.5, 7.0, "line two"),
        ]

        updated = client.put(
            f"/api/tracks/{track_id}/lyrics",
            json=_doc([(1200, 3800, "line one"), (4500, 6500, "line two"), (6600, 8000, "line three")]),
        )
        assert updated.status_code == 200, updated.text

        edl2 = _edl(client, track_id)["edl"]
        assert [(e["start"], e["end"], e["text"]) for e in edl2["subtitles"]["events"]] == [
            (1.2, 3.8, "line one"),
            (4.5, 6.5, "line two"),
            (6.6, 8.0, "line three"),
        ]
        preview2 = client.get(f"/api/tracks/{track_id}/preview/data").json()["subtitle_events"]
        assert [e["text"] for e in preview2] == ["Hook", "line one", "line two", "line three"]
        assert preview2[1]["start"] == 1.2

        lrc = "[00:02.00]imported one\n[00:05.00]imported two\n"
        imported = client.post(
            f"/api/tracks/{track_id}/lyrics/import",
            files={"file": ("sync.lrc", lrc.encode("utf-8"), "text/plain")},
        )
        assert imported.status_code == 200, imported.text
        edl3 = _edl(client, track_id)["edl"]
        assert [e["text"] for e in edl3["subtitles"]["events"]] == ["imported one", "imported two"]
        preview3 = client.get(f"/api/tracks/{track_id}/preview/data").json()["subtitle_events"]
        assert [e["text"] for e in preview3] == ["Hook", "imported one", "imported two"]

def test_generate_lyrics_syncs_existing_edl_subtitles(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client, "M4 Lyrics Gen Sync")
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"], title="Hook")
        track_id = track["id"]
        _upload(client, project_id, CLIPS / "clip_01.mp4")

        planned = client.post(f"/api/tracks/{track_id}/footage/plan", json={"variant": 1})
        assert planned.status_code == 202, planned.text
        assert planned.json()["job"]["status"] == "done"

        generated = client.post(f"/api/tracks/{track_id}/lyrics/generate?duration_limit_sec=12")
        assert generated.status_code == 200, generated.text
        body = generated.json()
        assert len(body["lyrics"]["lines"]) >= 1

        edl = _edl(client, track_id)["edl"]
        preview = client.get(f"/api/tracks/{track_id}/preview/data").json()["subtitle_events"]
        # Hook + generated lines should be visible in preview and persisted in EDL.
        assert len(edl["subtitles"]["events"]) == len(body["lyrics"]["lines"])
        assert [e["text"] for e in preview][1:] == [line["text"] for line in body["lyrics"]["lines"]]
