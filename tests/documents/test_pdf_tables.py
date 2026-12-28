"""Tables of a PDF page, read cell by cell (ADR 0034)."""

from __future__ import annotations

import pymupdf
import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import BlockKind, TextBlock
from engine.core.pipeline.documents import LoadedDocument, export_document, load_document
from engine.parsers.base import SourceFile
from engine.parsers.pdf import _page_tables
from engine.parsers.pdf_tables import MAX_LINES, Line, find_cell, find_tables, ruled_lines

HEADERS = ["ФИО", "Дата рождения", "ИИН", "Телефон"]
ROWS = [
    ["Сапаров<br>Ержан<br>Болатович", "12.08.1992", "920812300452", "+7 701 123 45<br>67"],
    ["Смирнова<br>Ольга<br>Петровна", "03.11.1990", "901103400127", "8 702 555 12<br>34"],
]


def draw_table(
    page: pymupdf.Page,
    rows: list[list[str]],
    *,
    top: float = 100,
    left: float = 60,
    width: float = 110,
    height: float = 48,
    sides: bool = True,
) -> None:
    columns = len(rows[0])
    right, bottom = left + columns * width, top + len(rows) * height
    for r in range(len(rows) + 1):
        page.draw_line((left, top + r * height), (right, top + r * height), width=0.5)
    for c in range(columns + 1):
        if sides or 0 < c < columns:
            page.draw_line((left + c * width, top), (left + c * width, bottom), width=0.5)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            if text:
                x, y = left + c * width + 4, top + r * height + 3
                page.insert_htmlbox(
                    pymupdf.Rect(x, y, x + width - 8, y + height - 6),
                    f"<p style='font-size:10pt;margin:0'>{text}</p>",
                )


def pdf(*pages: list[list[str]], rotation: int = 0, **options: float | bool) -> bytes:
    document = pymupdf.open()
    for rows in pages:
        page = document.new_page()
        draw_table(page, rows, **options)  # type: ignore[arg-type]
        if rotation:
            page.set_rotation(rotation)
    return bytes(document.tobytes())


def load(data: bytes) -> LoadedDocument:
    return load_document(SourceFile("table.pdf", data))


def cells(loaded: LoadedDocument) -> dict[tuple[int | None, int | None], TextBlock]:
    return {
        (b.origin.row, b.origin.column): b
        for b in loaded.document.blocks
        if b.kind is BlockKind.TABLE_CELL
    }


def words(block: TextBlock) -> str:
    return " ".join(block.text.split())


@pytest.fixture(scope="module")
def rules() -> Analyzer:
    """No language model: what is found is found by rules and by the column titles."""
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


# --- where the cells are --------------------------------------------------------------


@pytest.mark.parametrize("sides", [True, False])
def test_each_cell_is_a_block(sides: bool) -> None:
    found = cells(load(pdf([HEADERS, *ROWS], sides=sides)))
    assert [words(found[1, c]) for c in range(1, 5)] == HEADERS
    assert words(found[2, 1]) == "Сапаров Ержан Болатович"
    assert words(found[3, 4]) == "8 702 555 12 34"
    assert len(found) == 12


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_a_rotated_page_has_the_same_cells(rotation: int) -> None:
    straight = cells(load(pdf([HEADERS, *ROWS])))
    turned = cells(load(pdf([HEADERS, *ROWS], rotation=rotation)))
    assert {k: words(b) for k, b in turned.items()} == {k: words(b) for k, b in straight.items()}


def test_reading_leaves_the_rotation_alone() -> None:
    page = pymupdf.open(stream=pdf([HEADERS, *ROWS], rotation=90), filetype="pdf")[0]
    assert len(_page_tables(page)) == 1
    assert page.rotation == 90


def test_merged_cells_span() -> None:
    document = pymupdf.open()
    page = document.new_page()
    #  +-----------+-----+
    #  |  Контакты |     |
    #  +-----+-----+ ФИО |
    #  | Тел | Адр |     |
    #  +-----+-----+-----+
    for line in (
        ((60, 100), (360, 100)),
        ((60, 130), (260, 130)),
        ((60, 160), (360, 160)),
        ((60, 100), (60, 160)),
        ((160, 130), (160, 160)),
        ((260, 100), (260, 160)),
        ((360, 100), (360, 160)),
    ):
        page.draw_line(*line)
    for point, text in (
        ((64, 120), "Contacts"),
        ((64, 150), "Phone"),
        ((164, 150), "Address"),
        ((264, 135), "Name"),
    ):
        page.insert_text(point, text, fontname="helv", fontsize=10)
    found = cells(load(bytes(document.tobytes())))
    spans = {b.text: (b.origin.row_span, b.origin.column_span) for b in found.values()}
    assert spans == {
        "Contacts": (None, 2),
        "Name": (2, None),
        "Phone": (None, None),
        "Address": (None, None),
    }


def test_text_around_a_table_keeps_its_place() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((60, 60), "Before the table", fontname="helv")
    draw_table(page, [["Name", "Phone"], ["John", "12"]])
    page.insert_text((60, 400), "After the table", fontname="helv")
    blocks = load(bytes(document.tobytes())).document.blocks
    text = [b.text.strip() for b in blocks if b.kind in (BlockKind.PARAGRAPH, BlockKind.TABLE_CELL)]
    assert text == ["Before the table", "Name", "Phone", "John", "12", "After the table"]


def test_a_frame_is_not_a_table() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.draw_rect(pymupdf.Rect(50, 50, 500, 200))
    page.insert_text((60, 100), "A note in a frame", fontname="helv")
    assert cells(load(bytes(document.tobytes()))) == {}


