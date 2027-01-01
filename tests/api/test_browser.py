"""Documents sent by a browser and fetched back (ADR 0043). Values here are invented."""

import dataclasses
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import engine.api.service as service
from engine.api.security import MAX_BODY_BYTES
from engine.core.pipeline.files import MAX_SOURCE_BYTES
from tests.api.helpers import AUTH, VALUES, Api, make_api, make_browser_api

MISSING = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def web(tmp_path: Path) -> Iterator[Api]:
    made = make_browser_api(tmp_path / "docs")
    yield made
    made.engine.shutdown()


def export(web: Api, document_id: str, **options: Any) -> dict[str, Any]:
    accepted = web.post("/export", {"document_id": document_id, **options})
    assert accepted.status_code == 202, accepted.text
    return web.wait(accepted.json()["job_id"])


def has_output(web: Api, document_id: str) -> bool:
    response = web.get(f"/documents/{document_id}/file")
    if response.status_code == 200:
        return True
    assert response.json()["error"]["code"] == "output_not_found"
    return False


def test_send_review_export_and_fetch(web: Api) -> None:
    document_id = web.uploaded("Ким, договор.txt")
    document = web.get(f"/documents/{document_id}").json()
    assert (document["name"], document["format"]) == ("Ким, договор.txt", "text")
    assert document["found"]["KZ_IIN"] == 1
    assert not has_output(web, document_id)

    job = export(web, document_id)
    assert (job["status"], job["verified"], job["written"]) == ("succeeded", True, True)
    response = web.get(f"/documents/{document_id}/file")
    assert response.content.decode() == (
        "Клиент: [PERSON_001], ИИН [KZ_IIN_001], тел. [PHONE_NUMBER_001].\n"
        "[ORGANIZATION_001] оплатит. Сервер [IP_ADDRESS_001].\n"
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert web.get(f"/documents/{document_id}/report").json()["verification"]["passed"] is True
    assert list(web.root.iterdir()) == []


def test_the_options_come_with_the_file(web: Api) -> None:
    accepted = web.upload("a.txt", "ИИН 900101300126, IP 10.0.0.5".encode(), entities=["KZ_IIN"])
    web.wait(accepted.json()["job_id"])
    found = web.get(f"/documents/{accepted.json()['document_id']}").json()["found"]
    assert found == {"KZ_IIN": 1}
    unknown = web.upload("a.txt", b"x", entities=["NOPE"])
    assert unknown.json()["error"]["code"] == "unknown_entity_type"


@pytest.mark.parametrize("change", ["decisions", "manual", "export"])
def test_an_output_of_an_earlier_review_is_never_given(web: Api, change: str) -> None:
    document_id = web.uploaded()
    export(web, document_id)
    assert has_output(web, document_id)
    if change == "decisions":
        entity = web.get(f"/documents/{document_id}/entities").json()["entities"][0]
        decision = {"entity_id": entity["id"], "status": "approved"}
        web.post(f"/documents/{document_id}/decisions", {"decisions": [decision]})
    elif change == "manual":
        body = {"value": "оплатит", "entity_type": "OTHER"}
        web.post(f"/documents/{document_id}/manual", body)
    else:  # one that is refused
        assert export(web, document_id, pending="fail")["error"]["code"] == "pending_review"
    assert not has_output(web, document_id)


def test_painting_an_area_drops_the_output(web: Api) -> None:
    import pymupdf

    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "ID 900101300126")
    accepted = web.upload("a.pdf", document.tobytes()).json()
    assert web.wait(accepted["job_id"])["status"] == "succeeded"
    document_id = accepted["document_id"]
    export(web, document_id)
    assert web.get(f"/documents/{document_id}/file").content.startswith(b"%PDF")
    area = {"id": MISSING, "page": 1, "x": 0.1, "y": 0.5, "width": 0.2, "height": 0.1}
    painted = web.post(f"/documents/{document_id}/areas", {"areas": [area]})
    assert painted.status_code == 200, painted.text
    assert not has_output(web, document_id)


