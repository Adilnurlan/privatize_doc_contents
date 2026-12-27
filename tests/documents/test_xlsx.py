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
    counted = {w.code: w.count for w in loaded.warnings}
    assert counted["xlsx_hidden_sheets"] is not None
    assert counted["xlsx_hidden_sheets"] >= 1
    assert counted["xlsx_pivot_caches"] is None  # nothing counted in its message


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


# --- dates ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "date1904", "text"),
    [
        ("35867", False, "1998-03-13"),
        ("35867.5", False, "1998-03-13 12:00:00"),
        ("34405", True, "1998-03-13"),  # the same day, counted from 1904
        ("61", False, "1900-03-01"),
        ("60", False, "60"),  # Excel's fictional 1900-02-29 and the days before it
        ("0.75", False, "0.75"),  # a time of day alone
        ("0", True, "0"),
        ("-5", False, "-5"),
        ("1e10", False, "1e10"),  # past year 9999
        ("nan", False, "nan"),
        ("abc", False, "abc"),
    ],
)
def test_date_serials_read_as_dates(raw: str, date1904: bool, text: str) -> None:
    from engine.parsers.ooxml.model import serial_to_text

    assert serial_to_text(raw, date1904) == text


def _dates_workbook(epoch: object = None) -> bytes:
    import datetime as dt

    workbook = openpyxl.Workbook()
    if epoch is not None:
        workbook.epoch = epoch
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ФИО", "Дата рождения", "Дата договора", "Сумма"])
    sheet.append(["Ким Виталий", dt.date(1998, 3, 13), dt.date(2025, 3, 1), 35867])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_date_cells_are_read_as_dates_and_numbers_stay_numbers() -> None:
    from openpyxl.utils.datetime import CALENDAR_MAC_1904

    for epoch in (None, CALENDAR_MAC_1904):
        loaded = load_document(SourceFile("a.xlsx", _dates_workbook(epoch)))
        cells = block_texts(loaded, BlockKind.TABLE_CELL)
        # An amount of 35867 is a number: only a cell in a date format is a date.
        assert [cells[f"sheet1!{r}"] for r in ("B2", "C2", "D2")] == [
            "1998-03-13",
            "2025-03-01",
            "35867",
        ]
        assert "xlsx_date_cells" not in {w.code for w in loaded.warnings}


def test_a_date_of_birth_cell_is_replaced_by_text(deterministic: Analyzer) -> None:
    loaded = load_document(SourceFile("a.xlsx", _dates_workbook()))
    analysis = deterministic.analyze(loaded.document)
    dates = [
        (e.block_id, e.original_text) for e in analysis.entities if e.entity_type == "DATE_OF_BIRTH"
    ]
    assert dates == [("sheet1!B2", "1998-03-13")]  # under "Дата рождения"
    assert "dates_without_birth_label" in {w.code for w in analysis.warnings}
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert 't="inlineStr"' in cell_xml(outcome.data, "B2")
    assert "[DATE_OF_BIRTH_001]" in cell_xml(outcome.data, "B2")
    assert "<v>45717</v>" in cell_xml(outcome.data, "C2")  # the contract date is kept
    assert "xlsx_numbers_to_text" in {w.code for w in outcome.report.warnings}
    reopened = openpyxl.load_workbook(io.BytesIO(outcome.data))
    sheet = reopened.active
    assert sheet is not None
    assert sheet["B2"].value == "[DATE_OF_BIRTH_001]"


