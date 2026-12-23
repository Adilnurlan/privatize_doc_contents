import pymupdf
import pytest

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import AnalysisResult, ReviewStatus
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline.documents import (
    ExportOutcome,
    LoadedDocument,
    UnsupportedContentError,
    export_document,
    load_document,
)
from engine.core.pipeline.review import add_manual_entity
from engine.parsers.base import DocumentError, SourceFile
from tests.documents.docx_builder import AUTHOR, EMAIL, HIDDEN_IIN, IIN, LINK_EMAIL
from tests.documents.pdf_builder import FIELD_PHONE, PHONE, SECRETS, build_pdf, everything


@pytest.fixture(scope="module")
def source() -> SourceFile:
    return SourceFile("contract.pdf", build_pdf())


@pytest.fixture(scope="module")
def loaded(source: SourceFile) -> LoadedDocument:
    return load_document(source)


def texts(loaded: LoadedDocument, kind: BlockKind) -> dict[str, str]:
    return {b.id: b.text for b in loaded.document.blocks if b.kind is kind}


def manual(loaded: LoadedDocument, *values: tuple[str, str]) -> AnalysisResult:
    document = loaded.document
    analysis = AnalysisResult(
        document_id=document.id,
        format=document.format,
        source_sha256=document.source_sha256,
        engine_version="test",
        entity_types=["PERSON", "KZ_IIN", "EMAIL_ADDRESS", "PHONE_NUMBER"],
    )
    for value, entity_type in values:
        assert add_manual_entity(document, analysis, value, entity_type), value
    return analysis


def one_page(text: str, **insert: object) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 100), text, fontname="helv", fontsize=11, **insert)  # type: ignore[arg-type]
    return document.tobytes()


def page_text(data: bytes, number: int = 0) -> str:
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        return str(document[number].get_text())
    finally:
        document.close()


# --- parsing -------------------------------------------------------------------------


def test_every_hiding_place_becomes_a_block(loaded: LoadedDocument) -> None:
    assert loaded.document.format is DocumentFormat.PDF
    assert loaded.document.text is None
    body = texts(loaded, BlockKind.PARAGRAPH)
    assert body["p1#b1"].startswith(f"Договор с Иванов Иван Иванович, ИИН {IIN}.\nПочта {EMAIL}")
    assert f"IIN {HIDDEN_IIN}" in body.values()  # invisible text
    assert "Исполнитель: Омаров Тимур" in body.values()  # rotated page
    assert FIELD_PHONE not in "".join(body.values())  # a form field is not page text
    assert texts(loaded, BlockKind.COMMENT) == {"p1#annot1.content": "Позвонить Петрову П.П."}
    assert set(texts(loaded, BlockKind.AUTHOR).values()) == {AUTHOR}
    assert texts(loaded, BlockKind.HYPERLINK) == {"p1#link1": f"mailto:{LINK_EMAIL}"}
    assert FIELD_PHONE in texts(loaded, BlockKind.OTHER_TEXT).values()
    assert "Фото: Петров" in texts(loaded, BlockKind.ALT_TEXT).values()
    other = texts(loaded, BlockKind.OTHER_TEXT).values()
    assert {"Договор с Ивановым", "Приложение для Омарова"} <= set(other)  # bookmarks
    metadata = texts(loaded, BlockKind.METADATA)
    assert metadata["info#title"] == "Договор с Ивановым И.И."
    assert metadata["info#creator"] == "Microsoft Word - Иванов_договор.docx"


def test_blocks_have_pages(loaded: LoadedDocument) -> None:
    assert loaded.document.block("p2#b1").origin.page == 2
    location = loaded.document.location("p1#b1", loaded.document.block("p1#b1").text.find("Почта"))
    assert (location.page, location.line) == (1, 2)


def test_warnings_describe_what_was_found(loaded: LoadedDocument) -> None:
    codes = {w.code for w in loaded.warnings}
    assert {"pdf_invisible_text", "pdf_annotations", "pdf_identity_removed"} <= codes
    assert not any(w.blocking for w in loaded.warnings)


def test_parsing_is_deterministic(source: SourceFile) -> None:
    first, second = load_document(source), load_document(source)
    assert [(b.id, b.text) for b in first.document.blocks] == [
        (b.id, b.text) for b in second.document.blocks
    ]


@pytest.mark.parametrize(
    ("option", "code"),
    [
        ("scanned_page", "pdf_scanned_pages"),
        ("garbled", "pdf_unreadable_text"),
        ("embedded_file", "embedded_content"),
        ("javascript", "pdf_javascript"),
    ],
)
def test_content_that_cannot_be_inspected_blocks_export(option: str, code: str) -> None:
    loaded = load_document(SourceFile("a.pdf", build_pdf(**{option: True})))
    assert any(w.code == code and w.blocking for w in loaded.warnings)
    (warning,) = [w for w in loaded.warnings if w.code == code]
    # A client words the warning itself from the code and these (the message is English).
    if code in ("pdf_scanned_pages", "pdf_unreadable_text"):
        assert warning.pages is not None
        assert all(page >= 1 for page in warning.pages)
    if code == "embedded_content":
        assert warning.count is not None
        assert warning.count >= 1
    with pytest.raises(UnsupportedContentError, match="--allow-unsupported"):
        export_document(loaded, manual(loaded, ("Омаров Тимур", "PERSON")))


