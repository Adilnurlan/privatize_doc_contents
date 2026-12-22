import io
import zipfile

import docx
import pytest

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import ReviewStatus
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline.documents import (
    ExportOutcome,
    LoadedDocument,
    UnsupportedContentError,
    export_document,
    load_document,
)
from engine.core.pipeline.review import set_status_where
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.docx import DocxParser
from engine.parsers.ooxml.package import OoxmlPackage
from tests.documents.docx_builder import AUTHOR, EMAIL, IIN, SECRETS, build_docx, parts

pytestmark = pytest.mark.models  # names need the spaCy pipelines


@pytest.fixture(scope="module")
def source() -> SourceFile:
    return SourceFile("contract.docx", build_docx())


@pytest.fixture(scope="module")
def loaded(source: SourceFile) -> LoadedDocument:
    return load_document(source)


@pytest.fixture(scope="module")
def exported(loaded: LoadedDocument, analyzer: Analyzer) -> ExportOutcome:
    return export_document(loaded, analyzer.analyze(loaded.document))


def texts(loaded: LoadedDocument, kind: BlockKind) -> list[str]:
    return [b.text for b in loaded.document.blocks if b.kind is kind]


# --- parsing -------------------------------------------------------------------------


def test_every_hiding_place_becomes_a_block(loaded: LoadedDocument) -> None:
    assert loaded.document.format is DocumentFormat.DOCX
    assert loaded.document.text is None
    # A name split over runs with different formatting is one block text.
    assert f"Договор с Иванов Иван Иванович, ИИН {IIN}." in texts(loaded, BlockKind.PARAGRAPH)
    assert texts(loaded, BlockKind.DELETED_TEXT) == ["Ответственный: Сапарова Айгерим"]
    assert "Ответственный: Омаров Тимур" in texts(loaded, BlockKind.PARAGRAPH)
    assert texts(loaded, BlockKind.HEADER) == [f"Исполнитель: {EMAIL}"]
    assert texts(loaded, BlockKind.FOOTER) == [f"ИИН {IIN}"]
    assert texts(loaded, BlockKind.COMMENT) == ["Позвонить Петрову П.П."]
    assert texts(loaded, BlockKind.TEXT_BOX) == ["Тел. 8 701 123 45 67"]
    assert ' HYPERLINK "mailto:erlan@mail.kz" ' in texts(loaded, BlockKind.FIELD_CODE)
    assert texts(loaded, BlockKind.HYPERLINK) == ["mailto:erlan@mail.kz"]
    assert texts(loaded, BlockKind.ALT_TEXT) == ["Контакты: Петров"]
    metadata = texts(loaded, BlockKind.METADATA)
    assert "Договор с Ивановым И.И." in metadata
    assert f"Контакт: {EMAIL}" in metadata


def test_table_cells_have_rows_and_grid_columns(loaded: LoadedDocument) -> None:
    cells = [b for b in loaded.document.blocks if b.kind is BlockKind.TABLE_CELL]
    assert [(b.text, b.origin.row, b.origin.column) for b in cells] == [
        ("ФИО", 1, 1),
        ("Телефон", 1, 2),
        ("Сапарова Айгерим", 2, 1),
        ("+7 701 555 44 33", 2, 2),
    ]
    assert len({b.origin.table for b in cells}) == 1


def test_warnings_describe_what_was_found(loaded: LoadedDocument) -> None:
    codes = {w.code for w in loaded.warnings}
    assert {
        "docx_tracked_changes",
        "docx_hidden_text",
        "docx_comments",
        "docx_thumbnail_removed",
        "docx_identity_removed",
    } <= codes
    assert not any(w.blocking for w in loaded.warnings)


def test_parsing_is_deterministic(source: SourceFile) -> None:
    first = DocxParser().parse(source).document.blocks
    second = DocxParser().parse(source).document.blocks
    assert first == second


# --- export --------------------------------------------------------------------------


def test_export_passes_verification_and_opens(exported: ExportOutcome) -> None:
    assert exported.report.verification.passed, exported.report.verification
    docx.Document(io.BytesIO(exported.data))


def test_no_original_value_survives_anywhere_in_the_package(exported: ExportOutcome) -> None:
    for name, content in parts(exported.data).items():
        text = content.decode("utf-8", "ignore")
        for secret in SECRETS:
            assert secret not in text, (name, secret)


def test_untouched_parts_are_byte_identical(source: SourceFile, exported: ExportOutcome) -> None:
    before, after = parts(source.data), parts(exported.data)
    changed = {name for name in before if before[name] != after.get(name)}
    assert changed == {
        "_rels/.rels",  # thumbnail relationship removed
        "docProps/thumbnail.jpeg",  # removed
        "docProps/core.xml",
        "docProps/app.xml",
        "word/document.xml",
        "word/_rels/document.xml.rels",
        "word/header1.xml",
        "word/footer1.xml",
        "word/comments.xml",
    }
    assert "docProps/thumbnail.jpeg" not in after
    assert list(after) == [n for n in before if n in after]  # same order