def test_lines_through_words_are_a_drawing() -> None:
    """Graph paper under a text would cut a value in two."""
    document = pymupdf.open()
    page = document.new_page()
    for i in range(20):
        page.draw_line((50, 50 + 20 * i), (450, 50 + 20 * i))
        page.draw_line((50 + 20 * i, 50), (50 + 20 * i, 450))
    page.insert_text((57, 100), "Agreement with Johnathan Smithson", fontname="helv")
    loaded = load(bytes(document.tobytes()))
    assert cells(loaded) == {}
    assert "Agreement with Johnathan Smithson" in {b.text for b in loaded.document.blocks}


def test_no_character_is_lost_or_doubled() -> None:
    """A word over a line, one outside the grid, a table inside a cell: read once each."""
    document = pymupdf.open()
    page = document.new_page()
    long = [f"word{i}" for i in range(30)]
    draw_table(page, [[" ".join(long), "b"], ["c", "d"]], height=120)
    page.draw_rect(pymupdf.Rect(180, 260, 270, 300))  # inside the last cell
    page.draw_line((225, 260), (225, 300))
    page.insert_text((185, 280), "in1", fontname="helv", fontsize=9)
    page.insert_text((230, 280), "in2", fontname="helv", fontsize=9)
    page.insert_text((150, 215), "acrosstheline", fontname="helv", fontsize=6)
    data = bytes(document.tobytes())
    read = " ".join(
        b.text
        for b in load(data).document.blocks
        if b.kind in (BlockKind.PARAGRAPH, BlockKind.TABLE_CELL)
    )
    plain = pymupdf.open(stream=data, filetype="pdf")[0].get_text()
    assert sorted(read.split()) == sorted(plain.split())


# --- what is found in them ------------------------------------------------------------


def test_titles_say_what_the_columns_hold(rules: Analyzer) -> None:
    loaded = load(pdf([HEADERS, *ROWS]))
    found = {
        (e.entity_type, " ".join(e.original_text.split()))
        for e in rules.analyze(loaded.document).entities
    }
    assert found == {
        ("PERSON", "Сапаров Ержан Болатович"),
        ("PERSON", "Смирнова Ольга Петровна"),
        ("DATE_OF_BIRTH", "12.08.1992"),
        ("DATE_OF_BIRTH", "03.11.1990"),
        ("KZ_IIN", "920812300452"),
        ("KZ_IIN", "901103400127"),
        ("PHONE_NUMBER", "+7 701 123 45 67"),
        ("PHONE_NUMBER", "8 702 555 12 34"),
    }


def test_a_table_goes_on_on_the_next_page(rules: Analyzer) -> None:
    loaded = load(pdf([HEADERS, ROWS[0]], [ROWS[1]]))
    entities = rules.analyze(loaded.document).entities
    found = {(e.entity_type, " ".join(e.original_text.split())) for e in entities}
    assert ("PERSON", "Смирнова Ольга Петровна") in found
    assert ("DATE_OF_BIRTH", "03.11.1990") in found


def test_a_table_of_another_width_does_not_go_on(rules: Analyzer) -> None:
    loaded = load(pdf([HEADERS, ROWS[0]], [["Смирнова Ольга", "03.11.1990", "7"]]))
    found = {e.original_text.strip() for e in rules.analyze(loaded.document).entities}
    assert "03.11.1990" not in found


@pytest.mark.parametrize("rotation", [0, 90])
def test_wrapped_values_leave_the_exported_file(rules: Analyzer, rotation: int) -> None:
    loaded = load(pdf([HEADERS, *ROWS], rotation=rotation))
    analysis = rules.analyze(loaded.document)
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    page = pymupdf.open(stream=outcome.data, filetype="pdf")[0]
    text = page.get_text()
    for value in ("Сапаров", "Ержан", "Болатович", "Смирнова", "Ольга", "Петровна"):
        assert value not in text
    for value in ("1992", "1990", "920812300452", "123 45", "555 12"):
        assert value not in text
    assert all(title in " ".join(text.split()) for title in ("ФИО", "ИИН", "Телефон"))
    assert page.rotation == rotation


# --- the lines ------------------------------------------------------------------------


def grid(rows: int, columns: int, size: float = 20) -> tuple[list[Line], list[Line]]:
    return (
        [Line(i * size, 0, columns * size) for i in range(rows + 1)],
        [Line(i * size, 0, rows * size) for i in range(columns + 1)],
    )


def test_broken_borders_are_one_line() -> None:
    across, down = ruled_lines(
        [
            {"items": [("l", (0, 0), (50, 0)), ("l", (51, 0.4), (100, 0.4))]},
            {"items": [("re", (0, 20, 100, 20.5), 1)]},  # a thin rectangle
            {"items": [("l", (0, 0), (40, 30))]},  # slanted
        ]
    )
    assert [(line.start, line.end) for line in across] == [(0, 100), (0, 100)]
    assert down == []


def test_a_curve_is_no_line() -> None:
    curve = ("c", (0, 0), (10, 0), (20, 0), (30, 0))
    assert ruled_lines([{"items": [curve]}]) == ([], [])


def test_find_cell() -> None:
    (table,) = find_tables(*grid(3, 2))
    found = find_cell([table], 30, 50)
    assert found is not None
    assert (found[0], found[1].row, found[1].column) == (0, 3, 2)
    assert find_cell([table], 41, 50) is None
    assert find_cell([], 1, 1) is None


def test_a_page_with_too_many_lines_has_no_tables() -> None:
    across, down = grid(MAX_LINES, 2)
    assert find_tables(across, down) == []
    assert find_tables(across[:100], down) != []
