"""The lines of a paragraph of a PDF are one block, whatever the line spacing."""

from __future__ import annotations

import pymupdf
import pytest

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.pipeline.documents import LoadedDocument, export_document, load_document
from engine.core.pipeline.review import add_manual_entity
from engine.parsers.base import SourceFile
from tests.documents.test_pdf_tables import draw_table

FIRST = "Поставщик: ТОО «Ромашка Тест», далее Поставщик."
# Wide enough for its lines to be full where they end.
WRAPPED = (
    "Настоящий договор поставки заключён между покупателем и компанией ТОО «Ромашка "
    "Тест» в лице директора, который действует на основании устава, о нижеследующем."
)


def text_at(
    page: pymupdf.Page, top: float, html: str, *, size: float = 11, leading: float = 1.2, **css: str
) -> None:
    style = f"margin:0;font-size:{size}pt;line-height:{leading};" + ";".join(
        f"{name.replace('_', '-')}:{value}" for name, value in css.items()
    )
    page.insert_htmlbox(pymupdf.Rect(60, top, 540, 800), f"<p style='{style}'>{html}</p>")


def load(document: pymupdf.Document) -> LoadedDocument:
    return load_document(SourceFile("synthetic.pdf", bytes(document.tobytes())))


def texts(document: pymupdf.Document) -> list[str]:
    return [" ".join(b.text.split()) for b in load(document).document.blocks]


def page_text(data: bytes) -> str:
    return " ".join(" ".join(p.get_text() for p in pymupdf.open(stream=data)).split())


@pytest.fixture(scope="module")
def rules() -> Analyzer:
    """Recognizers only, no language model."""
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize("leading", [1.15, 1.5, 1.72, 2.0, 2.44])
def test_a_paragraph_is_one_block_at_any_line_spacing(leading: float, rotation: int) -> None:
    document = pymupdf.open()
    page = document.new_page()
    text_at(page, 60, WRAPPED, leading=leading)
    page.set_rotation(rotation)
    assert texts(document) == [WRAPPED]


def test_turned_text_is_read_the_same_way() -> None:
    document = pymupdf.open()
    page = document.new_page()
    html = f"<p style='margin:0;font-size:11pt;line-height:1.9'>{WRAPPED}</p>"
    page.insert_htmlbox(pymupdf.Rect(60, 60, 300, 560), html, rotate=90)
    assert texts(document) == [WRAPPED]


def test_a_heading_on_two_centred_lines_is_one_block() -> None:
    document = pymupdf.open()
    text_at(
        document.new_page(), 60, "ТОО «Ромашка<br>Тест»", size=16, leading=2.2, text_align="center"
    )
    assert texts(document) == ["ТОО «Ромашка Тест»"]


def test_what_is_not_the_next_line_stays_a_block_of_its_own() -> None:
    document = pymupdf.open()
    page = document.new_page()
    text_at(page, 60, "Короткая строка.")  # has room for the next word
    text_at(page, 80, "Другая строка, и она намного длиннее, чем предыдущая, почти во всю ширину")
    text_at(page, 130, WRAPPED)  # single-spaced: the space around it is a paragraph's
    text_at(page, 185, WRAPPED)
    text_at(page, 260, WRAPPED, size=8)  # other letters
    assert texts(document) == [
        "Короткая строка.",
        "Другая строка, и она намного длиннее, чем предыдущая, почти во всю ширину",
        WRAPPED,
        WRAPPED,
        WRAPPED,
    ]


def lines_at(*lines: tuple[float, float, str]) -> pymupdf.Document:
    """A page with each line put where it says: left, baseline, text (11 pt)."""
    document = pymupdf.open()
    page = document.new_page()
    font = pymupdf.Font("helv")
    for left, baseline, text in lines:
        writer = pymupdf.TextWriter(page.rect)
        writer.append((left, baseline), text, font=font, fontsize=11)
        writer.write_text(page)
    return document


FULL = "This line of the contract goes all the way to the right edge of the page here"


def test_an_indent_starts_a_paragraph_between_wide_lines() -> None:
    # Every line is full: only the indent says where the second paragraph starts.
    first = FULL.removesuffix(" here")  # as much shorter as the indent is wide
    lines = [(85, first), (60, FULL), (60, FULL), (85, first), (60, FULL)]
    found = texts(lines_at(*((x, 100 + 20 * n, text) for n, (x, text) in enumerate(lines))))
    assert [t.count("This") for t in found] == [3, 2]


def test_space_wider_than_the_line_spacing_parts_paragraphs() -> None:
    # Two single-spaced paragraphs, both flush left, the last line of the first one full.
    down = [100, 113, 126, 152, 165]
    found = texts(lines_at(*((60, y, f"{FULL} {y}") for y in down)))
    assert [t.count("This") for t in found] == [3, 2]


def test_short_lines_one_under_another_stay_apart() -> None:
    # A list at double spacing: none of its lines had to end where it does.
    lines = [(60, 100 + 25 * n, f"Item {n} of the list") for n in range(3)]
    found = texts(lines_at(*lines, (60, 175, FULL)))
    assert found == ["Item 0 of the list", "Item 1 of the list", "Item 2 of the list", FULL]


