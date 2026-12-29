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


# --- machine dates -------------------------------------------------------------------

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _birth_record(
    *, created: object = None, picker: bool = False, revised: str | None = None
) -> bytes:
    """A paragraph with a date of birth; the same date as a timestamp elsewhere."""
    import datetime as dt

    from docx.oxml import parse_xml

    document = docx.Document()
    if created is not None:
        assert isinstance(created, dt.datetime)
        document.core_properties.created = created
    body = document.element.body
    if picker:
        body.insert(
            0,
            parse_xml(
                f"<w:p {_W}>"
                '<w:r><w:t xml:space="preserve">Дата рождения: </w:t></w:r>'
                '<w:sdt><w:sdtPr><w:date w:fullDate="1998-03-13T00:00:00Z">'
                '<w:dateFormat w:val="dd.MM.yyyy"/><w:lid w:val="ru-RU"/></w:date></w:sdtPr>'
                "<w:sdtContent><w:r><w:t>13.03.1998</w:t></w:r></w:sdtContent></w:sdt></w:p>"
            ),
        )
    else:
        document.add_paragraph("Дата рождения: 13.03.1998, вес 3400 г.")
    if revised:
        body.insert(
            1,
            parse_xml(
                f'<w:p {_W}><w:ins w:id="1" w:author="A" w:date="{revised}T09:30:00Z">'
                "<w:r><w:t>Выписан домой.</w:t></w:r></w:ins>"
                f'<w:ins w:id="2" w:author="A" w:date="2025-01-10T09:30:00Z">'
                "<w:r><w:t> Осмотрен.</w:t></w:r></w:ins></w:p>"
            ),
        )
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xml(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def _deterministic() -> Analyzer:
    from engine.config import EngineSettings

    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


def test_a_date_pickers_stored_date_is_removed_with_the_date_of_birth() -> None:
    loaded = load_document(SourceFile("a.docx", _birth_record(picker=True)))
    pickers = [b for b in loaded.document.blocks if b.origin.field == "date picker values"]
    # The document's content, not a timestamp of the file.
    assert [(b.text, b.kind) for b in pickers] == [("1998-03-13T00:00:00Z", BlockKind.OTHER_TEXT)]
    analysis = _deterministic().analyze(loaded.document)
    assert {e.block_id for e in analysis.entities if e.entity_type == "DATE_OF_BIRTH"} == {
        "document#p1",
        "document#datepickers",
    }
    assert "dates_without_birth_label" not in {w.code for w in analysis.warnings}
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    xml = _xml(outcome.data, "word/document.xml")
    assert "1998" not in xml
    assert "<w:date>" in xml  # the date picker stays, without its date
    assert "docx_values_removed" in {w.code for w in outcome.report.warnings}
    docx.Document(io.BytesIO(outcome.data))


def test_a_file_made_on_the_birth_day_loses_its_creation_date() -> None:
    import datetime as dt

    data = _birth_record(created=dt.datetime(1998, 3, 13, 9, 30), revised="1998-03-13")
    loaded = load_document(SourceFile("a.docx", data))
    analysis = _deterministic().analyze(loaded.document)
    births = {e.block_id for e in analysis.entities if e.entity_type == "DATE_OF_BIRTH"}
    assert {"core#dates", "document#dates"} <= births
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    core = _xml(outcome.data, "docProps/core.xml")
    assert "dcterms:created" not in core
    assert "dcterms:modified" in core  # another day: kept
    document = _xml(outcome.data, "word/document.xml")
    assert "1998-03-13" not in document
    assert 'w:date="2025-01-10T09:30:00Z"' in document
    docx.Document(io.BytesIO(outcome.data))


def test_timestamps_on_other_days_are_left_alone() -> None:
    import datetime as dt

    data = _birth_record(created=dt.datetime(2025, 1, 10, 9, 30), revised="2025-01-09")
    loaded = load_document(SourceFile("a.docx", data))
    analysis = _deterministic().analyze(loaded.document)
    stamps = {b.id for b in loaded.document.blocks if b.kind is BlockKind.TIMESTAMP}
    assert not [e for e in analysis.entities if e.block_id in stamps]
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert "docx_values_removed" not in {w.code for w in outcome.report.warnings}
    assert "2025-01-10T09:30:00Z" in _xml(outcome.data, "docProps/core.xml")


# --- forms in tables -----------------------------------------------------------------


def _form(rows: list[tuple[object, object]], merged: bool = False) -> bytes:
    """A label column and a value column; a cell given as a list has one paragraph each."""
    document = docx.Document()
    table = document.add_table(rows=len(rows), cols=3 if merged else 2)
    for index, (label, value) in enumerate(rows):
        label_cell = table.cell(index, 0).merge(table.cell(index, 1)) if merged else None
        cells = (label_cell or table.cell(index, 0), table.cell(index, 2 if merged else 1))
        for cell, content in zip(cells, (label, value), strict=True):
            paragraphs = content if isinstance(content, list) else [content]
            cell.paragraphs[0].text = str(paragraphs[0])
            for text in paragraphs[1:]:
                cell.add_paragraph(str(text))
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("rows", "merged"),
    [
        ([("ФИО", "Иванов Иван Иванович"), ("Дата рождения", "13.03.1998")], True),
        ([("ФИО", "Иванов Иван Иванович"), ("Дата рождения", ["13.03.1998", "г. Алматы"])], False),
        (
            [("ФИО", "Иванов Иван Иванович"), (["Дата рождения", "(дд.мм.гггг)"], "13.03.1998")],
            False,
        ),
        ([("ФИО", "Иванов Иван Иванович"), (["Дата", "рождения"], "13.03.1998")], False),
    ],
)
def test_a_form_label_reaches_its_value_across_merges_and_paragraphs(
    rows: list[tuple[object, object]], merged: bool
) -> None:
    loaded = load_document(SourceFile("a.docx", _form(rows, merged)))
    analysis = _deterministic().analyze(loaded.document)
    found = {(e.entity_type, e.original_text) for e in analysis.entities}
    assert {("PERSON", "Иванов Иван Иванович"), ("DATE_OF_BIRTH", "13.03.1998")} <= found
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert "13.03.1998" not in _xml(outcome.data, "word/document.xml")