def _birth_formula_workbook(formula: str, cached: str, cell_type: str | None = None) -> bytes:
    """A date-of-birth cell holding a formula, with Excel's cached value."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ФИО", "Дата рождения"])
    sheet.append(["Ким Виталий", formula])
    sheet["B2"].number_format = "DD.MM.YYYY"
    buffer = io.BytesIO()
    workbook.save(buffer)
    files = parts(buffer.getvalue())
    xml = files["xl/worksheets/sheet1.xml"].decode()
    head = f' t="{cell_type}">' if cell_type else ">"
    xml = re.sub(
        r'(<c r="B2"[^>]*)>(<f>[^<]*</f>)(?:<v\s*/>|<v>[^<]*</v>)?',
        lambda m: f"{m.group(1)}{head}{m.group(2)}<v>{cached}</v>",
        xml,
    )
    files["xl/worksheets/sheet1.xml"] = xml.encode()
    return zip_of(files)


@pytest.mark.parametrize(
    ("formula", "cached", "cell_type"),
    [
        ("=DATE(1998,3,13)", "35867", None),
        ("=35867", "35867", None),
        ("=DATE(1998,3,13)+0", "35867", None),
        ("=DATE(1998,1+2,13)", "35867", None),  # arguments calculated
        ("=DATE(1998,3,13.0)", "35867", None),
        ("=DATE(98,3,13)", "35867", None),  # a year below 1900 counts from 1900
        ("=DATE(1997,15,13)", "35867", None),  # month 15 of 1997 is March 1998
        ('=VALUE("35867")', "35867", None),  # a number in a text literal
        ("=1+1", "35867", None),  # a constant: Excel calculates it again
        ('=TEXT(35867,"dd.mm.yyyy")', "13.03.1998", "str"),  # a text result
        ('=IF(A2="","",TEXT(DATE(1998,3,13),"dd.mm.yyyy"))', "13.03.1998", "str"),
    ],
)
def test_a_formula_that_writes_out_a_date_of_birth_refuses_the_export(
    deterministic: Analyzer, formula: str, cached: str, cell_type: str | None
) -> None:
    data = _birth_formula_workbook(formula, cached, cell_type)
    loaded = load_document(SourceFile("a.xlsx", data))
    analysis = deterministic.analyze(loaded.document)
    dates = {(e.block_id, e.entity_type) for e in analysis.entities}
    assert ("sheet1!B2", "DATE_OF_BIRTH") in dates
    with pytest.raises(DocumentError, match="The formula of cell Sheet!B2 writes out"):
        export_document(loaded, analysis)


def test_a_date_literal_in_a_formula_is_replaced(deterministic: Analyzer) -> None:
    data = _birth_formula_workbook('=DATEVALUE("1998-03-13")', "35867")
    loaded = load_document(SourceFile("a.xlsx", data))
    analysis = deterministic.analyze(loaded.document)
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert "1998-03-13" not in sheet_xml(outcome.data)
    assert 'DATEVALUE("[DATE_OF_BIRTH_001]")' in cell_xml(outcome.data, "B2")


@pytest.mark.parametrize(
    "formula",
    [
        "=C2",
        "=E2",  # "E" is a column here, not an exponent
        "=e2",
        "=E2+0",
        "=E2*1",
        '=IF(C2="",DATE(1900,1,1),C2)',  # a default that is not the value
        "=MAX(C2,DATE(1950,1,1))",
        "=[@DOB]",  # a structured reference is a reference, not an empty constant
    ],
)
def test_a_formula_that_refers_to_other_cells_is_kept(
    deterministic: Analyzer, formula: str
) -> None:
    data = _birth_formula_workbook(formula, "35867")
    loaded = load_document(SourceFile("a.xlsx", data))
    analysis = deterministic.analyze(loaded.document)
    outcome = export_document(loaded, analysis)
    assert f"<f>{formula[1:]}</f><v>[DATE_OF_BIRTH_001]</v>" in cell_xml(outcome.data, "B2")


def test_a_formula_saved_without_its_value_is_reported() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ФИО", "Дата рождения"])
    sheet.append(["Ким Виталий", "=DATE(1998,3,13)"])
    buffer = io.BytesIO()
    workbook.save(buffer)  # openpyxl does not calculate: <v></v>
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    warning = next(w for w in loaded.warnings if w.code == "xlsx_formulas_without_values")
    assert warning.message.startswith("1 formula cell(s)")


def test_iso_date_cells_are_read_like_date_serials(deterministic: Analyzer) -> None:
    import datetime as dt

    workbook = openpyxl.Workbook(iso_dates=True)
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ФИО", "Дата рождения"])
    sheet.append(["Ким Виталий", dt.datetime(1998, 3, 13)])
    sheet.append(["Ли Анна", dt.datetime(1999, 4, 14, 10, 30)])
    buffer = io.BytesIO()
    workbook.save(buffer)
    assert 't="d"><v>1998-03-13T00:00:00</v>' in sheet_xml(buffer.getvalue())
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    cells = block_texts(loaded, BlockKind.TABLE_CELL)
    assert (cells["sheet1!B2"], cells["sheet1!B3"]) == ("1998-03-13", "1999-04-14 10:30:00")
    outcome = export_document(loaded, deterministic.analyze(loaded.document))
    assert outcome.report.verification.passed
    assert "<t>[DATE_OF_BIRTH_001]</t>" in cell_xml(outcome.data, "B2")
    assert "<t>[DATE_OF_BIRTH_002]</t>" in cell_xml(outcome.data, "B3")


def _chart_over_birth_dates(
    epoch: object = None, serials: tuple[int, int] = (35867, 36264)
) -> bytes:
    import datetime as dt

    from openpyxl.chart import LineChart, Reference

    workbook = openpyxl.Workbook()
    if epoch is not None:
        workbook.epoch = epoch
    sheet = workbook.active
    assert sheet is not None
    for row in (
        ["ФИО", "Дата рождения", "Стаж"],
        ["Ким Виталий", dt.date(1998, 3, 13), 5],
        ["Ли Анна", dt.date(1999, 4, 14), 3],
    ):
        sheet.append(row)
    chart = LineChart()
    chart.add_data(Reference(sheet, min_col=3, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=2, min_row=2, max_row=3))
    sheet.add_chart(chart, "E2")
    buffer = io.BytesIO()
    workbook.save(buffer)
    files = parts(buffer.getvalue())
    # Excel caches the categories in the column's date format.
    files["xl/charts/chart1.xml"] = re.sub(
        r"(<cat><numRef><f>[^<]*</f>)",
        r'\1<numCache><formatCode>dd\\.mm\\.yyyy</formatCode><ptCount val="2"/>'
        rf'<pt idx="0"><v>{serials[0]}</v></pt><pt idx="1"><v>{serials[1]}</v></pt></numCache>',
        files["xl/charts/chart1.xml"].decode(),
    ).encode()
    return zip_of(files)


@pytest.mark.parametrize("in_1904", [False, True])
def test_dates_cached_in_a_chart_are_found_and_removed(
    deterministic: Analyzer, in_1904: bool
) -> None:
    from openpyxl.utils.datetime import CALENDAR_MAC_1904

    # A chart that names no date system counts like its workbook (34405 is 1998-03-13
    # from 1904).
    data = (
        _chart_over_birth_dates(CALENDAR_MAC_1904, (34405, 34802))
        if in_1904
        else _chart_over_birth_dates()
    )
    loaded = load_document(SourceFile("a.xlsx", data))
    chart = {b.id: b.text for b in loaded.document.blocks if b.id.startswith("charts/")}
    assert sorted(t for t in chart.values() if t.startswith("19")) == ["1998-03-13", "1999-04-14"]
    analysis = deterministic.analyze(loaded.document)
    in_chart = [e for e in analysis.entities if e.block_id in chart]
    assert sorted(e.entity_type for e in in_chart) == ["DATE_OF_BIRTH"] * 2
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    xml = parts(outcome.data)["xl/charts/chart1.xml"].decode()
    assert "<v>" not in xml.split("<cat>")[1].split("</cat>")[0]
    assert '<ptCount val="2"/></numCache>' in xml  # the points go, the cache stays valid
    assert "xlsx_values_removed" in {w.code for w in outcome.report.warnings}
    openpyxl.load_workbook(io.BytesIO(outcome.data))


def _pivot_over_birth_dates() -> bytes:
    import datetime as dt

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ФИО", "Дата рождения"])
    sheet.append(["Ким Виталий", dt.date(1998, 3, 13)])
    buffer = io.BytesIO()
    workbook.save(buffer)
    files = parts(buffer.getvalue())
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    files["xl/pivotCache/pivotCacheDefinition1.xml"] = (
        f'<?xml version="1.0"?><pivotCacheDefinition xmlns="{namespace}" recordCount="1">'
        '<cacheSource type="worksheet"><worksheetSource ref="A1:B2" sheet="Sheet"/>'
        '</cacheSource><cacheFields count="1"><cacheField name="Дата рождения" numFmtId="14">'
        '<sharedItems containsDate="1" containsNonDate="0" containsSemiMixedTypes="0" '
        'containsString="0" minDate="1998-03-13T00:00:00" maxDate="1998-03-13T00:00:00" '
        'count="1"><d v="1998-03-13T00:00:00"/></sharedItems></cacheField></cacheFields>'
        "</pivotCacheDefinition>"
    ).encode()
    content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    types = (
        files["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            '<Override PartName="/xl/pivotCache/pivotCacheDefinition1.xml" '
            f'ContentType="{content_type}.pivotCacheDefinition+xml"/></Types>',
        )
    )
    files["[Content_Types].xml"] = types.encode()
    return zip_of(files)


def test_pivot_cache_dates_are_read_and_cannot_be_changed(deterministic: Analyzer) -> None:
    loaded = load_document(SourceFile("a.xlsx", _pivot_over_birth_dates()))
    pivot = {b.id: b.text for b in loaded.document.blocks if b.origin.field == "pivot cache"}
    assert (
        sorted(t for t in pivot.values() if t.startswith("1998")) == ["1998-03-13T00:00:00"] * 3
    )  # the item, minDate and maxDate
    analysis = deterministic.analyze(loaded.document)
    copies = [e for e in analysis.entities if e.block_id in pivot]
    assert {(e.entity_type, e.original_text) for e in copies} == {("DATE_OF_BIRTH", "1998-03-13")}
    with pytest.raises(DocumentError, match="pivot table's cached date") as refused:
        export_document(loaded, analysis)
    # Leaving the field out of the layout does not empty the cache: that is no advice.
    assert "source range" in str(refused.value)
    assert "remove that field" not in str(refused.value)
    # Kept by the reviewer, the copies stay and the export goes through.
    for entity in copies:
        entity.status = ReviewStatus.REJECTED
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert "[DATE_OF_BIRTH_001]" in cell_xml(outcome.data, "B2")


def test_merged_cells_and_hidden_sheets_are_told() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet["B2"] = "title"
    sheet["B5"] = "single"
    sheet.merge_cells("B2:D3")
    workbook.create_sheet("second").sheet_state = "hidden"
    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    blocks = {block.id: block for block in loaded.document.blocks}
    title, single = blocks["sheet1!B2"].origin, blocks["sheet1!B5"].origin
    assert (title.row_span, title.column_span) == (2, 3)
    assert (single.row_span, single.column_span) == (None, None)
    assert blocks["workbook#sheet1"].origin.field == "sheet name"
    assert blocks["workbook#sheet2"].origin.field == "hidden sheet name"


def test_a_merged_form_label_reaches_its_value(deterministic: Analyzer) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    rows = [("ФИО", "Иванов Иван Иванович"), ("Дата рождения", "13.03.1998")]
    for row, (label, value) in enumerate(rows, 1):
        sheet.cell(row, 1, label)
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        sheet.cell(row, 3, value)
    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    analysis = deterministic.analyze(loaded.document)
    found = {(e.block_id, e.entity_type) for e in analysis.entities}
    assert {("sheet1!C1", "PERSON"), ("sheet1!C2", "DATE_OF_BIRTH")} <= found
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed


def _add_part(files: dict[str, bytes], name: str, content: str, content_type: str) -> None:
    files[name] = content.encode()
    types = (
        files["[Content_Types].xml"]
        .decode()
        .replace("</Types>", f'<Override PartName="/{name}" ContentType="{content_type}"/></Types>')
    )
    files["[Content_Types].xml"] = types.encode()


def test_dates_cached_in_an_excel_2016_chart_are_found_and_removed(
    deterministic: Analyzer,
) -> None:
    files = parts(_dates_workbook())
    namespace = "http://schemas.microsoft.com/office/drawing/2014/chartex"
    _add_part(
        files,
        "xl/charts/chartEx1.xml",
        f'<?xml version="1.0"?><cx:chartSpace xmlns:cx="{namespace}"><cx:chartData>'
        '<cx:data id="0"><cx:numDim type="val"><cx:f>Sheet!$B$2</cx:f>'
        '<cx:lvl ptCount="1" formatCode="dd\\.mm\\.yyyy"><cx:pt idx="0">35867</cx:pt>'
        "</cx:lvl></cx:numDim></cx:data></cx:chartData></cx:chartSpace>",
        "application/vnd.ms-office.chartex+xml",
    )
    loaded = load_document(SourceFile("a.xlsx", zip_of(files)))
    analysis = deterministic.analyze(loaded.document)
    assert ("DATE_OF_BIRTH", "1998-03-13") in {
        (e.entity_type, e.original_text) for e in analysis.entities if "chartEx" in e.block_id
    }
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    assert "35867" not in parts(outcome.data)["xl/charts/chartEx1.xml"].decode()


_FMTID = 'fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"'


def _with_custom_properties(data: bytes, properties: str) -> bytes:
    files = parts(data)
    _add_part(
        files,
        "docProps/custom.xml",
        '<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/'
        'officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/'
        f'officeDocument/2006/docPropsVTypes">{properties}</Properties>',
        "application/vnd.openxmlformats-officedocument.custom-properties+xml",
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
    return zip_of(files)


@pytest.mark.parametrize(
    "birth",
    [
        "<vt:filetime>1998-03-13T00:00:00Z</vt:filetime>",
        "<vt:date>1998-03-13T00:00:00Z</vt:date>",
        # A list of dates: the whole property goes, as one item cannot be taken out alone.
        '<vt:vector size="2" baseType="filetime"><vt:filetime>2024-01-09T00:00:00Z'
        "</vt:filetime><vt:filetime>1998-03-13T00:00:00Z</vt:filetime></vt:vector>",
    ],
)
def test_a_date_property_that_is_the_date_of_birth_is_removed(
    deterministic: Analyzer, birth: str
) -> None:
    data = _with_custom_properties(
        _dates_workbook(),
        f'<property {_FMTID} pid="2" name="Принят"><vt:filetime>2025-03-01T00:00:00Z'
        f'</vt:filetime></property><property {_FMTID} pid="3" name="Рождён">{birth}</property>',
    )
    loaded = load_document(SourceFile("a.xlsx", data))
    outcome = export_document(loaded, deterministic.analyze(loaded.document))
    assert outcome.report.verification.passed
    assert "xlsx_values_removed" in {w.code for w in outcome.report.warnings}
    custom = parts(outcome.data)["docProps/custom.xml"].decode()
    assert "1998" not in custom
    assert 'name="Рождён"' not in custom  # the property goes: a date must stay a date
    assert "2025-03-01T00:00:00Z" in custom
    openpyxl.load_workbook(io.BytesIO(outcome.data))


def test_a_kept_value_in_rich_text_is_still_the_kept_value(deterministic: Analyzer) -> None:
    kept = "+7 727 250 00 00 доб. 100"
    files = parts(
        workbook_with({"A1": "Приёмная", "B1": "+7 727 250 00 00", "A2": "Бухгалтерия", "B2": kept})
    )
    strings = files["xl/sharedStrings.xml"].decode()
    rich = (
        '<si><r><t xml:space="preserve">+7 727 250 00 00</t></r>'
        '<r><rPr><b/></rPr><t xml:space="preserve"> доб. 100</t></r></si>'
    )
    assert f"<si><t>{kept}</t></si>" in strings
    files["xl/sharedStrings.xml"] = strings.replace(f"<si><t>{kept}</t></si>", rich).encode()
    loaded = load_document(SourceFile("a.xlsx", zip_of(files)))
    analysis = deterministic.analyze(loaded.document)
    for entity in analysis.entities:
        rejected = entity.original_text == kept or entity.entity_type == "PERSON"
        entity.status = ReviewStatus.REJECTED if rejected else ReviewStatus.APPROVED
    outcome = export_document(loaded, analysis)
    # The replaced main line inside the kept number, split over two runs, is that number.
    assert outcome.report.verification.passed
    assert outcome.report.verification.kept_by_reviewer >= 1


@pytest.mark.parametrize("code", ["[h]:mm", "[mm]:ss", "0.00"])
def test_durations_are_numbers_not_dates(code: str) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["Сотрудник", "Итого часов"])
    sheet.append(["Ким Виталий", 62.5])  # 1500 hours: day 62.5 would be 1900-03-02
    sheet["B2"].number_format = code
    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_document(SourceFile("a.xlsx", buffer.getvalue()))
    assert block_texts(loaded, BlockKind.TABLE_CELL)["sheet1!B2"] == "62.5"


def test_an_empty_text_result_is_a_result() -> None:
    data = _birth_formula_workbook('=IF(A2="","",A2)', "", "str")
    loaded = load_document(SourceFile("a.xlsx", data))
    assert "xlsx_formulas_without_values" not in {w.code for w in loaded.warnings}
