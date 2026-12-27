"""Any text hidden by hand (OTHER), a whole clause of a contract, in every format."""

import csv
import io
from collections.abc import Callable

import docx
import pymupdf
import pytest

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import export_document, load_document
from engine.core.pipeline.review import add_manual_entity
from engine.parsers.base import SourceFile
from tests.documents.pdf_builder import everything
from tests.documents.xlsx_builder import workbook_with

IIN = "900101300126"
CLAUSE = (
    "3.2. Скидка в размере 15 % действует до конца года и предоставляется Заказчику "
    f"(ИИН {IIN}) при оплате «не позднее пяти дней» со дня выставления счёта; размер "
    "скидки стороны не раскрывают третьим лицам, кроме случаев, прямо указанных в законе."
)
BEFORE = "3.1. Цена указана в приложении."
AFTER = "3.3. Срок оплаты не продлевается."


def as_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    body = "".join(f"<p>{text}</p>" for text in (BEFORE, CLAUSE, AFTER))
    page.insert_htmlbox((60, 60, 400, 500), body)
    return bytes(document.tobytes())


def as_docx() -> bytes:
    document = docx.Document()
    document.add_paragraph(BEFORE)
    paragraph = document.add_paragraph()
    for start in range(0, len(CLAUSE), 37):  # a clause in many runs, some bold
        paragraph.add_run(CLAUSE[start : start + 37]).bold = start % 2 == 0
    document.add_paragraph(AFTER)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def as_xlsx() -> bytes:
    return workbook_with({"A1": BEFORE, "A2": CLAUSE, "A3": AFTER})


def as_csv() -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer).writerows([["пункт"], [BEFORE], [CLAUSE], [AFTER]])
    return buffer.getvalue().encode()


def as_txt() -> bytes:
    return "\n\n".join([BEFORE, CLAUSE, AFTER]).encode()


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize(
    ("name", "build"),
    [
        ("a.pdf", as_pdf),
        ("a.docx", as_docx),
        ("a.xlsx", as_xlsx),
        ("a.csv", as_csv),
        ("a.txt", as_txt),
    ],
)
def test_a_whole_clause_is_removed(
    deterministic: Analyzer, name: str, build: Callable[[], bytes], mode: AnonymizationMode
) -> None:
    loaded = load_document(SourceFile(name, build()))
    analysis = deterministic.analyze(loaded.document)
    assert any(e.entity_type == "KZ_IIN" for e in analysis.entities)
    assert add_manual_entity(loaded.document, analysis, CLAUSE, "OTHER") == 1
    outcome = export_document(loaded, analysis, mode=mode)
    assert outcome.report.verification.passed

    if loaded.document.format is DocumentFormat.PDF:
        assert "Скидка" not in everything(outcome.data)
    written = load_document(SourceFile(name, outcome.data)).document
    text = " ".join(" ".join(b.text for b in written.blocks).split())
    for piece in ("Скидка", "15 %", IIN, "пяти дней", "третьим лицам", "в законе"):
        assert piece not in text
    assert BEFORE in text
    assert AFTER in text
    mark = "[OTHER_001]" if mode is AnonymizationMode.PLACEHOLDER else "█"
    assert mark in text or loaded.document.format is DocumentFormat.PDF
    assert "KZ_IIN" not in text
