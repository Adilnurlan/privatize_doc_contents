"""The key that seals the engine's private files: mappings and analysis files.

One random 256-bit key per user. It is kept in the operating system's key store, the
macOS Keychain (Windows Credential Locker, the Secret Service on Linux), through
``keyring``. A key store that would keep it in a plain file (``keyrings.alt``), or none at
all, is refused: :class:`KeyStoreUnavailable`, and nothing is saved.

``PRIVACY_ENGINE_KEY_FILE`` names a file to keep the key in instead. It is meant for
tests (the end-to-end tests must not touch the user's Keychain). The file is created
0600 in a private folder, and the health check and ``doctor`` say that this store is in
use.
"""

from __future__ import annotations

import base64
import os
import secrets
import stat
from pathlib import Path
from typing import Protocol

from engine.paths import (
    UnsafeFolderError,
    create_private,
    open_to_others,
    private_dir,
    replace_file,
)

__all__ = [
    "KEY_BYTES",
    "KEY_FILE_ENV",
    "FileKeyStore",
    "KeyStore",
    "KeyStoreUnavailable",
    "KeychainKeyStore",
    "MemoryKeyStore",
    "default_key_store",
    "load_or_create_key",
]

KEY_BYTES = 32
KEY_FILE_ENV = "PRIVACY_ENGINE_KEY_FILE"
SERVICE = "privacy-engine"
ACCOUNT = "storage-key"
# keyring backends that keep secrets in the operating system's own store.
_SECURE_BACKENDS = (
    "keyring.backends.macOS",
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.kwallet",
)


class KeyStoreUnavailable(RuntimeError):
    """No safe place for the key: nothing that needs it is saved."""


class KeyStore(Protocol):
    name: str

    def load(self) -> bytes | None: ...

    def save(self, key: bytes) -> None: ...

    def delete(self) -> None: ...


def load_or_create_key(store: KeyStore) -> bytes:
    key = store.load()
    if key is None:
        key = secrets.token_bytes(KEY_BYTES)
        store.save(key)
        if store.load() != key:  # a store that accepted the key but does not keep it
            raise KeyStoreUnavailable("the key store did not keep the key")
    if len(key) != KEY_BYTES:
        raise KeyStoreUnavailable("the stored key is damaged")
    return key


def _encode(key: bytes) -> str:
    return base64.b64encode(key).decode("ascii")


def _decode(value: str) -> bytes:
    try:
        return base64.b64decode(value.strip(), validate=True)
    except ValueError:
        raise KeyStoreUnavailable("the stored key is damaged") from None


class KeychainKeyStore:
    """The key in the operating system's key store, through ``keyring``."""

    name = "keychain"

    def __init__(self, service: str = SERVICE, account: str = ACCOUNT) -> None:
        self.service, self.account = service, account

    def _backend(self) -> object:
        import keyring

        backend = keyring.get_keyring()
        module = type(backend).__module__
        if not module.startswith(_SECURE_BACKENDS):
            raise KeyStoreUnavailable("no secure key store: the system's keychain is not available")
        return backend

    def load(self) -> bytes | None:
        from keyring.errors import KeyringError

        try:
            value = self._backend().get_password(self.service, self.account)  # type: ignore[attr-defined]
        except KeyringError as error:
            raise KeyStoreUnavailable(
                f"the keychain cannot be read ({type(error).__name__})"
            ) from None
        return None if value is None else _decode(value)

    def save(self, key: bytes) -> None:
        from keyring.errors import KeyringError

        try:
            self._backend().set_password(self.service, self.account, _encode(key))  # type: ignore[attr-defined]
        except KeyringError as error:
            raise KeyStoreUnavailable(
                f"the keychain cannot be written ({type(error).__name__})"
            ) from None

    def delete(self) -> None:
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            self._backend().delete_password(self.service, self.account)  # type: ignore[attr-defined]
        except PasswordDeleteError:
            pass  # there was none
        except KeyringError as error:
            raise KeyStoreUnavailable(
                f"the keychain cannot be changed ({type(error).__name__})"
            ) from None


class FileKeyStore:
    """The key in a file of its own, 0600 in a private folder: for tests."""

    name = "file"

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> bytes | None:
        try:
            fd = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return None
        except OSError as error:
            raise KeyStoreUnavailable(f"the key file cannot be opened: {error.strerror}") from None
        with os.fdopen(fd, encoding="ascii") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or open_to_others(self.path, info):
                raise KeyStoreUnavailable("the key file is not private")
            return _decode(handle.read())

    def save(self, key: bytes) -> None:
        try:
            private_dir(self.path.parent)
        except UnsafeFolderError as error:
            raise KeyStoreUnavailable(str(error)) from None
        temporary = self.path.with_name(f".{self.path.name}.{secrets.token_hex(8)}")
        with os.fdopen(create_private(temporary), "w", encoding="ascii") as handle:
            handle.write(_encode(key) + "\n")
        replace_file(temporary, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


class MemoryKeyStore:
    """For unit tests."""

    name = "memory"

    def __init__(self) -> None:
        self.key: bytes | None = None

    def load(self) -> bytes | None:
        return self.key

    def save(self, key: bytes) -> None:
        self.key = key

    def delete(self) -> None:
        self.key = None


def default_key_store() -> KeyStore:
    configured = os.environ.get(KEY_FILE_ENV)
    if configured:
        return FileKeyStore(Path(configured).expanduser())
    return KeychainKeyStore()
