from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from app.config import Settings

FOLDER_MIME = "application/vnd.google-apps.folder"
FILE_FIELDS = "id,name,mimeType,size,modifiedTime,parents,trashed"
DEFAULT_API_BASE = "https://www.googleapis.com/drive/v3"
DEFAULT_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"
DEFAULT_TIMEOUT_SEC = 30.0
DEFAULT_RESUMABLE_THRESHOLD = 5 * 1024 * 1024


class DriveError(RuntimeError):
    """Non-auth Drive failure (network, quota, invalid request, ...)."""

    def __init__(self, status_code: int | None, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(message)


class DriveAuthError(DriveError):
    """Drive rejected the access token (HTTP 401)."""

    def __init__(self, message: str = "Google Drive authorization failed") -> None:
        super().__init__(401, message)


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    mime_type: str
    size: int | None = None
    modified_time: str | None = None
    parents: tuple[str, ...] = ()
    trashed: bool = False

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "mime_type": self.mime_type,
            "size": self.size,
            "modified_time": self.modified_time,
            "is_folder": self.is_folder,
        }


@dataclass(frozen=True)
class StorageQuota:
    limit_bytes: int | None
    usage_bytes: int | None
    usage_in_drive_bytes: int | None

    @property
    def available_bytes(self) -> int | None:
        if self.limit_bytes is None or self.usage_bytes is None:
            return None
        return max(0, self.limit_bytes - self.usage_bytes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "quota_bytes": self.limit_bytes,
            "usage_bytes": self.usage_bytes,
            "usage_in_drive_bytes": self.usage_in_drive_bytes,
            "available_bytes": self.available_bytes,
        }


@dataclass(frozen=True)
class DriveChange:
    file_id: str
    change_type: str
    removed: bool
    file: DriveFile | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_id": self.file_id,
            "change_type": self.change_type,
            "removed": self.removed,
            "file": self.file.to_dict() if self.file else None,
        }


@dataclass(frozen=True)
class ChangePage:
    changes: tuple[DriveChange, ...]
    new_token: str


class DriveClient(Protocol):
    def close(self) -> None: ...
    def find_child(
        self, parent_id: str, name: str, *, mime_type: str | None = None
    ) -> DriveFile | None: ...
    def find_folder(self, parent_id: str, name: str) -> DriveFile | None: ...
    def list_folder(self, folder_id: str) -> list[DriveFile]: ...
    def create_folder(self, name: str, parent_id: str) -> DriveFile: ...
    def download_file(self, file_id: str) -> bytes: ...
    def upload_file(
        self,
        folder_id: str,
        name: str,
        data: bytes,
        mime_type: str,
        *,
        file_id: str | None = None,
    ) -> DriveFile: ...
    def get_about(self) -> StorageQuota: ...
    def get_start_page_token(self) -> str: ...
    def list_changes(self, page_token: str) -> ChangePage: ...


def _quote_query_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_file(raw: dict[str, Any]) -> DriveFile:
    return DriveFile(
        id=str(raw.get("id") or ""),
        name=str(raw.get("name") or ""),
        mime_type=str(raw.get("mimeType") or "application/octet-stream"),
        size=_int_or_none(raw.get("size")),
        modified_time=raw.get("modifiedTime"),
        parents=tuple(str(parent) for parent in (raw.get("parents") or ())),
        trashed=bool(raw.get("trashed", False)),
    )


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])[:300]
        if isinstance(error, str):
            return error[:300]
    return (response.text or f"HTTP {response.status_code}")[:300]


