import io
import re

import openpyxl
import pytest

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
from engine.parsers.xlsx import formula_literals, header_footer_text
from tests.documents.docx_builder import AUTHOR, EMAIL, HIDDEN_IIN, IIN, LINK_EMAIL
from tests.documents.xlsx_builder import (
    DEFINED_PHONE,
    FORMULA_EMAIL,
    PHONE,
    SECRETS,
    THREAD_EMAIL,
    build_xlsx,
    parts,
    workbook_with,
    zip_of,
)


@pytest.fixture(scope="module")
def source() -> SourceFile:
    return SourceFile("staff.xlsx", build_xlsx())


@pytest.fixture(scope="module")
def loaded(source: SourceFile) -> LoadedDocument:
    return load_document(source)


def block_texts(loaded: LoadedDocument, kind: BlockKind) -> dict[str, str]:
    return {b.id: b.text for b in loaded.document.blocks if b.kind is kind}


def manual(loaded: LoadedDocument, *values: tuple[str, str]) -> AnalysisResult:
    """An analysis with only manually added values: no models needed."""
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


def sheet_xml(data: bytes, number: int = 1) -> str:
    return parts(data)[f"xl/worksheets/sheet{number}.xml"].decode()


def cell_xml(data: bytes, reference: str) -> str:
    match = re.search(rf'<c r="{reference}"[ >].*?</c>', sheet_xml(data))
    assert match, reference
    return match.group(0)


# --- syntax helpers ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "literals"),
    [
        ('"Иванов"', ["Иванов"]),
        ('IF(A1="да","Петров","")', ["да", "Петров"]),
        ('"say ""hi"""&B2', ['say ""hi""']),
        ('\'Лист "1"\'!A1&"x"', ["x"]),  # a quote inside a quoted sheet name
        ("'It''s'!A1", []),
        ('Table1[[#This Row],[Col "a"]]&"b"', ["b"]),
        ('Table1[\'[x]&"c"', ["c"]),
        ("SUM(A1:A9)", []),
        ('"unterminated', ["unterminated"]),
    ],
)
def test_formula_literals(formula: str, literals: list[str]) -> None:
    assert [formula[s:e] for s, e in formula_literals(formula)] == literals


@pytest.mark.parametrize(
    ("value", "texts"),
    [
        (
            "&LКонфиденциально&CИванов И.И.&RСтр. &P из &N",
            ["Конфиденциально", "Иванов И.И.", "Стр. ", " из "],
        ),
        ('&"Arial,Bold"&14Отчёт', ["Отчёт"]),
        ("&KFF0000Петров", ["Петров"]),
        ("A && B", ["A ", " B"]),
        ("plain", ["plain"]),
    ],
)
def test_header_footer_text(value: str, texts: list[str]) -> None:
    assert [value[s:e] for s, e in header_footer_text(value)] == texts


# --- parsing -------------------------------------------------------------------------


def test_every_hiding_place_becomes_a_block(loaded: LoadedDocument) -> None:
    assert loaded.document.format is DocumentFormat.XLSX
    assert loaded.document.text is None
    cells = block_texts(loaded, BlockKind.TABLE_CELL)
    assert cells["sheet1!A3"] == "Сапарова Айгерим"  # shared string
    assert cells["sheet1!B3"] == IIN  # a number
    assert cells["sheet1!A5"] == "Нурланов Данияр"  # inline string
    assert cells["sheet1!A6"] == "Жумабаева Сауле"  # rich text over two runs
    assert cells["sheet1!F3"] == "Сапарова Айгерим"  # cached result of =A3
    assert cells["sheet1!G3"] == IIN  # cached number result of =B3
    assert cells["sheet2!A2"] == HIDDEN_IIN  # hidden sheet
    codes = block_texts(loaded, BlockKind.FIELD_CODE)
    assert codes["sheet1!H3:f"] == f"Контакт: \n{FORMULA_EMAIL}"  # literals only
    assert codes["workbook#name1:f"] == DEFINED_PHONE
    assert "Сапарова Айгерим,Омаров Тимур" in codes.values()  # data validation list
    assert list(block_texts(loaded, BlockKind.HEADER).values()) == [
        "Ответственный: Ахметов Ерлан"  # without the &C code
    ]
    assert sorted(block_texts(loaded, BlockKind.COMMENT).values()) == [
        f"{AUTHOR}:\nПроверить данные у Петрова П.П.",
        f"Написать на {THREAD_EMAIL}",
    ]
    assert list(block_texts(loaded, BlockKind.HYPERLINK).values()) == [f"mailto:{LINK_EMAIL}"]
    assert set(block_texts(loaded, BlockKind.AUTHOR).values()) == {AUTHOR}
    other = block_texts(loaded, BlockKind.OTHER_TEXT).values()
    assert {"Сапарова Айгерим", "Омаров Тимур"} <= set(other)  # pivot cache


