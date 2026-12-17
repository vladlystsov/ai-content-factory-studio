from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.auth.google import GoogleOAuthClient, OAuthError
from app.config import Settings
from app.drive.client import (
    FOLDER_MIME,
    DriveAuthError,
    DriveError,
    GoogleDriveClient,
)

API = "https://drive.test/drive/v3"
UPLOAD = "https://drive.test/upload/drive/v3"


def _drive_client(handler: Any, **kwargs: Any) -> GoogleDriveClient:
    transport = httpx.MockTransport(handler)
    return GoogleDriveClient(
        "test-access-token",
        api_base=API,
        upload_base=UPLOAD,
        transport=transport,
        **kwargs,
    )


def test_find_child_builds_escaped_query_and_parses_file() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "files": [
                    {
                        "id": "folder-1",
                        "name": "AI Content Factory",
                        "mimeType": FOLDER_MIME,
                        "parents": ["root"],
                    }
                ]
            },
        )

    client = _drive_client(handler)
    found = client.find_child("root", "AI Content Factory", mime_type=FOLDER_MIME)
    assert found is not None
    assert found.id == "folder-1"
    assert found.is_folder is True
    assert found.parents == ("root",)

    request = seen[0]
    assert request.headers["Authorization"] == "Bearer test-access-token"
    assert request.url.path == "/drive/v3/files"
    query = request.url.params["q"]
    assert "name = 'AI Content Factory'" in query
    assert "'root' in parents" in query
    assert "trashed = false" in query
    assert f"mimeType = '{FOLDER_MIME}'" in query
    assert request.url.params["fields"].startswith("files(")


def test_find_child_escapes_quotes_and_returns_none_for_empty() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"files": []})

    client = _drive_client(handler)
    assert client.find_child("root", "O'Brien\\Folder") is None
    query = seen[0].url.params["q"]
    assert "O\\'Brien\\\\Folder" in query


def test_create_folder_and_list_folder_paginates() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["mimeType"] == FOLDER_MIME
            assert body["parents"] == ["root"]
            return httpx.Response(
                200, json={"id": "new-folder", "name": body["name"], "mimeType": FOLDER_MIME}
            )
        page = request.url.params.get("pageToken")
        if page is None:
            return httpx.Response(
                200,
                json={
                    "files": [{"id": "f1", "name": "a.txt", "size": "5"}],
                    "nextPageToken": "page-2",
                },
            )
        return httpx.Response(200, json={"files": [{"id": "f2", "name": "b.txt", "size": "7"}]})

    client = _drive_client(handler)
    folder = client.create_folder("My Project", "root")
    assert folder.id == "new-folder"

    files = client.list_folder("new-folder")
    assert [item.name for item in files] == ["a.txt", "b.txt"]
    assert files[0].size == 5 and files[1].size == 7
    list_requests = [req for req in seen if req.method == "GET"]
    assert len(list_requests) == 2
    assert list_requests[1].url.params["pageToken"] == "page-2"
    assert "'new-folder' in parents" in list_requests[0].url.params["q"]


def test_download_and_multipart_upload_new_file() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=b'{"hello": "world"}')
        return httpx.Response(
            200, json={"id": "file-1", "name": "project.json", "mimeType": "application/json"}
        )

    client = _drive_client(handler)
    assert client.download_file("file-1") == b'{"hello": "world"}'
    assert seen[0].url.params["alt"] == "media"

    uploaded = client.upload_file(
        "folder-1", "project.json", b'{"a": 1}', "application/json"
    )
    assert uploaded.id == "file-1"
    upload_request = seen[1]
    assert upload_request.method == "POST"
    assert upload_request.url.path == "/upload/drive/v3/files"
    assert upload_request.url.params["uploadType"] == "multipart"
    content_type = upload_request.headers["content-type"]
    assert content_type.startswith("multipart/related; boundary=")
    assert b'Content-Type: application/json; charset=UTF-8' in upload_request.content
    assert json.loads(b'{"a": 1}') == {"a": 1}
    assert b'{"a": 1}' in upload_request.content
    assert b'"parents": ["folder-1"]' in upload_request.content or b'"parents":["folder-1"]' in upload_request.content


def test_multipart_upload_updates_existing_file_with_patch() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "existing-id", "name": "project.json"})

    client = _drive_client(handler)
    result = client.upload_file(
        "folder-1", "project.json", b"{}", "application/json", file_id="existing-id"
    )
    assert result.id == "existing-id"
    request = seen[0]
    assert request.method == "PATCH"
    assert request.url.path == "/upload/drive/v3/files/existing-id"
    # Updating must not re-parent the file.
    assert b"parents" not in request.content


