"""Quality gates on the synthetic documents (Phase 2, step 6; CLAUDE.md §13).

* Every document passes export verification, and every replaced value is gone from the
  whole file (target: 100 % removal of approved detections).
* Deterministic identifiers: 99 %+ removed, per format.
* Names (English, Russian): a regression floor, as for the text corpus. Kazakh names
  need the real XLM-R model; that gate is skipped when it is not installed.
* Text and structure outside the replacements are kept.

The documents are built from the text corpus, which was written alongside the
heuristics: these gates guard against regressions, they do not prove the targets.
"""

from collections import Counter
from pathlib import Path

import pytest

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import load_document
from engine.evaluation.corpus import load_corpus
from engine.evaluation.document_benchmark import (
    CaseResult,
    _pdf_words_kept,
    _structure,
    contains,
    evaluate_documents,
)
from engine.evaluation.document_corpus import TRAPS, DocumentCase, all_text, build_cases
from engine.models.registry import KAZAKH_NER, ModelNotInstalledError, models_dir, verify_model_dir
from engine.parsers.base import SourceFile

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
CASES = build_cases(load_corpus(CORPUS.glob("*.yaml")))
DETERMINISTIC = (
    "KZ_IIN",
    "KZ_BIN",
    "KZ_IBAN",
    "PAYMENT_CARD",
    "PHONE_NUMBER",
    "EMAIL_ADDRESS",
    "IP_ADDRESS",
    "DATE_OF_BIRTH",
)


def removed(results: list[CaseResult], **match: object) -> tuple[int, int]:
    rows = [
        in_place
        for result in results
        for gold, in_place, _ in result.removal
        if all(getattr(gold, k) in v for k, v in match.items())  # type: ignore[operator]
    ]
    return sum(rows), len(rows)


# --- the corpus itself ---------------------------------------------------------------


def test_every_format_and_language_has_a_document() -> None:
    assert Counter(c.format for c in CASES) == {
        DocumentFormat.DOCX: 4,
        DocumentFormat.XLSX: 4,
        DocumentFormat.PDF: 4,
        DocumentFormat.CSV: 4,
    }
    assert {c.lang for c in CASES} == {"en", "ru", "kk", "mixed"}


def test_every_trap_holds_gold_values() -> None:
    places = Counter(g.place for c in CASES for g in c.gold)
    for trap in TRAPS:
        assert places[trap] >= 3, trap


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_gold_values_are_where_the_corpus_says(case: DocumentCase) -> None:
    everything = all_text(case.format, case.data)
    for gold in case.gold:
        assert contains(case.place_text(gold.place), gold.text), (gold.place, gold.text)
        assert contains(everything, gold.text), gold.text


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_documents_load_without_blocking_warnings(case: DocumentCase) -> None:
    loaded = load_document(SourceFile(case.name, case.data))
    assert loaded.document.format is case.format
    assert not [w.code for w in loaded.warnings if w.blocking]


def test_preservation_checks_notice_changes() -> None:
    """Negative controls: a word removed from a PDF page and a run made bold in a DOCX
    are reported, so 100 % kept means something."""
    import io

    import docx
    import pymupdf

    pdf = next(c for c in CASES if c.id == "pdf-en")
    document = pymupdf.open(stream=pdf.data, filetype="pdf")
    page = document[0]
    word = page.get_text("words")[0]
    page.add_redact_annot(pymupdf.Rect(word[:4]))
    page.apply_redactions()
    result = CaseResult(pdf)
    _pdf_words_kept(result, pdf.data, document.tobytes(), replaced=[])
    assert result.text_changed == ["page 1"]

    word_case = next(c for c in CASES if c.id == "docx-en")
    edited = docx.Document(io.BytesIO(word_case.data))
    run = next(r for p in edited.paragraphs for r in p.runs if not r.bold)
    run.bold = True
    buffer = io.BytesIO()
    edited.save(buffer)
    result = CaseResult(word_case)
    _structure(result, DocumentFormat.DOCX, word_case.data, buffer.getvalue())
    assert len(result.structure_changed) == 1


