import codecs

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import ReviewStatus
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline.documents import export_document, load_document
from engine.core.pipeline.review import set_status
from engine.parsers.base import DocumentError, SourceFile, UnsupportedEncodingError
from engine.parsers.delimited import CsvParser, decode_csv, guess_delimiter, scan

parse = CsvParser().parse


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


def cells(text: str, delimiter: str = ",") -> list[list[str]]:
    rows: dict[int, list[str]] = {}
    for f in scan(text, delimiter):
        rows.setdefault(f.row, []).append(text[f.start : f.end])
    return list(rows.values())


# --- scanner -------------------------------------------------------------------------


def test_scanner_basic_records_and_line_endings() -> None:
    assert cells("a,b\r\nc,d\ne,f\rg,h") == [["a", "b"], ["c", "d"], ["e", "f"], ["g", "h"]]
    assert cells("a,b\n") == [["a", "b"]]
    assert cells("a,,b\n,\n") == [["a", "", "b"], ["", ""]]


def test_scanner_quoted_fields_keep_delimiters_newlines_and_doubled_quotes() -> None:
    text = 'x,"a, b","line1\r\nline2","say ""hi"""\nnext'
    assert cells(text) == [["x", "a, b", "line1\r\nline2", 'say ""hi""'], ["next"]]
    assert [f.quoted for f in scan(text, ",")][:4] == [False, True, True, True]


def test_scanner_malformed_fields_are_kept_whole() -> None:
    # Text after a closing quote, and a quote inside an unquoted field.
    text = '"ab"cd,ef"gh\n'
    fields = scan(text, ",")
    assert [text[f.start : f.end] for f in fields] == ['"ab"cd', 'ef"gh']
    assert not any(f.quoted for f in fields)


def test_scanner_unterminated_quote_runs_to_the_end() -> None:
    text = 'a,"never closed\nИванов,1\n'
    *_, last = scan(text, ",")
    assert text[last.start : last.end] == "never closed\nИванов,1\n"


@settings(max_examples=200)
@given(st.text(alphabet=st.sampled_from(list('ab,;"\r\n И')), max_size=60))
def test_scanner_covers_every_character_that_is_not_syntax(text: str) -> None:
    """No character of content may escape scanning (it would escape detection)."""
    covered = [False] * len(text)
    for field in scan(text, ","):
        for i in range(field.start, field.end):
            covered[i] = True
    for i, char in enumerate(text):
        if not covered[i]:
            assert char in ',"\r\n', (text, i)


# --- decoding and dialect ------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "encoding", "bom"),
    [
        ("ФИО;ИИН\n".encode(), "utf-8", b""),
        (codecs.BOM_UTF8 + "ФИО;ИИН\n".encode(), "utf-8", codecs.BOM_UTF8),
        (codecs.BOM_UTF16_LE + "ФИО;ИИН\n".encode("utf-16-le"), "utf-16-le", codecs.BOM_UTF16_LE),
        (codecs.BOM_UTF16_BE + "ФИО;ИИН\n".encode("utf-16-be"), "utf-16-be", codecs.BOM_UTF16_BE),
        ("ФИО;ИИН\n".encode("cp1251"), "cp1251", b""),
    ],
)
def test_encodings(data: bytes, encoding: str, bom: bytes) -> None:
    decoded = decode_csv(data)
    assert (decoded.text, decoded.encoding, decoded.bom) == ("ФИО;ИИН\n", encoding, bom)
    assert [w.code for w in decoded.warnings] == (
        ["encoding_cp1251"] if encoding == "cp1251" else []
    )


def test_binary_and_broken_bom_are_refused() -> None:
    with pytest.raises(UnsupportedEncodingError):
        decode_csv(b"a,b\x00c")
    with pytest.raises(UnsupportedEncodingError):
        decode_csv(codecs.BOM_UTF8 + b"\xff\xfe\xfa")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a,b,c\n1,2,3\n", ","),
        ("a;b;c\n1;2,5;3\n", ";"),  # decimal commas do not fool it
        ("a\tb\n1\t2\n", "\t"),
        ("a|b\n1|2\n", "|"),
        ('"x;y",z\n"1;2",3\n', ","),  # delimiters inside quotes do not count
        ("one column\nonly\n", ","),
    ],
)
def test_delimiter_is_guessed(text: str, expected: str) -> None:
    assert guess_delimiter(text) == expected


