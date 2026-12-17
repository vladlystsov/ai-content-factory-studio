"""In-memory fakes for Google OAuth and Google Drive used by tests."""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from app.auth.google import GoogleUserInfo, OAuthError, OAuthTokenBundle
from app.drive.client import (
    FOLDER_MIME,
    ChangePage,
    DriveAuthError,
    DriveChange,
    DriveError,
    DriveFile,
    StorageQuota,
)
from app.security.sessions import pkce_challenge


class FakeOAuth:
    """Fake Google OAuth client with real PKCE verification of the stored verifier."""

    def __init__(self, user: GoogleUserInfo | None = None) -> None:
        self.user = user or GoogleUserInfo(
            sub="google-sub-1",
            email="artist@example.com",
            name="Test Artist",
            picture_url="https://example.com/avatar.png",
            locale="ru",
        )
        self.authorize_calls: list[dict[str, Any]] = []
        self.exchanged_codes: list[dict[str, Any]] = []
        self.revoked_tokens: list[str] = []
        self.refresh_error: str | None = None
        self._codes: dict[str, dict[str, str]] = {}
        self._counter = itertools.count(1)
        self._pending: dict[str, str] = {}

    # --- flow helpers for tests
    def build_authorize_url(
        self,
        *,
        scopes: list[str],
        state: str,
        code_challenge: str,
        redirect_uri: str | None = None,
    ) -> str:
        self.authorize_calls.append(
            {
                "scopes": list(scopes),
                "state": state,
                "code_challenge": code_challenge,
                "redirect_uri": redirect_uri,
            }
        )
        self._pending[state] = code_challenge
        return "https://accounts.google.test/o/oauth2/auth?" + urlencode(
            {
                "state": state,
                "scope": " ".join(scopes),
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "response_type": "code",
                "redirect_uri": redirect_uri or "",
            }
        )

    def issue_code(self, state: str) -> str:
        """Simulate the user granting consent and Google redirecting back with a code."""
        code = f"fake-code-{next(self._counter)}"
        self._codes[code] = {"challenge": self._pending.pop(state), "state": state}
        return code

    # --- OAuth client protocol
    def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> OAuthTokenBundle:
        record = self._codes.pop(code, None)
        if record is None:
            raise OAuthError("invalid_grant", "unknown code")
        if pkce_challenge(code_verifier) != record["challenge"]:
            raise OAuthError("invalid_grant", "PKCE verifier mismatch")
        self.exchanged_codes.append(
            {"code": code, "redirect_uri": redirect_uri, "verifier_checked": True}
        )
        return OAuthTokenBundle(
            access_token=f"fake-access-{next(self._counter)}",
            refresh_token=f"fake-refresh-{next(self._counter)}",
            expires_in=3600,
            scope="openid email profile https://www.googleapis.com/auth/drive",
        )

    def refresh_token(self, *, refresh_token: str) -> OAuthTokenBundle:
        if self.refresh_error:
            raise OAuthError(self.refresh_error, "refresh rejected")
        if not refresh_token.startswith("fake-refresh-"):
            raise OAuthError("invalid_grant", "unknown refresh token")
        return OAuthTokenBundle(
            access_token=f"fake-access-{next(self._counter)}",
            refresh_token=None,
            expires_in=3600,
            scope="openid email profile https://www.googleapis.com/auth/drive",
        )

    def fetch_userinfo(self, access_token: str) -> GoogleUserInfo:
        if not access_token.startswith("fake-access-"):
            raise OAuthError("invalid_token", "unknown access token")
        return self.user

    def revoke_token(self, token: str) -> None:
        self.revoked_tokens.append(token)


@dataclass
class _StoredFile:
    id: str
    name: str
    mime_type: str
    parents: list[str]
    data: bytes = b""
    trashed: bool = False
    modified_time: str = "2026-12-17T10:00:00Z"

    def to_drive_file(self) -> DriveFile:
        is_folder = self.mime_type == FOLDER_MIME
        return DriveFile(
            id=self.id,
            name=self.name,
            mime_type=self.mime_type,
            size=None if is_folder else len(self.data),
            modified_time=self.modified_time,
            parents=tuple(self.parents),
            trashed=self.trashed,
        )