def test_password_protected_and_broken_files_are_refused() -> None:
    document = pymupdf.open(stream=one_page("x"), filetype="pdf")
    locked = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner"
    )
    with pytest.raises(DocumentError, match="password"):
        load_document(SourceFile("a.pdf", locked))
    with pytest.raises(DocumentError):
        load_document(SourceFile("a.pdf", b"%PDF-1.7\n garbage"))


# --- export without models -----------------------------------------------------------


def test_text_is_really_removed_not_covered() -> None:
    loaded = load_document(SourceFile("a.pdf", one_page(f"Phone {PHONE}, next words")))
    outcome = export_document(
        loaded, manual(loaded, (PHONE, "PHONE_NUMBER")), mode=AnonymizationMode.BLACKOUT
    )
    assert outcome.report.verification.passed
    assert PHONE not in everything(outcome.data)
    assert "next words" in page_text(outcome.data)


def test_kept_text_does_not_move() -> None:
    loaded = load_document(SourceFile("a.pdf", one_page(f"Phone {PHONE}, next words")))
    outcome = export_document(loaded, manual(loaded, (PHONE, "PHONE_NUMBER")))
    assert not any(w.code == "pdf_layout_changed" for w in outcome.report.warnings)
    assert "[PHONE_NUMBER_001]" in page_text(outcome.data)


def test_text_and_images_between_replacements_stay() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 100), f"{PHONE} keep this {IIN}", fontname="helv", fontsize=11)
    red = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    red.set_rect(red.irect, (255, 0, 0))
    page.insert_image(pymupdf.Rect(72, 104, 300, 130), pixmap=red)
    loaded = load_document(SourceFile("a.pdf", document.tobytes()))
    outcome = export_document(loaded, manual(loaded, (PHONE, "PHONE_NUMBER"), (IIN, "KZ_IIN")))
    assert outcome.report.verification.passed
    assert "keep this" in page_text(outcome.data)
    output = pymupdf.open(stream=outcome.data, filetype="pdf")
    pixels = output[0].get_pixmap(clip=pymupdf.Rect(80, 110, 290, 125)).samples
    assert all(pixels[i] > 200 and pixels[i + 1] < 60 for i in range(0, len(pixels), 3))


def test_redaction_marks_left_in_the_source_are_applied() -> None:
    document = pymupdf.open(stream=one_page(f"Draft for {IIN} only"), filetype="pdf")
    page = document[0]
    page.add_redact_annot(page.search_for("Draft")[0])
    loaded = load_document(SourceFile("a.pdf", document.tobytes()))
    assert any(w.code == "pdf_pending_redactions" for w in loaded.warnings)
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    assert not any(w.code == "pdf_layout_changed" for w in outcome.report.warnings)
    text = page_text(outcome.data)
    assert "Draft" not in text
    assert "only" in text


def test_placeholder_of_invisible_text_stays_invisible() -> None:
    loaded = load_document(SourceFile("a.pdf", one_page(f"IIN {IIN}", render_mode=3)))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    document = pymupdf.open(stream=outcome.data, filetype="pdf")
    spans = [s for s in document[0].get_texttrace() if "".join(chr(c[0]) for c in s["chars"])]
    assert spans
    assert all(s["type"] == 3 for s in spans)


def test_rejected_value_is_kept() -> None:
    loaded = load_document(SourceFile("a.pdf", one_page("Timur Omarov and Timur Omarov")))
    analysis = manual(loaded, ("Timur Omarov", "PERSON"))
    analysis.entities[1].status = ReviewStatus.REJECTED
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert outcome.report.verification.kept_by_reviewer == 1


def test_output_has_no_edit_history(source: SourceFile, loaded: LoadedDocument) -> None:
    assert source.data.count(b"%%EOF") == 2
    assert "Сапаров" in everything(source.data)  # the old title, in the old revision
    outcome = export_document(loaded, manual(loaded, ("Иванов Иван Иванович", "PERSON")))
    assert outcome.data.count(b"%%EOF") == 1
    assert "Сапаров" not in everything(outcome.data)


# --- export with models --------------------------------------------------------------


@pytest.fixture(scope="module")
def exported(loaded: LoadedDocument, analyzer: Analyzer) -> ExportOutcome:
    return export_document(loaded, analyzer.analyze(loaded.document))


@pytest.mark.models
def test_export_passes_verification(exported: ExportOutcome) -> None:
    assert exported.report.verification.passed, exported.report.verification


@pytest.mark.models
def test_no_original_value_survives_anywhere(exported: ExportOutcome) -> None:
    content = everything(exported.data)
    for secret in SECRETS:
        assert secret not in content, secret


@pytest.mark.models
def test_layout_and_identity_after_export(source: SourceFile, exported: ExportOutcome) -> None:
    before = pymupdf.open(stream=source.data, filetype="pdf")
    after = pymupdf.open(stream=exported.data, filetype="pdf")
    assert after.page_count == before.page_count
    assert [p.rect for p in after] == [p.rect for p in before]
    assert [p.rotation for p in after] == [0, 90]
    assert "Следующая строка под ней остаётся целиком." in after[0].get_text()
    assert not any(w.code == "pdf_layout_changed" for w in exported.report.warnings)
    assert (after.metadata or {}).get("author") == ""
    assert after.get_xml_metadata() == ""
    annotation = next(iter(after[0].annots()))
    assert annotation.info["title"] == "Author"
    widget = next(iter(after[0].widgets()))
    assert widget.field_value.startswith("[PHONE_NUMBER_")
    assert after[0].get_links()[0]["uri"].startswith("mailto:[EMAIL_ADDRESS_")