def test_cells_have_sheet_row_and_column(loaded: LoadedDocument) -> None:
    block = loaded.document.block("sheet1!B3")
    assert (block.origin.sheet, block.origin.cell, block.origin.row, block.origin.column) == (
        "Сотрудники",
        "B3",
        3,
        2,
    )
    location = loaded.document.location("sheet2!A2", 0)
    assert (location.sheet, location.cell) == ("Архив", "A2")
    assert "Архив" not in repr(location)  # sheet names can be sensitive


def test_warnings_describe_what_was_found(loaded: LoadedDocument) -> None:
    codes = {w.code for w in loaded.warnings}
    assert {
        "xlsx_hidden_sheets",
        "xlsx_comments",
        "xlsx_pivot_caches",
        "xlsx_identity_removed",
    } <= codes
    assert not any(w.blocking for w in loaded.warnings)


def test_parsing_is_deterministic(source: SourceFile) -> None:
    first, second = load_document(source), load_document(source)
    assert [(b.id, b.text) for b in first.document.blocks] == [
        (b.id, b.text) for b in second.document.blocks
    ]


def test_header_row_below_a_caption_gives_column_hints(loaded: LoadedDocument) -> None:
    from engine.core.detection.table_hints import column_hints
    from engine.core.document_ir.models import Language

    hints = column_hints(loaded.document, ["PERSON", "KZ_IIN"], lambda _: Language.RU)
    assert {(h.block_id, h.entity_type) for h in hints} >= {
        ("sheet1!A3", "PERSON"),
        ("sheet1!A4", "PERSON"),
        ("sheet1!A5", "PERSON"),
        ("sheet1!A6", "PERSON"),
        ("sheet1!B3", "KZ_IIN"),
        ("sheet2!A2", "KZ_IIN"),
    }
    assert not any(h.block_id == "sheet1!A2" for h in hints)  # the header itself


# --- export without models -----------------------------------------------------------


def test_shared_string_is_split_when_cells_are_decided_differently() -> None:
    loaded = load_document(
        SourceFile("a.xlsx", workbook_with({"A1": "Омаров Тимур", "A2": "Омаров Тимур"}))
    )
    analysis = manual(loaded, ("Омаров Тимур", "PERSON"))
    for entity in analysis.entities:
        if entity.block_id == "sheet1!A2":
            entity.status = ReviewStatus.REJECTED
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    sheet = openpyxl.load_workbook(io.BytesIO(outcome.data)).active
    assert sheet is not None
    assert sheet["A1"].value == "[PERSON_001]"
    assert sheet["A2"].value == "Омаров Тимур"
    sst = parts(outcome.data)["xl/sharedStrings.xml"].decode()
    assert 'uniqueCount="2"' in sst


def test_shared_string_is_edited_in_place_when_cells_agree() -> None:
    loaded = load_document(
        SourceFile("a.xlsx", workbook_with({"A1": "Омаров Тимур", "A2": "Омаров Тимур"}))
    )
    outcome = export_document(loaded, manual(loaded, ("Омаров Тимур", "PERSON")))
    sst = parts(outcome.data)["xl/sharedStrings.xml"].decode()
    assert sst.count("<si>") == 1
    assert "[PERSON_001]" in sst
    assert "Омаров" not in sst


def test_number_cell_becomes_text_with_its_style() -> None:
    loaded = load_document(SourceFile("a.xlsx", workbook_with({"B3": int(IIN)})))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    assert outcome.report.verification.passed
    after = cell_xml(outcome.data, "B3")
    assert after.startswith('<c r="B3" t="inlineStr"')
    assert "<is><t>[KZ_IIN_001]</t></is>" in after
    assert any(w.code == "xlsx_numbers_to_text" for w in outcome.report.warnings)


def test_replacement_in_a_formula_is_escaped_and_references_kept() -> None:
    loaded = load_document(
        SourceFile("a.xlsx", workbook_with({"A1": '=IF(B1="Омаров Тимур",C1,"")'}))
    )
    analysis = manual(loaded, ("Омаров Тимур", "PERSON"))
    for entity in analysis.entities:
        entity.replacement_override = 'Иван "И"'
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    sheet = openpyxl.load_workbook(io.BytesIO(outcome.data)).active
    assert sheet is not None
    assert sheet["A1"].value == '=IF(B1="Иван ""И""",C1,"")'
    assert any(w.code == "xlsx_formula_text_changed" for w in outcome.report.warnings)


