"""The Python SDK against a real engine (``tests/sdk/conftest.py``). Values are invented."""

from __future__ import annotations

import io
import os
from pathlib import Path

import docx
import pymupdf
import pytest
from privacy_engine_sdk import (
    BadRequest,
    Client,
    Conflict,
    Decision,
    EngineUnavailable,
    HandshakeFailed,
    JobFailed,
    Mode,
    NotFound,
    PageArea,
    PathNotAllowed,
    Pending,
    PendingReview,
    Review,
    Scope,
    TokenError,
    Unauthorized,
)

from tests.sdk.conftest import Server, free_port, start_engine, stop_engine

pytestmark = [pytest.mark.enable_socket, pytest.mark.models]

IIN = "900101300123"
EMAIL = "aigerim.testova@example.kz"
TEXT = (
    f"Клиент: Айгерим Тестова, ИИН {IIN}, почта {EMAIL}.\n"
    f"Повторно: ИИН {IIN}. Сервер 10.20.30.40, сотрудник Иван Тестов.\n"
)
DETERMINISTIC = ["KZ_IIN", "EMAIL_ADDRESS", "IP_ADDRESS"]


def _document(server: Server, name: str, text: str = TEXT) -> Path:
    path = server.documents / name
    path.write_text(text, encoding="utf-8")
    return path


def _client(server: Server) -> Client:
    return Client(server.port, home=server.home)


def test_health_and_the_engine_proves_itself(server: Server) -> None:
    client = _client(server)
    client.connect()
    health = client.health()
    assert health.status == "ok"
    assert health.offline is True
    assert health.network_attempts == {}
    assert "pdf" in health.formats
    assert "KZ_IIN" in health.entity_types
    if os.uname().sysname == "Darwin":
        assert health.sandboxed is True
    assert "token" not in repr(client).lower()


@pytest.mark.usefixtures("names_model")
def test_analyze_review_and_redact_with_a_mapping(server: Server) -> None:
    client = _client(server)
    source = _document(server, "review.txt")
    document = client.analyze(source)
    info = document.info()
    assert info.status == "ready"
    assert info.format == "text"
    assert info.found["KZ_IIN"] == 2
    assert info.name not in repr(info)

    entities = document.entities()
    by_value = {e.original_text: e for e in entities}
    assert {IIN, EMAIL, "10.20.30.40"} <= set(by_value)
    # Values stay out of repr: printing a detection does not print the value.
    assert IIN not in repr(by_value[IIN])
    assert any(b.text.startswith("Клиент") for b in document.blocks())

    # One decision for every occurrence; a false positive kept; a missed value added.
    assert document.approve(by_value[IIN], replacement="[ИИН]") == 2
    assert document.reject(by_value["10.20.30.40"]) == 1
    assert document.add("Тестов", "PERSON") >= 1

    output = server.documents / "review.out.txt"
    result = document.redact(output, save_mapping=True)
    assert result.written
    assert result.verified
    assert result.report.verified
    assert result.report.human_review in ("partial", "complete")
    written = output.read_text(encoding="utf-8")
    assert IIN not in written
    assert EMAIL not in written
    assert "[ИИН]" in written
    assert "10.20.30.40" in written  # rejected: kept on purpose

    assert result.mapping_id is not None
    assert result.mapping_id in {m.id for m in client.mappings()}
    placeholder = next(e.replacement for e in document.entities() if e.original_text == EMAIL)
    restored = client.restore(result.mapping_id, f"Ответ ИИ: напишите на {placeholder}.")
    assert restored.restored == 1
    assert EMAIL in restored.text
    assert EMAIL not in repr(restored)

    client.delete_mapping(result.mapping_id)
    assert result.mapping_id not in {m.id for m in client.mappings()}
    document.remove()
    with pytest.raises(NotFound) as error:
        document.info()
    assert error.value.code == "document_not_found"


@pytest.mark.usefixtures("names_model")
def test_process_in_one_step_in_both_modes(server: Server) -> None:
    client = _client(server)
    source = _document(server, "process.txt")
    placeholders = client.process(
        source, server.documents / "process.placeholder.txt", entities=DETERMINISTIC
    )
    assert placeholders.verified
    assert placeholders.written
    assert placeholders.report.replaced_by_type["KZ_IIN"] == 2
    assert placeholders.report.human_review == "none"
    blackout = client.process(
        source,
        server.documents / "process.blackout.txt",
        mode=Mode.BLACKOUT,
        entities=DETERMINISTIC,
    )
    text = (server.documents / "process.blackout.txt").read_text(encoding="utf-8")
    assert blackout.verified
    assert IIN not in text
    assert "[KZ_IIN" not in text