# --- with models ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def results(analyzer: Analyzer) -> list[CaseResult]:
    return evaluate_documents(analyzer, CASES)


@pytest.mark.models
def test_every_document_is_exported_and_verified(results: list[CaseResult]) -> None:
    assert [(r.case.id, r.error) for r in results if r.error] == []
    assert [r.case.id for r in results if not r.verified] == []


@pytest.mark.models
def test_replaced_values_are_gone_from_the_whole_file(results: list[CaseResult]) -> None:
    assert sum(r.replaced for r in results) > 0
    assert [(r.case.id, len(r.replaced_left)) for r in results if r.replaced_left] == []


@pytest.mark.models
@pytest.mark.parametrize("document_format", ["docx", "xlsx", "pdf", "csv"])
def test_deterministic_identifiers_are_removed(
    results: list[CaseResult], document_format: str
) -> None:
    chosen = [r for r in results if r.case.format.value == document_format]
    done, total = removed(chosen, entity_type=DETERMINISTIC)
    assert total > 0
    assert done / total >= 0.99, (done, total)


@pytest.mark.models
@pytest.mark.parametrize("document_format", ["docx", "xlsx", "pdf", "csv"])
def test_person_regression_floor(results: list[CaseResult], document_format: str) -> None:
    chosen = [
        r for r in results if r.case.format.value == document_format and r.case.lang in ("en", "ru")
    ]
    done, total = removed(chosen, entity_type=("PERSON",))
    assert total > 0
    assert done / total >= 0.9, (done, total)


@pytest.mark.models
def test_traps_regression_floor(results: list[CaseResult]) -> None:
    chosen = [r for r in results if r.case.lang in ("en", "ru")]
    for trap in TRAPS:
        done, total = removed(chosen, place=(trap,))
        assert total == 0 or done / total >= 0.9, (trap, done, total)


@pytest.mark.models
def test_few_false_positives(results: list[CaseResult]) -> None:
    extras = sum(len(r.extras) for r in results)
    assert extras <= 0.05 * sum(r.replaced for r in results), extras


@pytest.mark.models
def test_text_and_structure_are_kept(results: list[CaseResult]) -> None:
    assert [(r.case.id, r.text_changed) for r in results if r.text_changed] == []
    assert [(r.case.id, r.structure_changed) for r in results if r.structure_changed] == []
    assert sum(r.text_total for r in results) > 0
    assert sum(r.structure_total for r in results) > 0


@pytest.mark.models
def test_blackout_mode_is_verified(analyzer: Analyzer) -> None:
    chosen = [c for c in CASES if c.lang in ("ru", "mixed")]
    results = evaluate_documents(analyzer, chosen, AnonymizationMode.BLACKOUT)
    assert all(r.verified and not r.replaced_left for r in results)
    # The only structure change: blackout cannot be written in cp1251, so that CSV is
    # rewritten as UTF-8 with a BOM, with a warning.
    changed = {(r.case.id, key) for r in results for key in r.structure_changed}
    assert changed == {("csv-ru", "bom"), ("csv-ru", "utf-8")}
    assert "csv_encoding_changed" in next(r for r in results if r.case.id == "csv-ru").warnings


@pytest.mark.models
def test_kazakh_names_with_real_model() -> None:
    try:
        verify_model_dir(models_dir() / KAZAKH_NER.directory)
    except ModelNotInstalledError:
        pytest.skip("Kazakh NER model not installed (scripts/export_kazakh_ner.py)")
    chosen = [c for c in CASES if c.lang in ("kk", "mixed")]
    results = evaluate_documents(Analyzer(EngineSettings()), chosen)
    done, total = removed(results, entity_type=("PERSON",))
    assert done / total >= 0.9, (done, total)