def test_value_in_a_sheet_name_refuses_the_export() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Омаров"
    sheet["A1"] = "Омаров"
    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    analysis = manual(loaded, ("Омаров", "PERSON"))
    with pytest.raises(DocumentError, match="a sheet name contains a value to anonymize"):
        export_document(loaded, analysis)
    # Rejected in the sheet name: the reviewer keeps it there, and the report says so.
    for entity in analysis.entities:
        if entity.block_id.startswith("workbook#"):
            entity.status = ReviewStatus.REJECTED
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert outcome.report.verification.kept_by_reviewer == 1
    workbook = openpyxl.load_workbook(io.BytesIO(outcome.data))
    assert workbook.sheetnames == ["Омаров"]
    assert workbook["Омаров"]["A1"].value == "[PERSON_001]"


def test_header_and_footer_codes_survive() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet["A1"] = "x"
    sheet.oddHeader.left.text = "Омаров Тимур"
    sheet.oddHeader.right.text = "&P"
    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    analysis = manual(loaded, ("Омаров Тимур", "PERSON"))
    for entity in analysis.entities:
        entity.replacement_override = "A&B"
    outcome = export_document(loaded, analysis)
    header = openpyxl.load_workbook(io.BytesIO(outcome.data)).active.oddHeader  # type: ignore[union-attr]
    assert header.left.text == "A&&B"  # an escaped ampersand, not a code
    assert header.right.text == "&P"


def test_revision_log_blocks_export_unless_allowed() -> None:
    loaded = load_document(SourceFile("a.xlsx", build_xlsx(revisions=True)))
    assert any(w.code == "xlsx_revision_log" and w.blocking for w in loaded.warnings)
    with pytest.raises(UnsupportedContentError):
        export_document(loaded, manual(loaded, ("Омаров Тимур", "PERSON")))


def test_embedded_objects_block_export() -> None:
    loaded = load_document(SourceFile("a.xlsx", build_xlsx(embedded_object=True)))
    assert any(w.code == "embedded_content" and w.blocking for w in loaded.warnings)


def test_broken_workbooks_are_refused() -> None:
    files = parts(workbook_with({"A1": "x"}))
    bad_index = dict(files)
    bad_index["xl/worksheets/sheet1.xml"] = files["xl/worksheets/sheet1.xml"].replace(
        b"<v>0</v>", b"<v>7</v>"
    )
    with pytest.raises(DocumentError, match="missing shared string"):
        load_document(SourceFile("a.xlsx", zip_of(bad_index)))
    bad_ref = dict(files)
    bad_ref["xl/worksheets/sheet1.xml"] = files["xl/worksheets/sheet1.xml"].replace(
        b'r="A1"', b'r="1A"'
    )
    with pytest.raises(DocumentError, match="invalid reference"):
        load_document(SourceFile("a.xlsx", zip_of(bad_ref)))
    duplicate = dict(files)
    duplicate["xl/worksheets/sheet1.xml"] = re.sub(
        rb"(<c r=\"A1\".*?</c>)", rb"\1\1", files["xl/worksheets/sheet1.xml"]
    )
    with pytest.raises(DocumentError, match="same place"):
        load_document(SourceFile("a.xlsx", zip_of(duplicate)))
    strict = dict(files)
    strict["xl/workbook.xml"] = files["xl/workbook.xml"].replace(
        b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        b"http://purl.oclc.org/ooxml/spreadsheetml/main",
    )
    with pytest.raises(DocumentError, match="Strict"):
        load_document(SourceFile("a.xlsx", zip_of(strict)))


def test_cells_without_references_get_positions() -> None:
    files = parts(workbook_with({"A1": "ФИО", "B1": "Омаров Тимур"}))
    files["xl/worksheets/sheet1.xml"] = re.sub(
        rb' r="[A-Z]+\d+"', b"", files["xl/worksheets/sheet1.xml"]
    )
    loaded = load_document(SourceFile("a.xlsx", zip_of(files)))
    assert loaded.document.block("sheet1!B1").text == "Омаров Тимур"


# --- export with models --------------------------------------------------------------


@pytest.fixture(scope="module")
def exported(loaded: LoadedDocument, analyzer: Analyzer) -> ExportOutcome:
    return export_document(loaded, analyzer.analyze(loaded.document))