@pytest.mark.usefixtures("names_model")
def test_painting_over_an_area_of_a_page(server: Server) -> None:
    path = server.documents / "signed.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 100), f"IIN {IIN}")
        page.insert_text((72, 700), "Signature")
        path.write_bytes(pdf.tobytes())
    document = _client(server).analyze(path, entities=DETERMINISTIC)
    assert [round(p.width) for p in document.pages()] == [595]
    [places] = document.places().values()
    assert places[0].page == 1
    [detected] = document.entities()
    span = (detected.block_id, detected.start, detected.end)
    assert document.places_of([span, (detected.block_id, 9000, 9001)]) == [places, []]
    assert document.page_picture(1, width=200).startswith(b"\xff\xd8\xff")
    area = PageArea(page=1, x=0.1, y=0.8, width=0.3, height=0.05)
    assert document.set_areas([area]) == [area] == document.areas()
    before = document.page_picture(1, width=200)
    after = document.page_picture(1, width=200, after=Mode.BLACKOUT)
    assert after.startswith(b"\xff\xd8\xff")
    assert after != before
    result = document.redact(server.documents / "signed.out.pdf")
    assert result.verified
    assert result.report.areas == 1
    with pymupdf.open(server.documents / "signed.out.pdf") as pdf:
        assert "Signature" not in pdf[0].get_text()
    document.remove()


@pytest.mark.usefixtures("names_model")
def test_how_a_word_file_looks(server: Server) -> None:
    word = docx.Document()
    word.add_heading("Contract", 1)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 40), 0)
    pixmap.clear_with(255)
    word.add_picture(io.BytesIO(pixmap.tobytes("png")))
    word.save(str(server.documents / "look.docx"))
    document = _client(server).analyze(server.documents / "look.docx", entities=DETERMINISTIC)
    look = document.formatting()
    [heading] = [f for f in look.blocks.values() if f.heading == 1]
    assert heading.spans[0].bold
    assert [p.ratio for p in look.pictures] == [0.5]
    for after in (None, Mode.BLACKOUT):
        assert document.picture(1, width=100, after=after).startswith(b"\xff\xd8\xff")
    document.remove()


@pytest.mark.usefixtures("names_model")
def test_errors_carry_the_engines_codes(server: Server) -> None:
    client = _client(server)
    with pytest.raises(NotFound) as missing:
        client.analyze(server.documents / "no-such-file.txt")
    assert missing.value.code == "file_not_found"
    with pytest.raises(PathNotAllowed):
        client.analyze(server.home / "api-token")  # the data folder is never served
    source = _document(server, "errors.txt")
    with pytest.raises(BadRequest):
        client.analyze(source, entities=["not a type"])
    with pytest.raises(TypeError):
        client.analyze(source, entities="KZ_IIN")  # type: ignore[arg-type]

    out = server.documents / "errors.out.txt"
    client.process(source, out, entities=DETERMINISTIC)
    with pytest.raises(Conflict) as exists:
        client.process(source, out, entities=DETERMINISTIC)
    assert exists.value.code == "output_exists"
    client.process(source, out, entities=DETERMINISTIC, overwrite=True)

    with pytest.raises(BadRequest) as blackout:
        client.process(
            source,
            server.documents / "errors.blackout.txt",
            mode=Mode.BLACKOUT,
            save_mapping=True,
            entities=DETERMINISTIC,
        )
    assert blackout.value.code == "mapping_needs_placeholders"

    document = client.analyze(source, entities=DETERMINISTIC)
    with pytest.raises(PendingReview) as refused:
        document.redact(server.documents / "errors.fail.txt", pending=Pending.FAIL)
    assert isinstance(refused.value, JobFailed)
    assert refused.value.job.status == "failed"
    assert refused.value.code == "pending_review"
    assert IIN not in str(refused.value)
    with pytest.raises(NotFound):
        document.decide([Decision("00000000-0000-0000-0000-000000000000", Review.APPROVED)])
    document.decide([Decision(e.id, Review.APPROVED, scope=Scope.ONE) for e in document.entities()])
    assert document.redact(server.documents / "errors.fail.txt", pending=Pending.FAIL).written


def test_a_wrong_token_is_refused_and_never_retried(server: Server) -> None:
    # The engine cannot prove a token it does not hold: nothing is sent with it.
    with pytest.raises(HandshakeFailed):
        Client(server.port, token="x" * 43).health()
    client = _client(server)
    client.connect()
    client._token = "y" * 43  # as if the engine had restarted with a new token
    assert client.health().status == "ok"  # read again, proved again
    given = Client(server.port, token=(server.home / "api-token").read_text().strip())
    given._token = "z" * 43
    with pytest.raises(Unauthorized):
        given.health()


def test_wait_ready_waits_for_an_engine_that_is_starting(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    documents = tmp_path / "documents"
    documents.mkdir()
    port = free_port()
    client = Client(port, home=home)
    with pytest.raises(TokenError):
        client.connect()  # not started yet: no token file
    process = start_engine(home, documents, port)
    try:
        health = client.wait_ready(timeout=60)
        assert health.status == "ok"
    finally:
        stop_engine(process)
    with pytest.raises(EngineUnavailable):
        client.health()