class GoogleDriveClient:
    """Thin async-free wrapper around Drive REST v3 (files, resumable upload, changes, about)."""

    def __init__(
        self,
        access_token: str,
        *,
        api_base: str = DEFAULT_API_BASE,
        upload_base: str = DEFAULT_UPLOAD_BASE,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        resumable_threshold: int = DEFAULT_RESUMABLE_THRESHOLD,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._access_token = access_token
        self.api_base = api_base.rstrip("/")
        self.upload_base = upload_base.rstrip("/")
        self.resumable_threshold = resumable_threshold
        self._http = httpx.Client(timeout=timeout, transport=transport)

    @classmethod
    def from_settings(
        cls, access_token: str, settings: Settings, *, transport: httpx.BaseTransport | None = None
    ) -> GoogleDriveClient:
        return cls(
            access_token,
            api_base=settings.drive_api_base,
            upload_base=settings.drive_upload_base,
            timeout=max(settings.oauth_timeout_sec, 30.0),
            resumable_threshold=settings.resumable_upload_threshold,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> GoogleDriveClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ HTTP helpers
    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._access_token}", **kwargs.pop("headers", {})}
        try:
            response = self._http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise DriveError(None, f"Drive network error: {type(exc).__name__}") from exc
        if response.status_code == 401:
            raise DriveAuthError()
        if response.status_code >= 400:
            raise DriveError(response.status_code, _error_message(response))
        return response

    def _parse_json(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise DriveError(response.status_code, "Drive returned a non-JSON response") from exc
        if not isinstance(payload, dict):
            raise DriveError(response.status_code, "Drive returned an unexpected JSON payload")
        return payload

    # ------------------------------------------------------------------ Files
    def find_child(
        self, parent_id: str, name: str, *, mime_type: str | None = None
    ) -> DriveFile | None:
        query = (
            f"name = '{_quote_query_value(name)}' "
            f"and '{_quote_query_value(parent_id)}' in parents and trashed = false"
        )
        if mime_type:
            query += f" and mimeType = '{_quote_query_value(mime_type)}'"
        response = self._request(
            "GET",
            f"{self.api_base}/files",
            params={
                "q": query,
                "spaces": "drive",
                "pageSize": 10,
                "fields": f"files({FILE_FIELDS})",
            },
        )
        files = self._parse_json(response).get("files") or []
        return _parse_file(files[0]) if files else None

    def find_folder(self, parent_id: str, name: str) -> DriveFile | None:
        return self.find_child(parent_id, name, mime_type=FOLDER_MIME)

    def list_folder(self, folder_id: str) -> list[DriveFile]:
        query = f"'{_quote_query_value(folder_id)}' in parents and trashed = false"
        files: list[DriveFile] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "q": query,
                "spaces": "drive",
                "pageSize": 1000,
                "orderBy": "folder,name",
                "fields": f"nextPageToken,files({FILE_FIELDS})",
            }
            if page_token:
                params["pageToken"] = page_token
            payload = self._parse_json(
                self._request("GET", f"{self.api_base}/files", params=params)
            )
            files.extend(_parse_file(raw) for raw in (payload.get("files") or []))
            page_token = payload.get("nextPageToken")
            if not page_token:
                break
        return files

    def create_folder(self, name: str, parent_id: str) -> DriveFile:
        response = self._request(
            "POST",
            f"{self.api_base}/files",
            params={"fields": FILE_FIELDS},
            json={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
        )
        return _parse_file(self._parse_json(response))

    def download_file(self, file_id: str) -> bytes:
        response = self._request(
            "GET",
            f"{self.api_base}/files/{quote(file_id, safe='')}",
            params={"alt": "media"},
        )
        return response.content

    def upload_file(
        self,
        folder_id: str,
        name: str,
        data: bytes,
        mime_type: str,
        *,
        file_id: str | None = None,
    ) -> DriveFile:
        metadata: dict[str, Any] = {"name": name}
        if file_id is None:
            metadata["parents"] = [folder_id]
        if len(data) > self.resumable_threshold:
            return self._resumable_upload(metadata, data, mime_type, file_id)
        return self._multipart_upload(metadata, data, mime_type, file_id)

    def _multipart_upload(
        self,
        metadata: dict[str, Any],
        data: bytes,
        mime_type: str,
        file_id: str | None,
    ) -> DriveFile:
        boundary = f"acf-{secrets.token_hex(12)}"
        body = b"".join(
            [
                f"--{boundary}\r\n".encode(),
                b"Content-Type: application/json; charset=UTF-8\r\n\r\n",
                json.dumps(metadata, ensure_ascii=False).encode("utf-8"),
                b"\r\n",
                f"--{boundary}\r\n".encode(),
                f"Content-Type: {mime_type}\r\n\r\n".encode(),
                data,
                b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
        )
        if file_id is None:
            url, method = f"{self.upload_base}/files", "POST"
        else:
            url, method = f"{self.upload_base}/files/{quote(file_id, safe='')}", "PATCH"
        response = self._request(
            method,
            url,
            params={"uploadType": "multipart", "fields": FILE_FIELDS},
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            content=body,
        )
        return _parse_file(self._parse_json(response))

    def _resumable_upload(
        self,
        metadata: dict[str, Any],
        data: bytes,
        mime_type: str,
        file_id: str | None,
    ) -> DriveFile:
        if file_id is None:
            url, method = f"{self.upload_base}/files", "POST"
        else:
            url, method = f"{self.upload_base}/files/{quote(file_id, safe='')}", "PATCH"
        init_response = self._request(
            method,
            url,
            params={"uploadType": "resumable", "fields": FILE_FIELDS},
            headers={
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": mime_type,
                "X-Upload-Content-Length": str(len(data)),
            },
            content=json.dumps(metadata, ensure_ascii=False).encode("utf-8"),
        )
        session_url = init_response.headers.get("Location") or init_response.headers.get("location")
        if not session_url:
            raise DriveError(init_response.status_code, "resumable upload did not return a Location")
        upload_response = self._request(
            "PUT",
            session_url,
            headers={
                "Content-Type": mime_type,
                "Content-Length": str(len(data)),
            },
            content=data,
        )
        return _parse_file(self._parse_json(upload_response))

    # ------------------------------------------------------------------ About / Changes
    def get_about(self) -> StorageQuota:
        response = self._request(
            "GET", f"{self.api_base}/about", params={"fields": "storageQuota"}
        )
        quota = self._parse_json(response).get("storageQuota") or {}
        return StorageQuota(
            limit_bytes=_int_or_none(quota.get("limit")),
            usage_bytes=_int_or_none(quota.get("usage")),
            usage_in_drive_bytes=_int_or_none(quota.get("usageInDrive")),
        )

    def get_start_page_token(self) -> str:
        response = self._request("GET", f"{self.api_base}/changes/startPageToken")
        token = self._parse_json(response).get("startPageToken")
        if not token:
            raise DriveError(response.status_code, "Drive returned no startPageToken")
        return str(token)

    def list_changes(self, page_token: str) -> ChangePage:
        changes: list[DriveChange] = []
        page = page_token
        new_token = page_token
        fields = (
            "nextPageToken,newStartPageToken,"
            "changes(changeType,fileId,removed,"
            "file(id,name,mimeType,size,modifiedTime,parents,trashed))"
        )
        while True:
            response = self._request(
                "GET",
                f"{self.api_base}/changes",
                params={
                    "pageToken": page,
                    "pageSize": 100,
                    "includeRemoved": "true",
                    "spaces": "drive",
                    "fields": fields,
                },
            )
            payload = self._parse_json(response)
            for raw in payload.get("changes") or []:
                raw_file = raw.get("file")
                file_obj = _parse_file(raw_file) if raw_file else None
                changes.append(
                    DriveChange(
                        file_id=str(raw.get("fileId") or (file_obj.id if file_obj else "")),
                        change_type=str(raw.get("changeType") or "file"),
                        removed=bool(raw.get("removed", False)),
                        file=file_obj,
                    )
                )
            if payload.get("newStartPageToken"):
                new_token = str(payload["newStartPageToken"])
                break
            next_page = payload.get("nextPageToken")
            if not next_page:
                break
            page = str(next_page)
        return ChangePage(changes=tuple(changes), new_token=new_token)
