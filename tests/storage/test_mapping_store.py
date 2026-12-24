"""The encrypted mapping store and the storage key (Phase 5, step 2). Invented values."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

import pytest

from engine.core.anonymization.mapping import MappingEntry
from engine.storage.keys import (
    FileKeyStore,
    KeychainKeyStore,
    KeyStoreUnavailable,
    MemoryKeyStore,
    default_key_store,
    load_or_create_key,
)
from engine.storage.mappings import (
    FILE_NAME,
    MappingNotFound,
    MappingStore,
    MappingUnreadable,
    StoreUnavailable,
)
from engine.storage.sealed import SealedError, open_sealed, seal

NAME = "Договор_Сапаров.docx"
ENTRIES = (
    MappingEntry("[PERSON_001]", "PERSON", ("Сапаров Ержан Болатович",)),
    MappingEntry("[KZ_IIN_001]", "KZ_IIN", ("900101300126",)),
)
DAY = 86_400


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def keys() -> MemoryKeyStore:
    return MemoryKeyStore()


@pytest.fixture
def store(tmp_path: Path, keys: MemoryKeyStore, clock: Clock) -> MappingStore:
    return MappingStore(tmp_path / "data", keys, clock)


def test_a_saved_mapping_comes_back(store: MappingStore) -> None:
    info = store.save(NAME, ENTRIES, days=30)
    assert info.placeholders == 2
    assert store.entries(info.id) == ENTRIES
    [listed] = store.list()
    assert (listed.id, listed.name, listed.readable, listed.placeholders) == (
        info.id,
        NAME,
        True,
        2,
    )
    assert listed.expires - listed.created == 30 * DAY


def test_the_file_holds_no_value_and_no_name(store: MappingStore, tmp_path: Path) -> None:
    store.save(NAME, ENTRIES)
    path = tmp_path / "data" / FILE_NAME
    raw = path.read_bytes()
    for value in ("Сапаров", "900101300126", "[PERSON_001]", "PERSON", "Договор"):
        assert value.encode() not in raw
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_expired_mappings_are_deleted(store: MappingStore, clock: Clock) -> None:
    short = store.save(NAME, ENTRIES, days=1)
    long = store.save(NAME, ENTRIES, days=30)
    clock.now += 2 * DAY
    assert [i.id for i in store.list()] == [long.id]
    with pytest.raises(MappingNotFound):
        store.entries(short.id)


@pytest.mark.parametrize("days", [0, 366, -1])
def test_days_are_one_to_a_year(store: MappingStore, days: int) -> None:
    with pytest.raises(ValueError, match="days"):
        store.save(NAME, ENTRIES, days=days)


def test_changed_dates_do_not_open(store: MappingStore, tmp_path: Path) -> None:
    info = store.save(NAME, ENTRIES, days=1)
    with sqlite3.connect(tmp_path / "data" / FILE_NAME) as db:
        db.execute("UPDATE mappings SET expires = expires + 3650 * 86400 WHERE id = ?", (info.id,))
    with pytest.raises(MappingUnreadable):
        store.entries(info.id)
    assert store.list()[0].readable is False


def test_a_lost_key_leaves_unreadable_mappings_that_can_be_deleted(
    store: MappingStore, keys: MemoryKeyStore
) -> None:
    info = store.save(NAME, ENTRIES)
    keys.delete()
    [listed] = store.list()
    assert listed.readable is False
    assert listed.name == ""
    with pytest.raises(MappingUnreadable):
        store.entries(info.id)
    # A new key is made for the next mapping; the old one stays unreadable.
    store.save(NAME, ENTRIES)
    assert sorted(i.readable for i in store.list()) == [False, True]
    assert store.delete(info.id) is True
    assert store.delete(info.id) is False


def test_deleting_all_deletes_the_key_too(
    store: MappingStore, keys: MemoryKeyStore, tmp_path: Path
) -> None:
    store.save(NAME, ENTRIES)
    store.save(NAME, ENTRIES)
    copy = (tmp_path / "data" / FILE_NAME).read_bytes()
    old_key = keys.key
    assert store.delete_all() == 2
    assert keys.key is None
    assert store.list() == []
    # An earlier copy of the file is no use without the old key.
    (tmp_path / "data" / FILE_NAME).write_bytes(copy)
    store.save(NAME, ENTRIES)
    assert keys.key != old_key
    assert sum(i.readable for i in store.list()) == 1


def test_an_unknown_mapping(store: MappingStore) -> None:
    with pytest.raises(MappingNotFound):
        store.entries("00000000-0000-0000-0000-000000000000")


def test_an_unsafe_folder_or_file_is_refused(tmp_path: Path, keys: MemoryKeyStore) -> None:
    folder = tmp_path / "open"
    folder.mkdir()
    os.chmod(folder, 0o777)  # noqa: S103 - the unsafe folder under test
    with pytest.raises(StoreUnavailable, match="writable by others"):
        MappingStore(folder, keys).save(NAME, ENTRIES)
    private = tmp_path / "private"
    store = MappingStore(private, keys)
    store.save(NAME, ENTRIES)
    os.chmod(private / FILE_NAME, 0o644)
    with pytest.raises(StoreUnavailable, match="readable by others"):
        store.list()


# --- sealing ----------------------------------------------------------------------------


def test_sealed_data_opens_only_with_its_key_and_context() -> None:
    key, other = b"k" * 32, b"o" * 32
    blob = seal(key, b"secret", b"ctx")
    assert b"secret" not in blob
    assert open_sealed(key, blob, b"ctx") == b"secret"
    assert seal(key, b"secret", b"ctx") != blob  # a fresh nonce each time
    for wrong_key, context in ((other, b"ctx"), (key, b"other")):
        with pytest.raises(SealedError):
            open_sealed(wrong_key, blob, context)
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(SealedError):
        open_sealed(key, tampered, b"ctx")
    with pytest.raises(SealedError):
        open_sealed(key, b"{}", b"ctx")


# --- key stores -------------------------------------------------------------------------


def test_a_key_is_made_once() -> None:
    keys = MemoryKeyStore()
    key = load_or_create_key(keys)
    assert len(key) == 32
    assert load_or_create_key(keys) == key


def test_the_key_file_is_private(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "storage-key"
    keys = FileKeyStore(path)
    key = load_or_create_key(keys)
    assert FileKeyStore(path).load() == key
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    os.chmod(path, 0o644)
    with pytest.raises(KeyStoreUnavailable, match="not private"):
        keys.load()
    keys.delete()
    assert keys.load() is None


def test_tests_use_a_key_file_and_never_the_keychain() -> None:
    assert isinstance(default_key_store(), FileKeyStore)
    with pytest.raises(AssertionError, match="system keychain"):
        KeychainKeyStore().load()


class _Backend:
    def __init__(self) -> None:
        self.saved: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.saved.get((service, account))

    def set_password(self, service: str, account: str, value: str) -> None:
        self.saved[(service, account)] = value

    def delete_password(self, service: str, account: str) -> None:
        self.saved.pop((service, account), None)


def _backend_in(module: str) -> _Backend:
    backend_type = type("Keyring", (_Backend,), {"__module__": module})
    return backend_type()  # type: ignore[no-any-return]


def test_the_keychain_store_uses_the_systems_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring

    backend = _backend_in("keyring.backends.macOS")
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    keys = KeychainKeyStore()
    key = load_or_create_key(keys)
    assert keys.load() == key
    assert list(backend.saved) == [("privacy-engine", "storage-key")]
    keys.delete()
    assert backend.saved == {}


@pytest.mark.parametrize(
    "module", ["keyrings.alt.file", "keyring.backends.fail", "keyring.backends.null", "evil"]
)
def test_a_key_store_that_is_not_the_systems_is_refused(
    monkeypatch: pytest.MonkeyPatch, module: str
) -> None:
    import keyring

    monkeypatch.setattr(keyring, "get_keyring", lambda: _backend_in(module))
    with pytest.raises(KeyStoreUnavailable, match="no secure key store"):
        load_or_create_key(KeychainKeyStore())