@pytest.mark.models
def test_export_passes_verification_and_opens(exported: ExportOutcome) -> None:
    assert exported.report.verification.passed, exported.report.verification
    workbook = openpyxl.load_workbook(io.BytesIO(exported.data))
    assert workbook["Архив"].sheet_state == "hidden"


@pytest.mark.models
def test_no_original_value_survives_anywhere_in_the_package(exported: ExportOutcome) -> None:
    for name, content in parts(exported.data).items():
        text = content.decode("utf-8", "ignore")
        for secret in SECRETS:
            assert secret not in text, (name, secret)


@pytest.mark.models
def test_untouched_parts_are_byte_identical(source: SourceFile, exported: ExportOutcome) -> None:
    before, after = parts(source.data), parts(exported.data)
    changed = {name for name in before if before[name] != after.get(name)}
    assert changed == {
        "docProps/app.xml",
        "docProps/core.xml",
        "xl/comments/comment1.xml",
        "xl/persons/person.xml",
        "xl/pivotCache/pivotCacheDefinition1.xml",
        "xl/sharedStrings.xml",
        "xl/threadedComments/threadedComment1.xml",
        "xl/workbook.xml",
        "xl/worksheets/_rels/sheet1.xml.rels",
        "xl/worksheets/sheet1.xml",  # sheet2 is unchanged: its IIN is a shared string
    }
    assert list(after) == list(before)


@pytest.mark.models
def test_cells_formulas_and_identity_after_export(exported: ExportOutcome) -> None:
    workbook = openpyxl.load_workbook(io.BytesIO(exported.data))
    sheet = workbook["Сотрудники"]
    assert sheet["B3"].value == "[KZ_IIN_001]"
    assert sheet["F3"].value == "=A3"  # the formula is unchanged
    assert sheet["H3"].value.startswith('="Контакт: "&"[EMAIL_ADDRESS_')
    assert cell_xml(exported.data, "G3") == '<c r="G3" t="str"><f>B3</f><v>[KZ_IIN_001]</v></c>'
    assert str(sheet["A6"].value).startswith("[PERSON_")
    files = {
        name: content.decode("utf-8", "ignore") for name, content in parts(exported.data).items()
    }
    assert "<dc:creator>" not in files["docProps/core.xml"]
    assert "<cp:lastModifiedBy>" not in files["docProps/core.xml"]
    assert "<Company>" not in files["docProps/app.xml"]
    assert "<author>Author</author>" in files["xl/comments/comment1.xml"]
    assert 'displayName="Author"' in files["xl/persons/person.xml"]
    assert "userId" not in files["xl/persons/person.xml"]
    assert "absPath" not in files["xl/workbook.xml"]
    assert files["xl/sharedStrings.xml"].startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert AUTHOR not in "".join(files.values())
    assert EMAIL not in "".join(files.values())
    assert PHONE not in "".join(files.values())


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    from engine.config import EngineSettings

    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


def _with_raw_value(data: bytes, reference: str, raw: str) -> bytes:
    """Rewrite a number cell's stored value, as other writers store it."""
    files = parts(data)
    sheet = files["xl/worksheets/sheet1.xml"].decode()
    sheet = re.sub(rf'(<c r="{reference}"[^>]*><v>)[^<]*(</v>)', rf"\g<1>{raw}\g<2>", sheet)
    files["xl/worksheets/sheet1.xml"] = sheet.encode()
    return zip_of(files)


@pytest.mark.parametrize(
    ("raw", "entity_type"),
    [
        ("50440123454", "KZ_BIN"),  # 050440123454, leading zero lost
        ("10221503368", "KZ_IIN"),  # 010221503368, born 2001
        ("4276390145283310", "PAYMENT_CARD"),  # Excel kept 15 significant digits
        ("4.276390145283317E+15", "PAYMENT_CARD"),  # E-notation
    ],
)
def test_identifiers_stored_as_numbers_are_found_and_removed(
    deterministic: Analyzer, raw: str, entity_type: str
) -> None:
    data = _with_raw_value(workbook_with({"A1": "Контрагент", "B1": 1}), "B1", raw)
    loaded = load_document(SourceFile("a.xlsx", data))
    analysis = deterministic.analyze(loaded.document)
    in_cell = [e for e in analysis.entities if e.block_id.endswith("!B1")]
    assert [(e.entity_type, e.original_text) for e in in_cell] == [(entity_type, raw)]
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert raw not in sheet_xml(outcome.data)
    assert f"[{entity_type}_001]" in cell_xml(outcome.data, "B1")