@pytest.mark.parametrize(
    ("label", "value"), [("Год рождения:", "1998"), ("Дата рождения:", "март 1998")]
)
def test_a_birth_label_paragraph_labels_the_next_paragraph(label: str, value: str) -> None:
    document = docx.Document()
    for text in ("Анкета", label, value):
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    analysis = _deterministic().analyze(loaded.document)
    births = [e for e in analysis.entities if e.entity_type == "DATE_OF_BIRTH"]
    assert [(e.block_id, e.original_text) for e in births] == [("document#p3", value)]
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert value not in _xml(outcome.data, "word/document.xml")


def test_a_revisions_utc_date_goes_with_its_local_date() -> None:
    from docx.oxml import parse_xml

    document = docx.Document()
    document.add_paragraph("Дата рождения: 13.03.1998")
    du = 'xmlns:w16du="http://schemas.microsoft.com/office/word/2023/wordml/word16du"'
    document.element.body.insert(
        1,
        parse_xml(
            f'<w:p {_W} {du}><w:ins w:id="1" w:author="A" w:date="1998-03-13T09:30:00Z" '
            'w16du:dateUtc="1998-03-13T03:30:00Z"><w:r><w:t>Выписан.</w:t></w:r></w:ins></w:p>'
        ),
    )
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    outcome = export_document(loaded, _deterministic().analyze(loaded.document))
    assert outcome.report.verification.passed
    assert "1998" not in _xml(outcome.data, "word/document.xml")


def test_a_date_picker_that_hides_the_year_is_counted() -> None:
    from docx.oxml import parse_xml

    document = docx.Document()
    document.element.body.insert(
        0,
        parse_xml(
            f"<w:p {_W}>"
            '<w:r><w:t xml:space="preserve">Дата рождения: </w:t></w:r>'
            '<w:sdt><w:sdtPr><w:date w:fullDate="1998-03-13T00:00:00Z">'
            '<w:dateFormat w:val="d MMMM"/></w:date></w:sdtPr>'
            "<w:sdtContent><w:r><w:t>13 марта</w:t></w:r></w:sdtContent></w:sdt></w:p>"
        ),
    )
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    analysis = _deterministic().analyze(loaded.document)
    # The shown "13 марта" has no year; the stored date is not a timestamp of the file,
    # so the warning counts it.
    assert "dates_without_birth_label" in {w.code for w in analysis.warnings}