def test_excel_sep_line_sets_delimiter_and_is_not_data() -> None:
    document = parse(SourceFile("a.csv", b"sep=,\r\nName;x,Phone\r\n")).document
    assert [b.text for b in document.blocks] == ["Name;x", "Phone"]
    assert document.blocks[0].origin.row == 1


# --- IR ------------------------------------------------------------------------------


def test_blocks_are_cells_with_positions() -> None:
    text = 'ФИО;Комментарий\r\nИванов Иван;"  звонить\r\nвечером "\r\n;\r\n'
    document = parse(SourceFile("a.csv", text.encode())).document
    assert document.format is DocumentFormat.CSV
    assert document.text == text
    assert [(b.id, b.text) for b in document.blocks] == [
        ("r1c1", "ФИО"),
        ("r1c2", "Комментарий"),
        ("r2c1", "Иванов Иван"),
        ("r2c2", "звонить\r\nвечером"),
    ]
    cell = document.blocks[3]
    assert cell.kind is BlockKind.TABLE_CELL
    assert (cell.origin.row, cell.origin.column, cell.origin.cell) == (2, 2, "B2")
    loc = document.location(cell.id, cell.text.index("вечером"))
    assert (loc.line, loc.column, loc.cell) == (3, 1, "B2")


# --- export --------------------------------------------------------------------------

CSV = (
    "ФИО;ИИН;Телефон;Комментарий\r\n"
    'Иванов И.И.;900101300126;8 701 123 45 67;"тел. 8 701 123 45 67; ""срочно"""\r\n'
    "Петров П.П.;-;н/д;ok\r\n"
)


def export(analyzer: Analyzer, data: bytes, name: str = "a.csv", **kwargs: object) -> bytes:
    loaded = load_document(SourceFile(name, data))
    outcome = export_document(loaded, analyzer.analyze(loaded.document), **kwargs)  # type: ignore[arg-type]
    assert outcome.report.verification.passed, outcome.report.verification
    return outcome.data


def test_export_changes_only_the_replaced_spans(deterministic: Analyzer) -> None:
    output = export(deterministic, CSV.encode()).decode()
    assert output == (
        "ФИО;ИИН;Телефон;Комментарий\r\n"
        "[PERSON_001];[KZ_IIN_001];[PHONE_NUMBER_001];"
        '"тел. [PHONE_NUMBER_001]; ""срочно"""\r\n'
        "[PERSON_002];-;н/д;ok\r\n"
    )


def test_export_keeps_encoding_and_bom(deterministic: Analyzer) -> None:
    for data, codec, bom in [
        (CSV.encode("cp1251"), "cp1251", b""),
        (codecs.BOM_UTF16_LE + CSV.encode("utf-16-le"), "utf-16-le", codecs.BOM_UTF16_LE),
        (codecs.BOM_UTF8 + CSV.encode(), "utf-8", codecs.BOM_UTF8),
    ]:
        output = export(deterministic, data)
        assert output.startswith(bom) if bom else not output.startswith(codecs.BOM_UTF8)
        assert "[KZ_IIN_001]" in output[len(bom) :].decode(codec)


def test_blackout_in_cp1251_falls_back_to_utf8_with_warning(deterministic: Analyzer) -> None:
    loaded = load_document(SourceFile("a.csv", CSV.encode("cp1251")))
    outcome = export_document(
        loaded, deterministic.analyze(loaded.document), mode=AnonymizationMode.BLACKOUT
    )
    assert outcome.data.startswith(codecs.BOM_UTF8)
    assert "█████" in outcome.data.decode("utf-8-sig")
    assert "csv_encoding_changed" in {w.code for w in outcome.report.warnings}


def test_quote_in_replacement_is_doubled_inside_quoted_field(deterministic: Analyzer) -> None:
    loaded = load_document(SourceFile("a.csv", CSV.encode()))
    analysis = deterministic.analyze(loaded.document)
    for entity in analysis.entities:
        if entity.block_id == "r2c4":
            set_status(analysis, entity.id, ReviewStatus.APPROVED, replacement='"тел"')
    output = export_document(loaded, analysis).data.decode()
    assert '"тел. ""тел""; ""срочно"""' in output


def test_unsafe_replacement_in_unquoted_field_is_refused(deterministic: Analyzer) -> None:
    loaded = load_document(SourceFile("a.csv", CSV.encode()))
    analysis = deterministic.analyze(loaded.document)
    target = next(e for e in analysis.entities if e.block_id == "r2c2")
    set_status(analysis, target.id, ReviewStatus.APPROVED, replacement="a;b")
    with pytest.raises(DocumentError, match="r2c2"):
        export_document(loaded, analysis)
