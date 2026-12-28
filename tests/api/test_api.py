"""The local API's workflow: analyze, review, export, report. Values here are invented."""

import json

from tests.api.helpers import AUTH, VALUES, Api


def test_health(api: Api) -> None:
    health = api.get("/health").json()
    assert health["status"] == "ok"
    assert "pdf" in health["formats"]
    assert "BIC" in health["entity_types"]
    assert "BIC" not in health["default_entity_types"]
    assert isinstance(health["offline"], bool)
    # Counted by kind only; whether tests before this one were refused does not matter.
    assert set(health["network_attempts"]) <= {"connect", "datagram", "lookup"}
    assert isinstance(health["sandboxed"], bool)
    assert health["models"]["ner"] in ("verified", "missing", "damaged")
    assert health["models"]["ocr"] in ("verified", "missing", "damaged")
    assert isinstance(health["models"]["tesseract"], bool)


def test_analyze_review_and_export(api: Api) -> None:
    document_id = api.analyzed()
    document = api.get(f"/documents/{document_id}").json()
    assert document["status"] == "ready"
    assert document["name"] == "a.txt"
    assert document["format"] == "text"
    assert document["found"] == {
        "IP_ADDRESS": 1,
        "KZ_IIN": 1,
        "ORGANIZATION": 1,
        "PERSON": 1,
        "PHONE_NUMBER": 1,
    }
    assert document["pending"] == 5

    response = api.get(f"/documents/{document_id}/entities")
    assert response.headers["cache-control"] == "no-store"
    entities = {e["entity_type"]: e for e in response.json()["entities"]}
    assert entities["KZ_IIN"]["original_text"] == "900101300126"
    blocks = api.get(f"/documents/{document_id}/blocks").json()["blocks"]
    assert "".join(b["text"] for b in blocks).startswith("Клиент: Ким А.В.")

    decided = api.post(
        f"/documents/{document_id}/decisions",
        {
            "decisions": [
                {"entity_id": entities["IP_ADDRESS"]["id"], "status": "rejected"},
                {
                    "entity_id": entities["PERSON"]["id"],
                    "status": "approved",
                    "replacement": "[ЗАКАЗЧИК]",
                    "scope": "one",
                },
            ]
        },
    )
    assert decided.json() == {"changed": 2}
    added = api.post(f"/documents/{document_id}/manual", {"value": "Клиент", "entity_type": "ROLE"})
    assert added.json() == {"added": 1}

    output = api.root / "a.anonymized.txt"
    accepted = api.post("/redact", {"document_id": document_id, "output_path": str(output)})
    assert accepted.status_code == 202
    job = api.wait(accepted.json()["job_id"])
    assert (job["status"], job["verified"], job["written"]) == ("succeeded", True, True)
    assert output.read_text(encoding="utf-8") == (
        "[ROLE_001]: [ЗАКАЗЧИК], ИИН [KZ_IIN_001], тел. [PHONE_NUMBER_001].\n"
        "[ORGANIZATION_001] оплатит. Сервер 10.0.0.5.\n"
    )

    report = api.get(f"/documents/{document_id}/report").json()
    assert report["verification"]["passed"] is True
    assert report["found"]["by_type"]["KZ_IIN"] == 1
    for value in VALUES[:4]:
        assert value not in json.dumps(report, ensure_ascii=False)