def test_a_kept_value_split_over_runs_is_still_the_kept_value() -> None:
    document = docx.Document()
    document.add_paragraph("Приёмная: тел. +7 727 250 00 00.")
    paragraph = document.add_paragraph("Бухгалтерия: тел. +7 727 250 00 00")
    paragraph.add_run(" доб. 100.").bold = True  # the kept number spans two runs
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    analysis = _deterministic().analyze(loaded.document)
    for entity in analysis.entities:
        kept = "доб." in entity.original_text or entity.entity_type == "PERSON"
        entity.status = ReviewStatus.REJECTED if kept else ReviewStatus.APPROVED
    outcome = export_document(loaded, analysis)
    # The main line inside the kept number is that kept number, not a residual.
    assert outcome.report.verification.passed
    assert outcome.report.verification.kept_by_reviewer >= 1
    assert "+7 727 250 00 00" in _xml(outcome.data, "word/document.xml")


@pytest.mark.parametrize(
    ("value", "removed"),
    [
        ("<vt:filetime>1998-03-13T00:00:00Z</vt:filetime>", True),  # a date stays a date
        ("<vt:lpwstr>13.03.1998</vt:lpwstr>", False),  # text is replaced
    ],
)
def test_a_custom_propertys_name_labels_its_value(value: str, removed: bool) -> None:
    document = docx.Document()
    document.add_paragraph("Анкета сотрудника.")
    buffer = io.BytesIO()
    document.save(buffer)
    files = parts(buffer.getvalue())
    files["docProps/custom.xml"] = (
        '<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/'
        'officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/'
        'officeDocument/2006/docPropsVTypes"><property fmtid="{D5CDD505-2E9C-101B-9397-'
        f'08002B2CF9AE}}" pid="2" name="Дата рождения">{value}</property></Properties>'
    ).encode()
    files["[Content_Types].xml"] = (
        files["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            '<Override PartName="/docProps/custom.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.custom-properties+xml"/></Types>',
        )
        .encode()
    )
    files["_rels/.rels"] = (
        files["_rels/.rels"]
        .decode()
        .replace(
            "</Relationships>",
            '<Relationship Id="rIdCustom" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>'
            "</Relationships>",
        )
        .encode()
    )
    loaded = load_document(SourceFile("a.docx", zip_of(files)))
    analysis = _deterministic().analyze(loaded.document)
    assert [e.entity_type for e in analysis.entities if e.block_id.startswith("custom")] == [
        "DATE_OF_BIRTH"
    ]
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    custom = _xml(outcome.data, "docProps/custom.xml")
    assert "1998" not in custom
    assert ('name="Дата рождения"' in custom) is not removed
    assert ("docx_values_removed" in {w.code for w in outcome.report.warnings}) is removed


def test_a_formatting_revision_in_the_styles_loses_its_author_and_date() -> None:
    import re

    document = docx.Document()
    document.add_paragraph("Дата рождения: 13.03.1998")
    buffer = io.BytesIO()
    document.save(buffer)
    files = parts(buffer.getvalue())
    revision = (
        '<w:rPrChange w:id="9" w:author="Сапарова Айгерим" w:date="1998-03-13T09:30:00Z">'
        "<w:rPr/></w:rPrChange>"
    )
    styles = files["word/styles.xml"].decode()
    changed = re.sub(
        r'(w:styleId="Normal">.*?<w:rPr>)', rf"\1{revision}", styles, count=1, flags=re.S
    )
    if changed == styles:
        changed = styles.replace(
            'w:styleId="Normal">', f'w:styleId="Normal"><w:rPr>{revision}</w:rPr>', 1
        )
    assert changed != styles
    files["word/styles.xml"] = changed.encode()
    loaded = load_document(SourceFile("a.docx", zip_of(files)))
    analysis = _deterministic().analyze(loaded.document)
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    styles = _xml(outcome.data, "word/styles.xml")
    assert "Сапарова" not in styles
    assert 'w:author="Author"' in styles
    assert "1998" not in styles  # the revision date was the date of birth


# --- tables --------------------------------------------------------------------------


def _with_table(rows: str) -> LoadedDocument:
    from docx.oxml import parse_xml

    document = docx.Document()
    document.element.body.insert(0, parse_xml(f"<w:tbl {_W}><w:tblPr/>{rows}</w:tbl>"))
    buffer = io.BytesIO()
    document.save(buffer)
    return load_document(SourceFile("a.docx", buffer.getvalue()))


def _cell(text: str, properties: str = "") -> str:
    return f"<w:tc><w:tcPr>{properties}</w:tcPr><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


