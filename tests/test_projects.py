from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.contracts import ProjectManifest
from app.db.models import OAuthToken, Project
from tests.fakes import FakeDrive, FakeOAuth
from tests.helpers import fake_client, login_google

CLIENT_CREDS = {
    "google_client_id": "cid",
    "google_client_secret": "secret",
}


def _create_project(client: Any, name: str = "Track Promo", **extra: Any):  # type: ignore[no-untyped-def]
    response = client.post("/api/projects", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def _drive_folder(drive: FakeDrive, name: str) -> str:
    matches = drive.find_by_name("root", name)
    assert len(matches) == 1, f"expected one root folder named {name!r}"
    return matches[0].id


def test_create_project_creates_drive_folder_and_manifest(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        payload = _create_project(client)

        project = payload["project"]
        assert project["name"] == "Track Promo"
        assert project["slug"] == "track-promo"
        assert project["revision"] == 1
        assert project["synced_revision"] == 1
        assert project["sync_status"] == "synced"
        assert payload["sync"]["status"] == "synced"
        assert payload["sync"]["action"] == "created"

        root_id = _drive_folder(drive, "AI Content Factory")
        folder_name = f"track-promo__{project['id']}"
        folders = drive.find_by_name(root_id, folder_name)
        assert len(folders) == 1
        project_folder_id = folders[0].id
        assert project["drive_folder_id"] == project_folder_id

        manifests = drive.find_by_name(project_folder_id, "project.json")
        assert len(manifests) == 1
        remote_manifest = drive.read_json(manifests[0].id)
        assert remote_manifest["project_id"] == project["id"]
        assert remote_manifest["revision"] == 1
        assert remote_manifest["slug"] == "track-promo"
        assert remote_manifest["device_id"]
        assert remote_manifest["updated_at"].endswith("Z")
        assert remote_manifest["schema_version"] == 1
        # No absolute paths or local workspace paths may leak into project.json.
        manifest_text = json.dumps(remote_manifest)
        assert str(workspace).replace("\\", "/") not in manifest_text
        assert "C:/" not in manifest_text and "C:\\" not in manifest_text

        # Local copy exists too, and DB is consistent.
        local_manifest = workspace / "acf.sqlite3"
        assert local_manifest.is_file()
        detail = client.get(f"/api/projects/{project['id']}").json()
        assert detail["manifest"]["revision"] == 1
        assert detail["local_dir"] == f"{detail['project']['id']}" or detail["local_dir"].endswith(
            f"/projects/{project['id']}"
        )
        assert not Path(detail["local_dir"]).is_absolute()
        remote_names = {item["name"] for item in detail["remote_files"]}
        assert "project.json" in remote_names
        assert detail["storage"]["drive_bytes"] == manifests[0].data.__len__()


def test_project_slug_transliteration_and_uniqueness(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(tmp_path / "ws", oauth=oauth, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        first = _create_project(client, "Мой Трек")["project"]
        second = _create_project(client, "Мой Трек")["project"]
        assert first["slug"] == "moy-trek"
        assert second["slug"] == "moy-trek-2"

        explicit = _create_project(client, "Explicit", slug="Custom Slug")["project"]
        assert explicit["slug"] == "custom-slug"

        empty = client.post("/api/projects", json={"name": "   "})
        assert empty.status_code == 400
        assert empty.json()["detail"]["code"] == "invalid_project"


def test_patch_project_bumps_revision_and_uploads_backup(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        created = _create_project(client)["project"]
        project_id = created["id"]
        folder_id = created["drive_folder_id"]

        response = client.patch(
            f"/api/projects/{project_id}",
            json={"name": "Renamed Promo", "settings": {"fps": 60}},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["project"]["revision"] == 2
        assert payload["project"]["synced_revision"] == 2
        assert payload["project"]["sync_status"] == "synced"
        assert payload["sync"]["action"] == "pushed"
        assert payload["manifest"]["name"] == "Renamed Promo"
        assert payload["manifest"]["settings"]["fps"] == 60
        assert payload["project"]["name"] == "Renamed Promo"

        manifests = drive.find_by_name(folder_id, "project.json")
        assert len(manifests) == 1
        remote = drive.read_json(manifests[0].id)
        assert remote["revision"] == 2
        assert remote["name"] == "Renamed Promo"
        assert remote["settings"]["fps"] == 60

        project_dir = workspace / client.get("/api/me").json()["user"]["id"] / "projects" / project_id
        backup = json.loads((project_dir / "project.json.bak").read_text(encoding="utf-8"))
        assert backup["revision"] == 1
        assert backup["name"] == "Track Promo"

        # No-op patch does not bump the revision and does not touch Drive.
        noop = client.patch(f"/api/projects/{project_id}", json={"name": "Renamed Promo"})
        assert noop.status_code == 200
        assert noop.json()["sync"] is None
        assert noop.json()["project"]["revision"] == 2

        invalid = client.patch(f"/api/projects/{project_id}", json={"settings": {"fps": 999}})
        assert invalid.status_code == 400


def test_manual_file_placed_in_drive_folder_is_visible(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        project = _create_project(client)["project"]
        folder_id = project["drive_folder_id"]

        drive.add_file(folder_id, "manual.txt", "added by hand", "text/plain")
        drive.add_file(folder_id, "clips", b"", "application/vnd.google-apps.folder")
        drive.add_file(folder_id, "audio.mp3", b"ID3" + b"\x00" * 10, "audio/mpeg")

        synced = client.post(f"/api/projects/{project['id']}/sync")
        assert synced.status_code == 200
        body = synced.json()
        assert body["sync"]["status"] == "synced"
        assert body["project"]["remote_files_count"] == 3

        detail = client.get(f"/api/projects/{project['id']}").json()
        names = {item["name"] for item in detail["remote_files"]}
        assert {"manual.txt", "audio.mp3", "clips", "project.json"} <= names
        drive_bytes = detail["storage"]["drive_bytes"]
        # project.json + manual.txt (14 bytes) + audio.mp3 (13 bytes); folders count as 0.
        assert drive_bytes > len("added by hand")


def test_refresh_discovers_project_folder_created_in_drive(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        root_id = drive.add_folder("AI Content Factory", "root")
        remote_project_id = str(uuid.uuid4())
        folder_id = drive.add_folder("other-device-promo__" + remote_project_id, root_id)
        manifest = {
            "schema_version": 1,
            "project_id": remote_project_id,
            "name": "From Another Device",
            "slug": "from-another-device",
            "revision": 4,
            "device_id": "other-device",
            "updated_at": "2026-12-16T09:00:00Z",
            "status": "draft",
            "settings": {"fps": 24, "resolution": [720, 1280], "default_style_id": None},
        }
        drive.add_file(
            folder_id,
            "project.json",
            json.dumps(manifest),
            "application/json",
        )

        refresh = client.post("/api/drive/refresh")
        assert refresh.status_code == 200, refresh.text
        body = refresh.json()
        assert len(body["discovered"]) == 1
        assert body["discovered"][0]["id"] == remote_project_id
        assert body["discovered"][0]["revision"] == 4
        assert body["changes"]["initialized"] is True

        projects = client.get("/api/projects").json()["projects"]
        ids = {item["id"] for item in projects}
        assert remote_project_id in ids

        detail = client.get(f"/api/projects/{remote_project_id}").json()
        assert detail["manifest"]["name"] == "From Another Device"
        assert detail["manifest"]["revision"] == 4

        # Refreshing again does not duplicate or re-discover it.
        again = client.post("/api/drive/refresh").json()
        assert again["discovered"] == []

        # Now an empty folder without project.json is ignored.
        drive.add_folder("random-folder", root_id)
        assert client.post("/api/drive/refresh").json()["discovered"] == []


def test_project_opens_after_restart(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        created = _create_project(client, "Persistent Project")["project"]
        project_id = created["id"]
        folder_id = created["drive_folder_id"]

    # "Restart": a fresh app/database/session against the same workspace and Drive.
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        assert client.get("/api/projects").status_code == 401
        login_google(client, oauth)
        projects = client.get("/api/projects").json()["projects"]
        assert [item["id"] for item in projects] == [project_id]
        assert projects[0]["sync_status"] == "synced"

        detail = client.get(f"/api/projects/{project_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["manifest"]["name"] == "Persistent Project"
        assert body["manifest"]["revision"] == 1

        # Drive still has the same folder with project.json.
        manifests = drive.find_by_name(folder_id, "project.json")
        assert len(manifests) == 1
        assert drive.read_json(manifests[0].id)["project_id"] == project_id

        # Session cookie would also survive restart (no re-login needed).
        cookie = client.cookies.get("acf_session")
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        client.cookies.set("acf_session", cookie)
        assert client.get("/api/projects").status_code == 200


def test_storage_dashboard_reports_quota_and_project_sizes(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        project = _create_project(client)["project"]

        response = client.get("/api/storage")
        assert response.status_code == 200
        body = response.json()
        drive_info = body["drive"]
        assert drive_info["connected"] is True
        assert drive_info["scope_mode"] == "full"
        assert drive_info["quota_bytes"] == 15 * 1024**3
        assert drive_info["usage_bytes"] == 2 * 1024**3
        assert drive_info["available_bytes"] == 13 * 1024**3
        assert drive_info["error"] is None

        assert len(body["projects"]) == 1
        item = body["projects"][0]
        assert item["id"] == project["id"]
        assert item["local_bytes"] > 0
        assert item["drive_bytes"] > 0
        assert item["remote_files_count"] == 1

        local = body["local"]
        assert local["projects_bytes"] >= item["local_bytes"]
        assert local["total_bytes"] >= local["projects_bytes"]

        per_project = client.get(f"/api/projects/{project['id']}/storage").json()
        assert per_project["project_id"] == project["id"]
        assert per_project["local_bytes"] == item["local_bytes"]
        assert per_project["drive_bytes"] == item["drive_bytes"]


def test_transient_upload_failure_is_reported_and_retried(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        drive.fail_next_upload = True
        created = _create_project(client)
        project = created["project"]
        assert project["sync_status"] == "error"
        assert project["last_sync_error"] == "simulated upload failure"
        assert created["sync"]["status"] == "error"
        assert project["synced_revision"] == 0

        retried = client.post(f"/api/projects/{project['id']}/sync")
        assert retried.status_code == 200
        body = retried.json()
        assert body["sync"]["status"] == "synced"
        assert body["project"]["sync_status"] == "synced"
        assert body["project"]["last_sync_error"] is None
        assert body["project"]["synced_revision"] == 1

        root_id = _drive_folder(drive, "AI Content Factory")
        folder_id = body["project"]["drive_folder_id"]
        assert len(drive.find_by_name(root_id, f"track-promo__{project['id']}")) == 1
        assert len(drive.find_by_name(folder_id, "project.json")) == 1


def test_conflict_creates_conflict_copy_and_prefers_newer_remote(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(workspace, oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        created = _create_project(client)["project"]
        project_id = created["id"]
        folder_id = created["drive_folder_id"]

        # Local edit is saved to disk but the push fails -> local rev2, synced rev1.
        drive.fail_next_upload = True
        failed = client.patch(f"/api/projects/{project_id}", json={"name": "Local Rename"})
        assert failed.status_code == 200
        assert failed.json()["project"]["revision"] == 2
        assert failed.json()["project"]["sync_status"] == "error"
        assert failed.json()["project"]["synced_revision"] == 1

        # Another device also produces revision 2 on Drive, later in time.
        manifest_file = drive.find_by_name(folder_id, "project.json")[0]
        remote = ProjectManifest.model_validate_json(manifest_file.data)
        future = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=5)
        remote.revision = 2
        remote.name = "Remote Rename"
        remote.device_id = "other-device"
        remote.updated_at = future.strftime("%Y-%m-%dT%H:%M:%SZ")
        drive.files[manifest_file.id].data = (remote.model_dump_json(indent=2) + "\n").encode()

        synced = client.post(f"/api/projects/{project_id}/sync")
        assert synced.status_code == 200
        body = synced.json()
        assert body["sync"]["status"] == "conflict"
        assert body["sync"]["action"] == "conflict_remote"
        conflict_name = body["sync"]["conflict_file"]
        assert conflict_name.startswith("project.conflict.")
        assert conflict_name.endswith(".json")
        assert body["project"]["name"] == "Remote Rename"
        assert body["project"]["revision"] == 2
        assert body["project"]["synced_revision"] == 2
        assert body["project"]["sync_status"] == "conflict"

        # Local loser is preserved as a conflict copy, both locally and on Drive.
        me = client.get("/api/me").json()
        project_dir = workspace / me["user"]["id"] / "projects" / project_id
        local_conflict = json.loads((project_dir / conflict_name).read_text(encoding="utf-8"))
        assert local_conflict["name"] == "Local Rename"
        assert local_conflict["device_id"] != "other-device"
        drive_conflicts = drive.find_by_name(folder_id, conflict_name)
        assert len(drive_conflicts) == 1
        assert json.loads(drive_conflicts[0].data)["name"] == "Local Rename"

        # Remote winner was pulled locally.
        local_manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
        assert local_manifest["name"] == "Remote Rename"
        assert drive.read_json(manifest_file.id)["name"] == "Remote Rename"

        # A subsequent sync is clean.
        after = client.post(f"/api/projects/{project_id}/sync").json()
        assert after["sync"]["status"] == "synced"


def test_conflict_prefers_newer_local_and_pushes_it(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        created = _create_project(client)["project"]
        project_id = created["id"]
        folder_id = created["drive_folder_id"]

        # Remote edit to rev2 arrives while local is still rev1 and "synced".
        manifest_file = drive.find_by_name(folder_id, "project.json")[0]
        remote = ProjectManifest.model_validate_json(manifest_file.data)
        remote.revision = 2
        remote.name = "Remote Older"
        remote.updated_at = "2000-01-01T00:00:00Z"
        drive.files[manifest_file.id].data = (remote.model_dump_json() + "\n").encode()

        # Pull remote first (remote changed, local unchanged).
        pulled = client.post(f"/api/projects/{project_id}/sync").json()
        assert pulled["sync"]["action"] == "pulled"
        assert pulled["project"]["name"] == "Remote Older"
        assert pulled["project"]["synced_revision"] == 2

        # Pure local change is pushed without conflict.
        pushed = client.patch(f"/api/projects/{project_id}", json={"name": "Local Newer"})
        assert pushed.status_code == 200
        assert pushed.json()["sync"]["action"] == "pushed"
        assert pushed.json()["project"]["revision"] == 3
        assert drive.read_json(manifest_file.id)["name"] == "Local Newer"


def test_drive_file_changes_feed_reports_manual_additions(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        project = _create_project(client)["project"]
        folder_id = project["drive_folder_id"]

        first = client.post("/api/drive/refresh").json()
        assert first["changes"]["initialized"] is True
        assert first["changes"]["changes"] == []

        added_id = drive.add_file(folder_id, "manual_note.txt", "hello", "text/plain")
        second = client.post("/api/drive/refresh").json()
        assert second["changes"]["initialized"] is False
        file_ids = [item["file_id"] for item in second["changes"]["changes"]]
        assert added_id in file_ids
        assert any(
            item["file"] and item["file"]["name"] == "manual_note.txt"
            for item in second["changes"]["changes"]
        )


def test_local_mode_projects_work_without_drive(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        assert client.post("/api/auth/local").status_code == 200
        created = _create_project(client, "Offline Promo")
        assert created["project"]["sync_status"] == "local"
        assert created["project"]["drive_folder_id"] is None
        assert created["sync"] == {
            "status": "local",
            "action": "none",
            "message": None,
            "conflict_file": None,
        }
        project_id = created["project"]["id"]
        assert client.get(f"/api/projects/{project_id}").status_code == 200
        synced = client.post(f"/api/projects/{project_id}/sync").json()
        assert synced["sync"]["status"] == "local"

        storage = client.get("/api/storage").json()
        assert storage["drive"]["connected"] is False
        assert storage["drive"]["quota_bytes"] is None
        assert storage["local"]["projects_bytes"] > 0

        refresh = client.post("/api/drive/refresh")
        assert refresh.status_code == 409
        assert refresh.json()["detail"]["code"] == "drive_not_connected"


def test_delete_project_is_soft_and_keeps_drive_folder(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        project = _create_project(client)["project"]
        folder_id = project["drive_folder_id"]

        deleted = client.delete(f"/api/projects/{project['id']}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(f"/api/projects/{project['id']}").status_code == 404
        assert client.get("/api/projects").json()["projects"] == []
        # Drive folder and manifest are kept (no silent data loss).
        assert len(drive.find_by_name(folder_id, "project.json")) == 1
        with client.app.state.database.session_factory() as db:
            row = db.scalar(select(Project).where(Project.id == project["id"]))
            assert row is not None and row.deleted_at is not None


def test_reauth_required_blocks_drive_operations(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(tmp_path / "ws", oauth=oauth, drive=drive, **CLIENT_CREDS) as (client, _o, _d):
        login_google(client, oauth)
        with client.app.state.database.session_factory() as db:
            token_row = db.scalar(select(OAuthToken))
            assert token_row is not None
            token_row.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)
            db.commit()
        oauth.refresh_error = "invalid_grant"

        refresh = client.post("/api/drive/refresh")
        assert refresh.status_code == 401
        assert refresh.json()["detail"]["code"] == "reauth_required"
        assert client.get("/api/me").json()["drive"]["reauth_required"] is True

        # Project creation still works locally and reports the sync error.
        created = _create_project(client, "Offline Fallback")
        assert created["project"]["sync_status"] == "error"
        assert "Google" in created["project"]["last_sync_error"]


def test_drive_scope_file_mode_is_reported(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws", oauth=oauth, drive_scope="file", **CLIENT_CREDS
    ) as (client, _o, _d):
        login_google(client, oauth)
        assert client.get("/api/storage").json()["drive"]["scope_mode"] == "file"
        assert client.get("/api/settings").json()["drive_scope"] == "file"


def test_settings_endpoint_does_not_expose_secrets(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="super-secret-value",
        token_encryption_key=None,
    ) as (client, _o, _d):
        login_google(client, oauth)
        response = client.get("/api/settings")
        assert response.status_code == 200
        text = response.text
        assert "super-secret-value" not in text
        assert "fake-access-" not in text
        assert "fake-refresh-" not in text
        payload = response.json()
        assert payload["google_configured"] is True
        assert payload["drive_scope"] == "full"
        assert payload["drive_root_folder"] == "AI Content Factory"
        assert payload["device_id"]