def test_centred_lines_of_a_heading_are_joined_though_short() -> None:
    heading = ["CONTRACT", "of sale and delivery of goods No. 5"]
    lines = [
        (300 - pymupdf.get_text_length(text, "helv", 11) / 2, 100 + 25 * n, text)
        for n, text in enumerate(heading)
    ]
    assert texts(lines_at(*lines, (60, 200, FULL))) == [" ".join(heading), FULL]


def split_over_sizes(document: pymupdf.Document) -> None:
    page = document.new_page()
    text_at(page, 60, FIRST)
    text_at(page, 200, "ТОО «Ромашка", size=18)
    text_at(page, 226, "Тест»", size=11)


def split_over_cells(document: pymupdf.Document) -> None:
    page = document.new_page()
    text_at(page, 60, FIRST)
    draw_table(page, [["Сторона", "Договор"], ["ТОО «Ромашка", "Тест»"]], top=200)


def split_over_pages(document: pymupdf.Document) -> None:
    text_at(document.new_page(), 60, f"{FIRST}<br>Оплату получает ТОО «Ромашка")
    text_at(document.new_page(), 60, "Тест» в течение пяти дней.")


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize("build", [split_over_sizes, split_over_cells, split_over_pages])
def test_a_value_over_two_blocks_leaves_the_exported_file(
    rules: Analyzer, build: object, mode: AnonymizationMode
) -> None:
    # In 0.10.1 the check found the name on two lines, nothing replaced it there, and the
    # file could not be exported.
    document = pymupdf.open()
    build(document)  # type: ignore[operator]
    loaded = load(document)
    analysis = rules.analyze(loaded.document)
    names = [e for e in analysis.entities if e.entity_type == "ORGANIZATION"]
    assert [" ".join(e.original_text.split()) for e in names] == [
        "ТОО «Ромашка Тест»",
        "ТОО «Ромашка",
        "Тест»",
    ]
    assert [e.whole_text for e in names] == [None, "ТОО «Ромашка Тест»", "ТОО «Ромашка Тест»"]
    assert len({e.suggested_replacement for e in names}) == 1  # one value, one placeholder
    result = export_document(loaded, analysis, mode)
    assert result.report.verification.passed
    assert result.data is not None
    left = page_text(result.data)
    assert "Ромашка" not in left
    assert "Тест»" not in left


def test_a_piece_that_was_not_replaced_fails_the_check(rules: Analyzer) -> None:
    document = pymupdf.open()
    split_over_cells(document)
    loaded = load(document)
    analysis = rules.analyze(loaded.document)
    analysis.entities = [e for e in analysis.entities if e.whole_text is None]
    verification = export_document(loaded, analysis).report.verification
    assert verification.residual_by_type == {"ORGANIZATION": 1}


def test_a_value_marked_by_hand_is_found_over_two_blocks(rules: Analyzer) -> None:
    document = pymupdf.open()
    split_over_cells(document)
    loaded = load(document)
    analysis = rules.analyze(loaded.document)
    analysis.entities = []
    assert add_manual_entity(loaded.document, analysis, "«Ромашка Тест»", "ORGANIZATION") == 3
    result = export_document(loaded, analysis)
    assert result.report.verification.passed
    assert result.data is not None
    assert "Ромашка" not in page_text(result.data)


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_a_name_broken_after_a_hyphen_leaves_the_exported_file(
    rules: Analyzer, mode: AnonymizationMode
) -> None:
    # In 0.10.2 it stayed in the file, and the check said nothing.
    document = pymupdf.open()
    page = document.new_page()
    text_at(page, 60, "Оплату получает ТОО «Лютик-Тест» в течение пяти дней.")
    text_at(page, 200, f"{FIRST} Акт подписало ТОО «Лютик-<br>Тест» без замечаний.")
    text_at(page, 300, f"{FIRST} Ключи хранит «Лю-<br>тик-Тест» до конца года.")
    loaded = load(document)
    analysis = rules.analyze(loaded.document)
    names = [e for e in analysis.entities if "Тест" in e.value and "Лю" in e.value]
    assert len(names) == 3
    assert len({e.suggested_replacement for e in names}) == 1
    result = export_document(loaded, analysis, mode)
    assert result.report.verification.passed
    assert result.data is not None
    left = page_text(result.data)
    assert not any(piece in left for piece in ("Лю", "тик", "Тест"))
    assert "без замечаний" in left


def test_words_that_meet_only_in_the_output_are_no_residual(rules: Analyzer) -> None:
    # What stood between two words is painted over: they are no company's name now.
    document = pymupdf.open()
    page = document.new_page()
    text_at(page, 60, "Работу выполняет Ромашка Тест, срок пять дней.")
    draw_table(
        page, [["Цветок", "Телефон", "Вид"], ["Ромашка", "+7 701 123 45 67", "Тест"]], top=200
    )
    loaded = load(document)
    analysis = rules.analyze(loaded.document)
    add_manual_entity(loaded.document, analysis, "Ромашка Тест", "ORGANIZATION")
    result = export_document(loaded, analysis, AnonymizationMode.BLACKOUT)
    assert result.report.verification.passed
    assert result.data is not None
    assert "Ромашка Тест" in page_text(result.data)