def _cell_places(loaded: LoadedDocument) -> dict[str, tuple[int | None, ...]]:
    return {
        b.text: (b.origin.row, b.origin.column, b.origin.row_span, b.origin.column_span)
        for b in loaded.document.blocks
        if b.kind is BlockKind.TABLE_CELL
    }


def test_merged_cells_say_how_much_they_take() -> None:
    down, more = '<w:vMerge w:val="restart"/>', "<w:vMerge/>"
    loaded = _with_table(
        f"<w:tr>{_cell('wide', '<w:gridSpan w:val="2"/>')}{_cell('c1')}</w:tr>"
        f"<w:tr>{_cell('high', down)}{_cell('b2')}{_cell('again', down)}</w:tr>"
        f"<w:tr>{_cell('', more)}{_cell('b3')}{_cell('under', more)}</w:tr>"
        "<w:tr><w:trPr><w:gridBefore w:val='1'/></w:trPr>" + _cell("b4") + "</w:tr>"
        f"<w:tr>{_cell('odd', '<w:gridSpan w:val="many"/>')}{_cell('b5')}</w:tr>"
    )
    assert _cell_places(loaded) == {
        "wide": (1, 1, None, 2),
        "c1": (1, 3, None, None),
        "high": (2, 1, 2, None),
        "b2": (2, 2, None, None),
        "again": (2, 3, 2, None),
        "b3": (3, 2, None, None),
        "under": (3, 3, None, None),
        "b4": (4, 2, None, None),
        "odd": (5, 1, None, None),
        "b5": (5, 2, None, None),
    }


@pytest.mark.parametrize("wrapped", ["cell", "row"])
def test_cells_and_rows_in_content_controls_are_read_and_exported(wrapped: str) -> None:
    """Templates have them; a cell in one used to stop the document from opening."""

    def control(inner: str) -> str:
        return f"<w:sdt><w:sdtContent>{inner}</w:sdtContent></w:sdt>"

    value = _cell(IIN)
    row = f"<w:tr>{_cell('IIN')}{control(value) if wrapped == 'cell' else value}</w:tr>"
    loaded = _with_table(
        f"<w:tr>{_cell('A')}{_cell('B')}</w:tr>" + (control(row) if wrapped == "row" else row)
    )
    assert _cell_places(loaded)[IIN] == (2, 2, None, None)
    outcome = export_document(loaded, _deterministic().analyze(loaded.document))
    assert outcome.report.verification.passed
    assert IIN not in _xml(outcome.data, "word/document.xml")


# --- about which page ----------------------------------------------------------------

_MARK = "<w:r><w:lastRenderedPageBreak/></w:r>"
_BREAK = '<w:r><w:br w:type="page"/></w:r>'


def _t(text: str) -> str:
    return f"<w:r><w:t>{text}</w:t></w:r>"


def _p(*runs: str, properties: str = "") -> str:
    return f"<w:p><w:pPr>{properties}</w:pPr>{''.join(runs)}</w:p>"


def _about_pages(*body: str) -> dict[str, int | None]:
    from docx.oxml import parse_xml

    document = docx.Document()
    for i, xml in enumerate(body):
        element = parse_xml(xml.replace(">", f" {_W}>", 1))
        document.element.body.insert(i, element)
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile("a.docx", buffer.getvalue()))
    assert all(b.origin.page is None for b in loaded.document.blocks)  # never as exact
    return {
        b.text.strip(): b.origin.about_page
        for b in loaded.document.blocks
        if b.origin.part == "word/document.xml" and b.origin.paragraph
    }


def test_the_marks_of_word_say_about_which_page() -> None:
    assert _about_pages(
        _p(_t("one")),
        _p(_MARK, _t("two")),
        _p(_t("over the edge"), _MARK, _t(" of a page")),
        _p(_t("three")),
        # A break and the mark Word leaves behind it are one new page …
        _p(_BREAK),
        _p(_MARK, _t("four")),
        # … and two breaks are an empty page.
        _p(_BREAK, _MARK, _BREAK),
        _p(_MARK, _t("six")),
        _p(_MARK, _t("seven"), properties="<w:pageBreakBefore/>"),
        _p(_t("still seven"), properties='<w:pageBreakBefore w:val="0"/>'),
        _p(f"<w:del w:id='1' w:author='x'>{_BREAK}</w:del>", _t("not broken")),
    ) == {
        "one": 1,
        "two": 2,
        "over the edge of a page": 2,
        "three": 3,
        "four": 4,
        "six": 6,
        "seven": 7,
        "still seven": 7,
        "not broken": 7,
    }