def test_pending_fail_policy_refuses(api: Api) -> None:
    document_id = api.analyzed()
    output = api.root / "out.txt"
    accepted = api.post(
        "/redact", {"document_id": document_id, "output_path": str(output), "pending": "fail"}
    ).json()
    job = api.wait(accepted["job_id"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "pending_review"
    assert not output.exists()
    # The document is open for review again.
    assert api.get(f"/documents/{document_id}").json()["status"] == "ready"


def test_process_without_review(api: Api) -> None:
    source = api.root / "b.txt"
    source.write_text("ИИН 900101300126.\n", encoding="utf-8")
    output = api.root / "b.out.txt"
    accepted = api.post(
        "/process", {"path": str(source), "output_path": str(output), "mode": "blackout"}
    ).json()
    job = api.wait(accepted["job_id"])
    assert job["kind"] == "process"
    assert job["status"] == "succeeded"
    assert "900101300126" not in output.read_text(encoding="utf-8")
    assert api.get(f"/documents/{accepted['document_id']}/report").status_code == 200


def test_chosen_entity_types(api: Api) -> None:
    (api.root / "c.txt").write_text("ИИН 900101300126, IP 10.0.0.5", encoding="utf-8")
    accepted = api.post(
        "/analyze", {"path": str(api.root / "c.txt"), "entities": ["IP_ADDRESS"]}
    ).json()
    api.wait(accepted["job_id"])
    assert api.get(f"/documents/{accepted['document_id']}").json()["found"] == {"IP_ADDRESS": 1}
    unknown = api.post("/analyze", {"path": str(api.root / "c.txt"), "entities": ["NOPE"]})
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "unknown_entity_type"


def test_unreadable_document_fails_the_job(api: Api) -> None:
    (api.root / "x.bin").write_bytes(b"\x00\x01\x02\xff" * 100)
    accepted = api.post("/analyze", {"path": str(api.root / "x.bin")}).json()
    job = api.wait(accepted["job_id"])
    assert (job["status"], job["error"]["code"]) == ("failed", "unreadable_document")
    assert api.get(f"/documents/{accepted['document_id']}").json()["status"] == "failed"
    redact = api.post(
        "/redact",
        {"document_id": accepted["document_id"], "output_path": str(api.root / "x.out")},
    )
    assert redact.json()["error"]["code"] == "document_not_ready"


def test_a_password_is_named_as_the_reason(api: Api) -> None:
    import pymupdf

    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "tel. +7 701 123 45 67")
    locked = document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="1")
    office = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(600)
    office += "EncryptedPackage".encode("utf-16-le") + bytes(600)
    for name, data in (("locked.pdf", locked), ("locked.docx", office)):
        (api.root / name).write_bytes(data)
        job = api.wait(api.post("/analyze", {"path": str(api.root / name)}).json()["job_id"])
        assert (job["status"], job["error"]["code"]) == ("failed", "password_protected"), name


def test_existing_output_needs_overwrite(api: Api) -> None:
    document_id = api.analyzed()
    output = api.root / "exists.txt"
    output.write_text("keep", encoding="utf-8")
    refused = api.post("/redact", {"document_id": document_id, "output_path": str(output)})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "output_exists")
    accepted = api.post(
        "/redact", {"document_id": document_id, "output_path": str(output), "overwrite": True}
    ).json()
    assert api.wait(accepted["job_id"])["written"] is True
    assert "900101300126" not in output.read_text(encoding="utf-8")


def test_unknown_ids_and_removal(api: Api) -> None:
    document_id = api.analyzed()
    missing = "00000000-0000-0000-0000-000000000000"
    assert api.get(f"/documents/{missing}").status_code == 404
    assert api.get(f"/jobs/{missing}").status_code == 404
    assert api.get(f"/documents/{document_id}/report").json()["error"]["code"] == (
        "report_not_found"
    )
    wrong = api.post(
        f"/documents/{document_id}/decisions",
        {"decisions": [{"entity_id": missing, "status": "approved"}]},
    )
    assert wrong.json()["error"]["code"] == "entity_not_found"
    deleted = api.client.delete(f"/api/v1/documents/{document_id}", headers=AUTH)
    assert deleted.status_code == 204
    assert api.get(f"/documents/{document_id}").status_code == 404


def test_invalid_requests_do_not_echo_their_input(api: Api) -> None:
    secret = str(api.root / "Иванов_договор.txt")
    response = api.post("/analyze", {"path": secret, "threshold": 7, "extra": "900101300126"})
    assert response.status_code == 422
    body = response.text
    assert response.json()["error"]["code"] == "invalid_request"
    assert "Иванов" not in body
    assert "900101300126" not in body


def test_oldest_idle_document_makes_room(api: Api) -> None:
    api.engine._max_documents = 2
    first = api.analyzed("1.txt")
    api.analyzed("2.txt")
    api.analyzed("3.txt")
    assert api.get(f"/documents/{first}").status_code == 404
