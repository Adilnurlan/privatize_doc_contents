"""Mappings through the local API (Phase 5, step 2). Invented values."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from engine.storage.keys import KeyStoreUnavailable, MemoryKeyStore
from engine.storage.mappings import FILE_NAME, MappingStore
from tests.api.helpers import Api, make_api

IIN = "900101300126"
PHONE = "8 701 123 45 67"


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Api]:
    made = make_api(tmp_path / "docs")
    yield made
    made.engine.shutdown()


def _export(api: Api, document_id: str, name: str = "out.txt", **extra: object) -> dict:  # type: ignore[type-arg]
    accepted = api.post(
        "/redact",
        {"document_id": document_id, "output_path": str(api.root / name), **extra},
    )
    assert accepted.status_code == 202, accepted.json()
    return api.wait(accepted.json()["job_id"])


def test_an_export_saves_its_mapping_when_asked(api: Api) -> None:
    document_id = api.analyzed("Договор Ким.txt")
    job = _export(api, document_id, save_mapping=True, mapping_days=7)
    assert job["status"] == "succeeded"
    assert job["written"] is True
    mapping_id = job["mapping_id"]
    output = (api.root / "out.txt").read_text(encoding="utf-8")
    assert IIN not in output
    assert PHONE not in output

    listed = api.get("/mappings")
    assert listed.headers["cache-control"] == "no-store"
    [mapping] = listed.json()["mappings"]
    assert mapping["id"] == mapping_id
    assert mapping["name"] == "Договор Ким.txt"
    assert mapping["readable"] is True
    assert mapping["placeholders"] >= 2

    # The answer of an AI service, written with the output's placeholders.
    placeholders = [w.strip(".,") for w in output.split() if w.startswith("[")]
    answer = f"Проверьте {placeholders[0]} и {placeholders[1]}; [PERSON_999] не найден."
    restored = api.post(f"/mappings/{mapping_id}/restore", {"text": answer})
    assert restored.headers["cache-control"] == "no-store"
    body = restored.json()
    assert body["restored"] == 2
    assert body["unknown"] == ["[PERSON_999]"]
    assert "[" not in body["text"].split(";")[0]


def test_no_mapping_is_saved_unless_asked(api: Api) -> None:
    job = _export(api, api.analyzed())
    assert job["mapping_id"] is None
    assert api.get("/mappings").json() == {"mappings": []}


def test_a_blackout_cannot_be_reversed(api: Api) -> None:
    response = api.post(
        "/redact",
        {
            "document_id": api.analyzed(),
            "output_path": str(api.root / "out.txt"),
            "mode": "blackout",
            "save_mapping": True,
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "mapping_needs_placeholders"
    assert not (api.root / "out.txt").exists()


@pytest.mark.parametrize("days", [0, 366])
def test_days_are_checked(api: Api, days: int) -> None:
    response = api.post(
        "/redact",
        {
            "document_id": api.analyzed(),
            "output_path": str(api.root / "out.txt"),
            "save_mapping": True,
            "mapping_days": days,
        },
    )
    assert response.status_code == 422


def test_process_saves_a_mapping_too(api: Api) -> None:
    (api.root / "a.txt").write_text(f"ИИН {IIN}\n", encoding="utf-8")
    accepted = api.post(
        "/process",
        {
            "path": str(api.root / "a.txt"),
            "output_path": str(api.root / "out.txt"),
            "save_mapping": True,
        },
    ).json()
    job = api.wait(accepted["job_id"])
    assert job["status"] == "succeeded"
    assert job["mapping_id"] is not None


class _Unavailable(MemoryKeyStore):
    def load(self) -> bytes | None:
        raise KeyStoreUnavailable("no keychain here")


def test_without_a_keychain_nothing_is_written(api: Api, tmp_path: Path) -> None:
    api.engine.mappings = MappingStore(tmp_path / "store", _Unavailable())
    job = _export(api, api.analyzed(), save_mapping=True)
    assert job["status"] == "failed"
    assert job["error"]["code"] == "mapping_store_unavailable"
    assert job["written"] is False
    assert not (api.root / "out.txt").exists()
    assert api.get("/mappings").status_code == 503


def test_a_failed_write_takes_its_mapping_away(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    import engine.api.service as service

    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(service, "write_output", fail)
    job = _export(api, api.analyzed(), save_mapping=True)
    assert job["error"]["code"] == "write_failed"
    assert job["mapping_id"] is None
    assert api.get("/mappings").json() == {"mappings": []}


def test_mappings_are_deleted_one_or_all(api: Api) -> None:
    first = _export(api, api.analyzed("a.txt"), "a-out.txt", save_mapping=True)["mapping_id"]
    second = _export(api, api.analyzed("b.txt"), "b-out.txt", save_mapping=True)["mapping_id"]
    assert api.client.delete(f"/api/v1/mappings/{first}", headers=_auth()).status_code == 204
    assert api.client.delete(f"/api/v1/mappings/{first}", headers=_auth()).status_code == 404
    assert [m["id"] for m in api.get("/mappings").json()["mappings"]] == [second]
    assert api.client.delete("/api/v1/mappings", headers=_auth()).json() == {"deleted": 1}
    restored = api.post(f"/mappings/{second}/restore", {"text": "[KZ_IIN_001]"})
    assert restored.status_code == 404


def test_the_store_holds_no_value_and_restoring_logs_none(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    job = _export(api, api.analyzed("Ким.txt"), save_mapping=True)
    api.post(f"/mappings/{job['mapping_id']}/restore", {"text": "[KZ_IIN_001] [PHONE_NUMBER_001]"})
    store_file = next(Path(p) for p in _data_files(api) if p.name == FILE_NAME)
    raw = store_file.read_bytes()
    for value in (IIN, PHONE, "Ким"):
        assert value.encode() not in raw
        assert value not in caplog.text


def test_health_names_the_key_store(api: Api) -> None:
    assert api.get("/health").json()["key_store"] == "file"  # the tests' own


def _auth() -> dict[str, str]:
    from tests.api.helpers import AUTH

    return AUTH


def _data_files(api: Api) -> list[Path]:
    from engine.paths import app_data_dir

    return list(app_data_dir().iterdir())
