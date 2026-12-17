from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings


class TokenCipherError(RuntimeError):
    """Raised when a stored token cannot be decrypted."""


class TokenCipher:
    """Symmetric encryption for OAuth tokens at rest (Fernet: AES-128-CBC + HMAC)."""

    def __init__(self, key: bytes | str) -> None:
        key_bytes = key.encode("ascii") if isinstance(key, str) else key
        try:
            self._fernet = Fernet(key_bytes)
        except (ValueError, TypeError) as exc:
            raise ValueError("TOKEN_ENCRYPTION_KEY must be a valid Fernet key") from exc

    def encrypt_str(self, value: str) -> bytes:
        return self._fernet.encrypt(value.encode("utf-8"))

    def decrypt_str(self, token: bytes) -> str:
        try:
            return self._fernet.decrypt(token).decode("utf-8")
        except InvalidToken as exc:
            raise TokenCipherError("stored token cannot be decrypted with the current key") from exc


def _write_private_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    mode = 0o600
    fd = os.open(path, flags, mode)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    if os.name != "nt":
        os.chmod(path, mode)


def load_or_create_key(settings: Settings) -> bytes:
    """Return the Fernet key from settings or from a local private key file.

    The key file lives inside the workspace (never committed) and is created with
    owner-only permissions on POSIX; on Windows it relies on the user profile ACL.
    """
    if settings.token_encryption_key:
        key = settings.token_encryption_key.strip().encode("ascii")
        TokenCipher(key)  # validate early
        return key

    key_path = settings.token_key_path
    if key_path.is_file():
        key = key_path.read_bytes().strip()
        TokenCipher(key)  # fail fast on a corrupted key file
        return key

    key = Fernet.generate_key()
    _write_private_file(key_path, key)
    return key