def test_formatting_of_split_runs_is_kept(exported: ExportOutcome) -> None:
    paragraph = docx.Document(io.BytesIO(exported.data)).paragraphs[0]
    runs = [(r.text, r.bold, r.italic) for r in paragraph.runs]
    # The placeholder takes the first run's formatting; the covered rest is emptied.
    assert runs[0] == ("Договор с ", None, None)
    assert runs[1][0].startswith("[PERSON_")
    assert runs[1][1] is True
    assert runs[2] == ("", None, True)
    assert runs[3][0] == ", ИИН [KZ_IIN_001]."


def test_identity_metadata_and_authors_are_removed(exported: ExportOutcome) -> None:
    document = docx.Document(io.BytesIO(exported.data))
    assert document.core_properties.author == ""
    assert document.core_properties.last_modified_by == ""
    app = parts(exported.data)["docProps/app.xml"].decode()
    assert "<Company>" not in app
    assert "<Manager>" not in app
    body = parts(exported.data)["word/document.xml"].decode()
    comments = parts(exported.data)["word/comments.xml"].decode()
    assert AUTHOR not in body + comments
    assert 'w:author="Author"' in body
    assert 'w:initials="A"' in comments


def test_rejected_value_is_kept(loaded: LoadedDocument, analyzer: Analyzer) -> None:
    analysis = analyzer.analyze(loaded.document)
    set_status_where(analysis, ReviewStatus.REJECTED, entity_type="PHONE_NUMBER")
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert outcome.report.rejected >= 1
    assert "+7 701 555 44 33" in parts(outcome.data)["word/document.xml"].decode()


def test_embedded_objects_block_export_unless_allowed(analyzer: Analyzer) -> None:
    loaded = load_document(SourceFile("a.docx", build_docx(embedded_object=True)))
    assert any(w.code == "embedded_content" and w.blocking for w in loaded.warnings)
    analysis = analyzer.analyze(loaded.document)
    with pytest.raises(UnsupportedContentError, match="--allow-unsupported"):
        export_document(loaded, analysis)
    outcome = export_document(loaded, analysis, allow_unsupported=True)
    assert outcome.report.verification.passed
    # Kept unchanged, as the warning says.
    assert parts(outcome.data)["word/embeddings/oleObject1.bin"] == b"\xd0\xcf\x11\xe0binary"


# --- package safety ------------------------------------------------------------------


def zip_of(files: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


CT = (
    b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
    b'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'
)


def test_zip_bomb_is_refused() -> None:
    bomb = zip_of(
        {"[Content_Types].xml": CT, "word/document.xml": b"<a>" + b" " * 50_000_000 + b"</a>"}
    )
    with pytest.raises(DocumentError, match="suspiciously compressed"):
        OoxmlPackage.open(bomb)


def test_doctype_and_entities_are_refused() -> None:
    xxe = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'
    package = OoxmlPackage.open(zip_of({"[Content_Types].xml": CT, "x.xml": xxe}))
    with pytest.raises(DocumentError, match="DOCTYPE"):
        package.xml("x.xml")


def test_archive_without_content_types_is_refused() -> None:
    with pytest.raises(DocumentError, match="content types"):
        OoxmlPackage.open(zip_of({"word/document.xml": b"<a/>"}))


def test_text_shared_by_a_paragraph_and_its_previous_version_is_edited_once() -> None:
    """A name in unchanged text of a paragraph with a tracked deletion is in two blocks."""
    from docx.oxml import parse_xml

    from engine.core.detection.models import AnalysisResult
    from engine.core.pipeline.review import add_manual_entity

    document = docx.Document()
    paragraph = document.add_paragraph()._p
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    paragraph.append(
        parse_xml(f'<w:r {w}><w:t xml:space="preserve">Иванов Иван подписал </w:t></w:r>')
    )
    paragraph.append(
        parse_xml(
            f'<w:del {w} w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z">'
            "<w:r><w:delText>старый договор</w:delText></w:r></w:del>"
        )
    )
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    analysis = AnalysisResult(
        document_id=loaded.document.id,
        format=loaded.document.format,
        source_sha256=loaded.document.source_sha256,
        engine_version="test",
    )
    assert add_manual_entity(loaded.document, analysis, "Иванов Иван", "PERSON") == 2
    outcome = export_document(loaded, analysis, mode=AnonymizationMode.BLACKOUT)
    assert outcome.report.verification.passed
    text = docx.Document(io.BytesIO(outcome.data)).paragraphs[0].runs[0].text
    assert text == "█████ подписал "