@dataclass
class FakeDrive:
    """In-memory Drive shared by all FakeDriveClient instances created for it."""

    root_folder_name: str | None = None
    quota: StorageQuota = field(
        default_factory=lambda: StorageQuota(
            limit_bytes=15 * 1024**3, usage_bytes=2 * 1024**3, usage_in_drive_bytes=1024**3
        )
    )
    files: dict[str, _StoredFile] = field(default_factory=dict)
    changes: list[dict[str, Any]] = field(default_factory=list)
    token_counter: int = 1
    change_counter: int = 1
    _id_counter: itertools.count = field(default_factory=lambda: itertools.count(1))
    unauthorized_tokens: set[str] = field(default_factory=set)
    fail_next_upload: bool = False

    def client(self, access_token: str) -> FakeDriveClient:
        return FakeDriveClient(self, access_token)

    # --- seed helpers
    def add_folder(self, name: str, parent_id: str = "root") -> str:
        file_id = f"folder-{next(self._id_counter)}"
        self.files[file_id] = _StoredFile(
            id=file_id, name=name, mime_type=FOLDER_MIME, parents=[parent_id]
        )
        return file_id

    def add_file(
        self,
        parent_id: str,
        name: str,
        data: bytes | str,
        mime_type: str = "application/octet-stream",
    ) -> str:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        file_id = f"file-{next(self._id_counter)}"
        self.files[file_id] = _StoredFile(
            id=file_id, name=name, mime_type=mime_type, parents=[parent_id], data=raw
        )
        self._record_change(file_id, "created")
        return file_id

    def children(self, parent_id: str) -> list[_StoredFile]:
        return [
            item
            for item in self.files.values()
            if not item.trashed and parent_id in item.parents
        ]

    def find_by_name(self, parent_id: str, name: str) -> list[_StoredFile]:
        return [item for item in self.children(parent_id) if item.name == name]

    def read_json(self, file_id: str) -> dict[str, Any]:
        return json.loads(self.files[file_id].data.decode("utf-8"))

    def _record_change(self, file_id: str, change_type: str, removed: bool = False) -> None:
        self.changes.append(
            {
                "token": str(self.change_counter),
                "file_id": file_id,
                "change_type": change_type,
                "removed": removed,
            }
        )
        self.change_counter += 1


class FakeDriveClient:
    def __init__(self, drive: FakeDrive, access_token: str) -> None:
        self.drive = drive
        self.access_token = access_token
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def _check_token(self) -> None:
        if self.access_token in self.drive.unauthorized_tokens:
            raise DriveAuthError()

    def _get(self, file_id: str) -> _StoredFile:
        item = self.drive.files.get(file_id)
        if item is None or item.trashed:
            raise DriveError(404, f"File not found: {file_id}")
        return item

    def find_child(
        self, parent_id: str, name: str, *, mime_type: str | None = None
    ) -> DriveFile | None:
        self._check_token()
        for item in self.drive.find_by_name(parent_id, name):
            if mime_type is None or item.mime_type == mime_type:
                return item.to_drive_file()
        return None

    def find_folder(self, parent_id: str, name: str) -> DriveFile | None:
        return self.find_child(parent_id, name, mime_type=FOLDER_MIME)

    def list_folder(self, folder_id: str) -> list[DriveFile]:
        self._check_token()
        return [item.to_drive_file() for item in self.drive.children(folder_id)]

    def create_folder(self, name: str, parent_id: str) -> DriveFile:
        self._check_token()
        file_id = f"folder-{next(self.drive._id_counter)}"
        item = _StoredFile(id=file_id, name=name, mime_type=FOLDER_MIME, parents=[parent_id])
        self.drive.files[file_id] = item
        self.drive._record_change(file_id, "created")
        return item.to_drive_file()

    def download_file(self, file_id: str) -> bytes:
        self._check_token()
        return self._get(file_id).data

    def upload_file(
        self,
        folder_id: str,
        name: str,
        data: bytes,
        mime_type: str,
        *,
        file_id: str | None = None,
    ) -> DriveFile:
        self._check_token()
        if self.drive.fail_next_upload:
            self.drive.fail_next_upload = False
            raise DriveError(500, "simulated upload failure")
        if file_id is not None:
            item = self._get(file_id)
            item.name = name
            item.data = data
            item.mime_type = mime_type
            item.modified_time = "2026-12-17T11:00:00Z"
            self.drive._record_change(file_id, "updated")
            return item.to_drive_file()
        new_id = f"file-{next(self.drive._id_counter)}"
        item = _StoredFile(
            id=new_id,
            name=name,
            mime_type=mime_type,
            parents=[folder_id],
            data=data,
            modified_time="2026-12-17T11:00:00Z",
        )
        self.drive.files[new_id] = item
        self.drive._record_change(new_id, "created")
        return item.to_drive_file()

    def get_about(self) -> StorageQuota:
        self._check_token()
        return self.drive.quota

    def get_start_page_token(self) -> str:
        self._check_token()
        self.drive.token_counter = self.drive.change_counter
        return str(self.drive.token_counter)

    def list_changes(self, page_token: str) -> ChangePage:
        self._check_token()
        if not page_token.isdigit() or int(page_token) > self.drive.change_counter:
            raise DriveError(410, "Invalid page token")
        start = int(page_token)
        changes: list[DriveChange] = []
        for raw in self.drive.changes:
            if int(raw["token"]) < start:
                continue
            item = self.drive.files.get(raw["file_id"])
            changes.append(
                DriveChange(
                    file_id=raw["file_id"],
                    change_type=raw["change_type"],
                    removed=bool(raw["removed"]),
                    file=item.to_drive_file() if item and not raw["removed"] else None,
                )
            )
        new_token = str(self.drive.change_counter)
        self.drive.token_counter = self.drive.change_counter
        return ChangePage(changes=tuple(changes), new_token=new_token)