def test_nothing_is_given_when_verification_fails(
    web: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id = web.uploaded()
    real = service.export_document

    def failing(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        failed = result.report.verification.model_copy(update={"passed": False})
        report = result.report.model_copy(update={"verification": failed})
        return dataclasses.replace(result, report=report)

    monkeypatch.setattr(service, "export_document", failing)
    job = export(web, document_id)
    assert (job["error"]["code"], job["written"]) == ("verification_failed", False)
    assert not has_output(web, document_id)


def test_a_removed_document_is_gone_with_its_output(web: Api) -> None:
    document_id = web.uploaded()
    export(web, document_id)
    assert web.client.delete(f"/api/v1/documents/{document_id}", headers=AUTH).status_code == 204
    assert web.get(f"/documents/{document_id}/file").json()["error"]["code"] == (
        "document_not_found"
    )


def test_the_sent_bytes_are_not_kept_twice(web: Api) -> None:
    document_id = web.uploaded()
    bad = web.upload("x.bin", b"\x00\x01\x02\xff" * 100).json()
    assert web.wait(bad["job_id"])["error"]["code"] == "unreadable_document"
    states = web.engine._documents.values()
    assert len(states) == 2
    assert all(state.upload is None and state.source is None for state in states)
    assert web.get(f"/documents/{document_id}").json()["status"] == "ready"


def test_an_empty_file_is_no_failure(web: Api) -> None:
    accepted = web.upload("empty.txt", b"").json()
    assert web.wait(accepted["job_id"])["status"] == "succeeded"


# --- what may be sent -------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["../a.txt", "/etc/passwd", "a\\b.txt", "a\nb.txt", "a\x00.txt", "", "я" * 256]
)
def test_a_name_is_a_name_and_no_path(web: Api, name: str) -> None:
    response = web.upload(name, b"x")
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")


@pytest.mark.parametrize("name", ["..", "a:b.txt", "договор №5 (копия).txt", "😀.txt"])
def test_odd_names_are_only_shown(web: Api, name: str) -> None:
    document_id = web.uploaded(name)
    assert web.get(f"/documents/{document_id}").json()["name"] in (name, "")
    assert list(web.root.iterdir()) == []


@pytest.mark.parametrize("header", [None, "", "not json", "%ff%fe", "[]", "%7B%7D"])
def test_a_file_without_a_proper_description_is_refused(web: Api, header: str | None) -> None:
    headers = dict(AUTH) if header is None else {**AUTH, "X-Document": header}
    response = web.client.post("/api/v1/upload", content=b"x", headers=headers)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")


def test_an_error_does_not_repeat_the_name(web: Api) -> None:
    response = web.upload("Иванов/договор.txt", b"x", extra="900101300126")
    assert response.status_code == 422
    assert "Иванов" not in response.text
    assert "900101300126" not in response.text


def test_only_a_file_may_be_large(web: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    text = "слово " * (MAX_BODY_BYTES // 11 + 1000)
    data = text.encode()
    assert len(data) > MAX_BODY_BYTES
    assert web.upload("big.txt", data).status_code == 202
    other = web.client.post("/api/v1/export", content=data, headers=AUTH)
    assert other.status_code == 413

    monkeypatch.setattr("engine.api.security.MAX_SOURCE_BYTES", 1000)
    for content in (b"a" * 1001, iter([b"a" * 600, b"a" * 600])):  # with a length, and without
        refused = web.client.post(
            "/api/v1/upload", content=content, headers={**AUTH, "X-Document": '{"name":"a.txt"}'}
        )
        assert (refused.status_code, refused.json()["error"]["code"]) == (413, "body_too_large")


def test_the_page_knows_the_limit() -> None:
    # A browser reports a refusal in the middle of sending as a lost connection.
    page = Path(__file__).parents[2] / "apps" / "desktop" / "src" / "api" / "browser.ts"
    assert "MAX_FILE_BYTES = 200 * 1024 * 1024;" in page.read_text(encoding="utf-8")
    assert MAX_SOURCE_BYTES == 200 * 1024 * 1024


# --- the two kinds of engine do not mix --------------------------------------------------


def test_a_browser_can_name_no_path(web: Api) -> None:
    secret = web.root / "secret.txt"
    secret.write_text("ИИН 900101300126", encoding="utf-8")
    document_id = web.uploaded()
    output = str(web.root / "out.txt")
    for path, body in (
        ("/analyze", {"path": str(secret)}),
        ("/process", {"path": str(secret), "output_path": output}),
        ("/redact", {"document_id": document_id, "output_path": output}),
    ):
        assert web.post(path, body).status_code in (404, 405), path
    with_path = web.post("/export", {"document_id": document_id, "output_path": output})
    assert with_path.status_code == 422
    assert [p.name for p in web.root.iterdir()] == ["secret.txt"]


def test_the_application_takes_no_sent_files(tmp_path: Path) -> None:
    api = make_api(tmp_path / "docs")
    try:
        assert api.upload("a.txt", b"x").status_code in (404, 405)
        document_id = api.analyzed()
        assert api.post("/export", {"document_id": document_id}).status_code in (404, 405)
        assert api.get(f"/documents/{document_id}/file").status_code == 404
        large = api.upload("a.txt", b"a" * (MAX_BODY_BYTES + 1))
        assert large.status_code == 413
    finally:
        api.engine.shutdown()


def test_a_whole_workflow_logs_no_value_and_no_name(
    web: Api, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    document_id = web.uploaded("Ким_договор.txt")
    export(web, document_id)
    web.get(f"/documents/{document_id}/file")
    web.upload("Ким/договор.txt", b"x")
    for value in (*VALUES, "Ким_договор", "%D0%9A"):
        assert value not in caplog.text


def test_a_mapping_is_saved_with_an_output_in_memory(web: Api) -> None:
    document_id = web.uploaded("Договор.txt")
    job = export(web, document_id, save_mapping=True)
    assert job["mapping_id"] is not None
    (saved,) = web.get("/mappings").json()["mappings"]
    assert (saved["id"], saved["name"]) == (job["mapping_id"], "Договор.txt")
    blackout = web.post(
        "/export", {"document_id": document_id, "mode": "blackout", "save_mapping": True}
    )
    assert blackout.json()["error"]["code"] == "mapping_needs_placeholders"
