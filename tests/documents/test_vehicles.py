"""Numbers of vehicles in every format: found, removed, and gone from the file (ADR 0038).
All values are invented."""

import csv
import io
from collections.abc import Callable

import docx
import openpyxl
import pymupdf
import pytest

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import export_document, load_document
from engine.parsers.base import SourceFile
from tests.documents.pdf_builder import everything
from tests.documents.test_pdf_tables import draw_table

VIN = "XTA7K3MD5F0482913"
LINES = (
    f"Автомобиль Toyota Camry, 2015 г., госномер 482 KB 02, VIN {VIN}.",
    "Техпаспорт серия TK № 04827165 от 12.05.2020, пробег 150 000 км.",
    "На стоянке: 482КВ02 (кириллицей), документ TK04827165 в папке.",
    "Оплачено 100 USD 15 раз, вес 150 KG 10 мест.",
)
ROWS = (("Марка", "Гос. номер", "VIN", "Техпаспорт"), ("Lada", "48 KTA 06", VIN, "99 12 345678"))
GONE = ("482 KB 02", "482КВ02", VIN, "04827165", "48 KTA 06", "345678")
KEPT = ("Toyota Camry", "2015", "12.05.2020", "100 USD 15", "150 KG 10", "Lada")


def as_docx() -> bytes:
    document = docx.Document()
    for line in LINES:
        paragraph = document.add_paragraph()
        for start in range(0, len(line), 7):  # numbers cut over runs
            paragraph.add_run(line[start : start + 7]).bold = start % 2 == 0
    table = document.add_table(rows=0, cols=4)
    for row in ROWS:
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def as_xlsx() -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in ROWS:
        sheet.append(row)
    for line in LINES:
        sheet.append([line])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def as_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    body = "".join(f"<p>{line}</p>" for line in LINES)
    page.insert_htmlbox((60, 60, 240, 500), body)  # narrow: lines break inside numbers
    draw_table(page, [list(row) for row in ROWS], top=540, width=125)
    return bytes(document.tobytes())


def as_csv() -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerows((*ROWS, *((line, "", "", "") for line in LINES)))
    return buffer.getvalue().encode()


def as_txt() -> bytes:
    return "\n\n".join(
        (*LINES, *("\n".join(f"{a}: {b}" for a, b in zip(*ROWS, strict=True)),))
    ).encode()


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize(
    ("name", "make"),
    [
        ("a.docx", as_docx),
        ("a.xlsx", as_xlsx),
        ("a.pdf", as_pdf),
        ("a.csv", as_csv),
        ("a.txt", as_txt),
    ],
)
def test_numbers_are_removed(
    deterministic: Analyzer, name: str, make: Callable[[], bytes], mode: AnonymizationMode
) -> None:
    source = SourceFile(name=name, data=make())
    loaded = load_document(source)
    analysis = deterministic.analyze(loaded.document)
    outcome = export_document(loaded, analysis, mode=mode)
    assert outcome.report.verification.passed, outcome.report.verification
    assert outcome.data is not None
    again = load_document(SourceFile(name=name, data=outcome.data)).document
    text = " ".join("\n".join(b.text for b in again.blocks).split())
    for value in GONE:
        assert value not in text, value
    for value in KEPT:
        assert value in text, value
    if loaded.document.format is DocumentFormat.PDF:
        raw = everything(outcome.data)
        assert not any(value in raw for value in GONE)