def test_resumable_upload_for_large_payloads() -> None:
    seen: list[httpx.Request] = []
    payload = b"x" * 128
    session_url = "https://upload.test/session/abc"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            assert request.url.params["uploadType"] == "resumable"
            assert request.headers["X-Upload-Content-Length"] == "128"
            assert request.headers["X-Upload-Content-Type"] == "application/octet-stream"
            metadata = json.loads(request.content)
            assert metadata["name"] == "clip.bin"
            assert metadata["parents"] == ["folder-1"]
            return httpx.Response(200, headers={"Location": session_url})
        if str(request.url) == session_url:
            assert request.method == "PUT"
            assert request.content == payload
            assert request.headers["Content-Length"] == "128"
            return httpx.Response(
                200, json={"id": "big-1", "name": "clip.bin", "size": "128"}
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    client = _drive_client(handler, resumable_threshold=64)
    uploaded = client.upload_file("folder-1", "clip.bin", payload, "application/octet-stream")
    assert uploaded.id == "big-1"
    assert uploaded.size == 128
    assert [req.method for req in seen] == ["POST", "PUT"]


def test_about_parses_quota() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/drive/v3/about"
        assert request.url.params["fields"] == "storageQuota"
        return httpx.Response(
            200,
            json={"storageQuota": {"limit": "1000", "usage": "250", "usageInDrive": "200"}},
        )

    client = _drive_client(handler)
    quota = client.get_about()
    assert quota.limit_bytes == 1000
    assert quota.usage_bytes == 250
    assert quota.usage_in_drive_bytes == 200
    assert quota.available_bytes == 750


def test_changes_feed_paginates_and_handles_start_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/changes/startPageToken"):
            return httpx.Response(200, json={"startPageToken": "40"})
        page = request.url.params["pageToken"]
        if page == "40":
            return httpx.Response(
                200,
                json={
                    "nextPageToken": "41",
                    "changes": [
                        {
                            "fileId": "f1",
                            "changeType": "file",
                            "file": {"id": "f1", "name": "manual.txt", "mimeType": "text/plain"},
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "newStartPageToken": "42",
                "changes": [
                    {"fileId": "f2", "removed": True, "file": {"id": "f2", "name": "old.txt"}}
                ],
            },
        )

    client = _drive_client(handler)
    assert client.get_start_page_token() == "40"
    page = client.list_changes("40")
    assert page.new_token == "42"
    assert len(page.changes) == 2
    assert page.changes[0].file is not None and page.changes[0].file.name == "manual.txt"
    assert page.changes[1].removed is True


def test_drive_error_mapping() -> None:
    def unauthorized(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid Credentials"}})

    with pytest.raises(DriveAuthError):
        _drive_client(unauthorized).get_about()

    def not_found(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "File not found: xyz"}})

    with pytest.raises(DriveError) as exc_info:
        _drive_client(not_found).download_file("xyz")
    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "File not found: xyz"

    def gone(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(410, json={"error": {"message": "Page token not valid"}})

    with pytest.raises(DriveError) as gone_info:
        _drive_client(gone).list_changes("stale")
    assert gone_info.value.status_code == 410

    def network_failure(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(DriveError) as net_info:
        _drive_client(network_failure).get_about()
    assert net_info.value.status_code is None
    assert "Drive network error" in net_info.value.message


def _oauth_settings() -> Settings:
    return Settings(
        google_client_id="cid.apps.googleusercontent.com",
        google_client_secret="secret",
        google_redirect_uri="http://127.0.0.1:8000/auth/google/callback",
    )


def test_oauth_exchange_refresh_userinfo_and_revoke_with_mock_transport() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path == "/token":
            form = dict(httpx.QueryParams(request.content.decode()))
            if form["grant_type"] == "authorization_code":
                assert form["code"] == "the-code"
                assert form["code_verifier"] == "the-verifier"
                assert form["client_id"] == "cid.apps.googleusercontent.com"
                assert form["client_secret"] == "secret"
                return httpx.Response(
                    200,
                    json={
                        "access_token": "access-1",
                        "refresh_token": "refresh-1",
                        "expires_in": 3599,
                        "scope": "openid email https://www.googleapis.com/auth/drive",
                        "token_type": "Bearer",
                    },
                )
            assert form["grant_type"] == "refresh_token"
            assert form["refresh_token"] == "refresh-1"
            return httpx.Response(
                200, json={"access_token": "access-2", "expires_in": 3600}
            )
        if path.endswith("/userinfo"):
            assert request.headers["Authorization"] == "Bearer access-1"
            return httpx.Response(
                200,
                json={
                    "sub": "sub-42",
                    "email": "artist@example.com",
                    "name": "Artist",
                    "picture": "https://example.com/p.png",
                    "locale": "ru",
                },
            )
        if path == "/revoke":
            assert "token=refresh-1" in request.content.decode()
            return httpx.Response(200)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    oauth = GoogleOAuthClient(_oauth_settings(), transport=transport)

    bundle = oauth.exchange_code(code="the-code", redirect_uri="http://127.0.0.1/cb", code_verifier="the-verifier")
    assert bundle.access_token == "access-1"
    assert bundle.refresh_token == "refresh-1"
    assert bundle.expires_in == 3599
    assert "auth/drive" in bundle.scope

    info = oauth.fetch_userinfo("access-1")
    assert info.sub == "sub-42"
    assert info.email == "artist@example.com"
    assert info.name == "Artist"
    assert info.locale == "ru"

    refreshed = oauth.refresh_token(refresh_token="refresh-1")
    assert refreshed.access_token == "access-2"
    assert refreshed.refresh_token is None

    oauth.revoke_token("refresh-1")
    assert [req.url.path for req in seen] == ["/token", "/v1/userinfo", "/token", "/revoke"]


def test_oauth_errors_are_parsed_without_leaking_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(
                400, json={"error": "invalid_grant", "error_description": "Token has been revoked."}
            )
        return httpx.Response(
            401, json={"error": {"status": "UNAUTHENTICATED", "message": "Invalid token"}}
        )

    oauth = GoogleOAuthClient(_oauth_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(OAuthError) as exc_info:
        oauth.refresh_token(refresh_token="expired-refresh-token")
    assert exc_info.value.code == "invalid_grant"
    assert "expired-refresh-token" not in str(exc_info.value)

    with pytest.raises(OAuthError) as info_exc:
        oauth.fetch_userinfo("bad-access-token")
    assert info_exc.value.code == "UNAUTHENTICATED"
