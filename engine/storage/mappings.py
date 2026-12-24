"""The encrypted store of reversible mappings.

* **Where.** ``mappings.sqlite3`` in the data folder, 0600 in a private folder. Nothing
  about a mapping is readable without the key: the file name of the document, the
  placeholders and the originals are all sealed (:mod:`engine.storage.sealed`) with the
  key in the operating system's key store (:mod:`engine.storage.keys`). Only an id, the
  dates and the key's id are in the clear.
* **When.** Only when the user asks for it at export. Never written with the output.
* **How long.** Each mapping has an expiry (30 days by default, 1 to 365). Expired
  mappings are deleted whenever the store is opened. SQLite's ``secure_delete`` zeroes
  deleted records in the file.
* **Deleting.** One mapping, or all of them: deleting all also deletes the key, so a copy
  of the file made earlier cannot be opened either.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from engine.core.anonymization.mapping import MappingEntry
from engine.paths import UnsafeFolderError, private_dir
from engine.storage import DEFAULT_DAYS, MAX_DAYS
from engine.storage.keys import KeyStore, KeyStoreUnavailable, default_key_store, load_or_create_key
from engine.storage.sealed import SealedError, key_id, open_sealed, seal

__all__ = [
    "DEFAULT_DAYS",
    "MAX_DAYS",
    "MappingInfo",
    "MappingNotFound",
    "MappingStore",
    "MappingUnreadable",
    "StoreUnavailable",
]

FILE_NAME = "mappings.sqlite3"
_DAY = 86_400
_SCHEMA = 1


class MappingNotFound(LookupError):
    pass


class MappingUnreadable(RuntimeError):
    """Sealed with a key that is gone (deleted from the keychain), or damaged."""


class StoreUnavailable(RuntimeError):
    """No safe key store, or an unsafe data folder: nothing is saved."""


@dataclass(frozen=True, slots=True)
class MappingInfo:
    id: str
    created: int  # Unix time
    expires: int
    readable: bool
    name: str = ""  # the document's file name: may name a person
    placeholders: int = 0

    def __repr__(self) -> str:
        return f"MappingInfo({self.id!r}, readable={self.readable})"


class MappingStore:
    def __init__(
        self,
        directory: Path | None = None,
        keys: KeyStore | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._directory = directory
        self._keys = keys or default_key_store()
        self._clock = clock

    @property
    def key_store(self) -> str:
        return self._keys.name

    # --- public ---------------------------------------------------------------------

    def save(
        self, name: str, entries: Sequence[MappingEntry], days: int = DEFAULT_DAYS
    ) -> MappingInfo:
        if not 1 <= days <= MAX_DAYS:
            raise ValueError(f"days must be 1 to {MAX_DAYS}")
        key = self._key()
        mapping_id = str(uuid4())
        created = int(self._clock())
        expires = created + days * _DAY
        payload = {
            "name": name,
            "entries": [[e.placeholder, e.entity_type, list(e.originals)] for e in entries],
        }
        sealed = seal(
            key,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            _context(mapping_id, created, expires),
        )
        with self._db() as db:
            db.execute(
                "INSERT INTO mappings (id, created, expires, key_id, sealed)"
                " VALUES (?, ?, ?, ?, ?)",
                (mapping_id, created, expires, key_id(key), sealed),
            )
        return MappingInfo(mapping_id, created, expires, True, name, len(entries))

    def list(self) -> list[MappingInfo]:
        """Newest first. A mapping sealed with a lost key is listed as unreadable, so it
        can still be deleted."""
        with self._db() as db:
            rows = db.execute(
                "SELECT id, created, expires, key_id, sealed FROM mappings"
                " ORDER BY created DESC, id"
            ).fetchall()
        key = self._key_if_any()
        infos = []
        for row in rows:
            payload = self._open(key, row)
            if payload is None:
                infos.append(MappingInfo(row[0], row[1], row[2], False))
            else:
                infos.append(
                    MappingInfo(
                        row[0], row[1], row[2], True, payload["name"], len(payload["entries"])
                    )
                )
        return infos

    def entries(self, mapping_id: str) -> tuple[MappingEntry, ...]:
        with self._db() as db:
            row = db.execute(
                "SELECT id, created, expires, key_id, sealed FROM mappings WHERE id = ?",
                (mapping_id,),
            ).fetchone()
        if row is None:
            raise MappingNotFound(mapping_id)
        payload = self._open(self._key_if_any(), row)
        if payload is None:
            raise MappingUnreadable(mapping_id)
        return tuple(
            MappingEntry(placeholder, entity_type, tuple(originals))
            for placeholder, entity_type, originals in payload["entries"]
        )

    def delete(self, mapping_id: str) -> bool:
        with self._db() as db:
            deleted = db.execute("DELETE FROM mappings WHERE id = ?", (mapping_id,)).rowcount
        return deleted > 0

    def delete_all(self) -> int:
        """Every mapping and the key: an earlier copy of the file cannot be opened."""
        with self._db() as db:
            deleted = db.execute("DELETE FROM mappings").rowcount
        with self._db() as db:
            db.execute("VACUUM")
        try:
            self._keys.delete()
        except KeyStoreUnavailable as error:
            raise StoreUnavailable(str(error)) from None
        return deleted

    # --- inside ---------------------------------------------------------------------

    def _key(self) -> bytes:
        try:
            return load_or_create_key(self._keys)
        except KeyStoreUnavailable as error:
            raise StoreUnavailable(str(error)) from None

    def _key_if_any(self) -> bytes | None:
        try:
            return self._keys.load()
        except KeyStoreUnavailable as error:
            raise StoreUnavailable(str(error)) from None

    def _open(self, key: bytes | None, row: tuple[str, int, int, str, bytes]) -> dict | None:  # type: ignore[type-arg]
        mapping_id, created, expires, sealed_with, sealed = row
        if key is None or key_id(key) != sealed_with:
            return None
        try:
            data = open_sealed(key, sealed, _context(mapping_id, created, expires))
        except SealedError:
            return None
        return json.loads(data)  # type: ignore[no-any-return]

    def _path(self) -> Path:
        try:
            directory = private_dir(self._directory)
        except UnsafeFolderError as error:
            raise StoreUnavailable(str(error)) from None
        path = directory / FILE_NAME
        # Created 0600 before SQLite opens it; SQLite gives its journal the same mode.
        try:
            fd = os.open(
                path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
            )
        except FileExistsError:
            if path.is_symlink() or not path.is_file():
                raise StoreUnavailable("the mapping store is not a regular file") from None
            if os.name != "nt" and path.stat().st_mode & 0o077:
                raise StoreUnavailable("the mapping store is readable by others") from None
        else:
            os.close(fd)
        return path

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path(), isolation_level=None)
        try:
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute("PRAGMA journal_mode = DELETE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS mappings ("
                " id TEXT PRIMARY KEY, created INTEGER NOT NULL, expires INTEGER NOT NULL,"
                " key_id TEXT NOT NULL, sealed BLOB NOT NULL)"
            )
            connection.execute(f"PRAGMA user_version = {_SCHEMA}")
            connection.execute("DELETE FROM mappings WHERE expires <= ?", (int(self._clock()),))
            yield connection
        finally:
            connection.close()


def _context(mapping_id: str, created: int, expires: int) -> bytes:
    return f"mapping\n{mapping_id}\n{created}\n{expires}".encode()