def test_sections_start_pages_unless_continuous() -> None:
    def ends(kind: str) -> str:
        return f'<w:sectPr><w:type w:val="{kind}"/></w:sectPr>'

    # How a section starts is written at its own end; the last one is the document's.
    assert _about_pages(
        _p(_t("first"), properties=ends("nextPage")),
        _p(_t("second"), properties=ends("continuous")),
        _p(_t("third"), properties=ends("nextPage")),
        _p(_t("fourth")),
    ) == {"first": 1, "second": 1, "third": 2, "fourth": 3}


def test_a_row_is_on_the_page_where_it_begins() -> None:
    def row(*cells: str) -> str:
        return "<w:tr>" + "".join(f"<w:tc>{c}</w:tc>" for c in cells) + "</w:tr>"

    table = "<w:tbl><w:tblPr/>" + "".join(
        [
            row(_p(_t("a1")), _p(_t("b1"))),
            # Both cells go on over the same edge.
            row(_p(_t("a2"), _MARK, _t("x")), _p(_t("b2")) + _p(_MARK, _t("b2 more"))),
            row(_p(_t("a3")), _p(_t("b3"))),
            # This one begins a page: some cells say so, some do not; one is a page longer.
            row(_p(""), _p(_MARK, _t("b4")), _p(_MARK, _t("c4")), _p(_t("d4"), _MARK, _t("y"))),
            row(_p(_t("a5"))),
            row(_p(_MARK, _t("a6"))),
        ]
    )
    pages = _about_pages(table + "</w:tbl>", _p(_t("after")))
    assert pages == {
        "a1": 1, "b1": 1,
        "a2x": 1, "b2": 1, "b2 more": 1,
        "a3": 2, "b3": 2,
        "b4": 3, "c4": 3, "d4y": 3,
        "a5": 4,
        "a6": 5, "after": 5,
    }  # fmt: skip


def test_pages_are_not_made_up() -> None:
    long = [_p(_t("word " * 400 + str(i))) for i in range(5)]
    # No marks: the breaks alone are believed while the pages between them are possible.
    assert set(_about_pages(_p(_t("a")), _p(_BREAK), _p(_t("b"))).values()) == {1, 2}
    assert set(_about_pages(_p(_t("a")), _p(_BREAK), *long).values()) == {None}
    assert set(_about_pages(_p(_t("a")), _p(_BREAK), *long, _p(_MARK, _t("b"))).values()) == {
        1,
        2,
        3,
    }
    assert set(_about_pages(_p(_t("a")), _p(_t("b"))).values()) == {None}


def test_a_text_box_is_on_the_page_of_its_paragraph() -> None:
    box = f"<w:r><w:pict><w:txbxContent>{_p(_t('inside'))}</w:txbxContent></w:pict></w:r>"
    assert _about_pages(_p(_t("a")), _p(_MARK, box, _t("b")), _p(_t("c"))) == {
        "a": 1, "inside": 2, "b": 2, "c": 2,
    }  # fmt: skip


def test_a_name_on_two_paragraphs_of_a_title_page_is_replaced(
    analyzer: Analyzer,
) -> None:
    def build(*lines: str) -> bytes:
        document, target = docx.Document(), io.BytesIO()
        for line in lines:
            document.add_paragraph(line)
        document.save(target)
        return target.getvalue()

    data = build("ТОО «Ромашка", "Тест»", "ДОГОВОР", "Поставщик: ТОО\u00a0«Ромашка Тест», ниже.")
    loaded = load_document(SourceFile("synthetic.docx", data))
    analysis = analyzer.analyze(loaded.document)
    result = export_document(loaded, analysis)
    assert result.report.verification.passed
    assert result.data is not None
    label = "[ORGANIZATION_001]"
    texts = [p.text for p in docx.Document(io.BytesIO(result.data)).paragraphs]
    assert texts == [label, label, "ДОГОВОР", f"Поставщик: {label}, ниже."]
    # Left in the output, it is a residual.
    analysis.entities = [e for e in analysis.entities if e.whole_text is None]
    verification = export_document(loaded, analysis).report.verification
    assert verification.residual_by_type == {"ORGANIZATION": 1}
