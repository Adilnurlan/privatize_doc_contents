"""Numbers of ID cards in every format: found, removed, and gone from the file; and other
numbers next to a card's title do not stop the export (ADR 0040). All values are invented."""

import csv
import io
from collections.abc import Callable, Sequence

import docx
import openpyxl
import pymupdf
import pytest

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.pipeline.documents import export_document, load_document
from engine.parsers.base import SourceFile
from tests.documents.test_pdf_tables import draw_table

Rows = Sequence[Sequence[str]]

LINES = (
    "Сторона предъявила удостоверение личности, выданное МВД РК 12.03.2019 г., № 034567812.",
    "Доверенное лицо (уд. личн. № 041 278 653) получает ключи.",
    "Клиент: удост-ие личности гражданина РК № 529990011, г. Алматы.",
    "№ 025556677 выдано МВД РК 05.06.2020.",
    "Заказ № 076543210 от 01.02.2026 оплачен, сумма 394 919 680 тенге.",
)
ROWS = (
    ("№ заказа", "Город", "Уд. личности, кем выдано"),
    ("064057597", "Алматы", "037778899 от 12.03.2019, МВД РК"),
)
GONE = ("034567812", "041278653", "529990011", "025556677", "037778899")
KEPT = ("076543210", "394919680", "064057597", "12.03.2019")


def as_docx(lines: Sequence[str], rows: Rows) -> bytes:
    document = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    table = document.add_table(rows=0, cols=len(rows[0]))
    for row in rows:
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def as_xlsx(lines: Sequence[str], rows: Rows) -> bytes:
    workbook = openpyxl.Workbook()
    for row in rows:
        workbook.active.append(list(row))
    sheet = workbook.create_sheet()
    for line in lines:
        sheet.append([line])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def as_pdf(lines: Sequence[str], rows: Rows) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_htmlbox((60, 60, 260, 500), "".join(f"<p>{line}</p>" for line in lines) or " ")
    draw_table(page, [list(row) for row in rows], top=540, width=160)
    return bytes(document.tobytes())


def as_csv(lines: Sequence[str], rows: Rows) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerows((*rows, *((line, *[""] * (len(rows[0]) - 1)) for line in lines)))
    return buffer.getvalue().encode()


def as_txt(lines: Sequence[str], rows: Rows) -> bytes:
    return "\n\n".join((*lines, "\n".join("  ".join(row) for row in rows))).encode()


FORMATS = [
    pytest.param("a.docx", as_docx, id="docx"),
    pytest.param("a.xlsx", as_xlsx, id="xlsx"),
    pytest.param("a.pdf", as_pdf, id="pdf"),
    pytest.param("a.csv", as_csv, id="csv"),
    pytest.param("a.txt", as_txt, id="txt"),
]
Make = Callable[[Sequence[str], Rows], bytes]


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize(("name", "make"), FORMATS)
def test_numbers_are_removed(
    deterministic: Analyzer, name: str, make: Make, mode: AnonymizationMode
) -> None:
    # A text without lines gives its order no title of its own.
    rows = [row[1:] for row in ROWS] if name == "a.txt" else ROWS
    loaded = load_document(SourceFile(name=name, data=make(LINES, rows)))
    outcome = export_document(loaded, deterministic.analyze(loaded.document), mode=mode)
    assert outcome.report.verification.passed, outcome.report.verification
    assert outcome.data is not None
    again = load_document(SourceFile(name=name, data=outcome.data)).document
    text = "".join("".join(b.text for b in again.blocks).split())
    assert not [value for value in GONE if value in text]
    missing = [value for value in KEPT if value not in text]
    assert missing == (["064057597"] if name == "a.txt" else [])


@pytest.mark.parametrize(
    "rows",
    [
        # The last title of a row, and the first number of the next one.
        (("№ заказа", "Удостоверение личности"), ("012345678", "нет")),
        (("Сумма", "Удостоверение личности"), ("123456789", "034567812")),
        (("Удостоверение личности", "123456789"),),
    ],
)
@pytest.mark.parametrize(("name", "make"), FORMATS)
def test_another_number_after_the_title_is_no_leftover(
    deterministic: Analyzer, name: str, make: Make, rows: Rows
) -> None:
    """Until 0.10.3 such an export was refused, and nothing could be done about it."""
    loaded = load_document(SourceFile(name=name, data=make((), rows)))
    analysis = deterministic.analyze(loaded.document)
    assert export_document(loaded, analysis).report.verification.passed
