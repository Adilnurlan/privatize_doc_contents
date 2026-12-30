"""Quality gates on the synthetic corpus (CLAUDE.md §13).

* Deterministic identifiers: 99 %+ exact precision and recall (the stated target). Rule
  categories (addresses, organizations by legal form) are held to the same gate.
* Negative samples: no detections at all.
* Names (English, Russian): regression floors, set below the current scores. The corpus is
  small and was written alongside the heuristics, so these numbers are optimistic; they
  guard against regressions, they do not prove the 95 % NER target.
* Kazakh and Russian names with the real XLM-R model; that gate is skipped when it is not
  installed. The other gates use a fake Kazakh model, so Russian runs on spaCy there.
"""

from pathlib import Path

import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.evaluation.corpus import BenchmarkResult, evaluate, load_corpus
from engine.models.registry import KAZAKH_NER, ModelNotInstalledError, models_dir, verify_model_dir
from engine.parsers.base import SourceFile
from engine.parsers.text import TextParser

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
DETERMINISTIC = (
    "KZ_IIN",
    "KZ_BIN",
    "KZ_IBAN",
    "PAYMENT_CARD",
    "PHONE_NUMBER",
    "EMAIL_ADDRESS",
    "IP_ADDRESS",
    "DATE_OF_BIRTH",
    "ADDRESS",
    "ORGANIZATION",
    "KZ_ID_CARD",
    "KZ_PASSPORT",
    "RU_PASSPORT",
    "RU_INN",
    "RU_SNILS",
    "RU_OGRN",
    "RU_BANK_ACCOUNT",
    "VEHICLE_PLATE",
    "VIN",
    "VEHICLE_CERTIFICATE",
)
SAMPLES = load_corpus(CORPUS.glob("*.yaml"))


def test_corpus_is_well_formed() -> None:
    ids = [s.id for s in SAMPLES]
    assert len(ids) == len(set(ids))
    assert {s.lang for s in SAMPLES} == {"en", "ru", "kk", "mixed"}
    assert sum(len(s.gold) for s in SAMPLES) >= 100


@pytest.fixture(scope="module")
def result(analyzer: Analyzer) -> BenchmarkResult:
    return evaluate(analyzer, SAMPLES)


@pytest.mark.models
@pytest.mark.parametrize("entity_type", DETERMINISTIC)
def test_deterministic_identifiers(result: BenchmarkResult, entity_type: str) -> None:
    counts = result.total(entity_type=entity_type)
    assert counts.gold > 0
    assert counts.precision >= 0.99, counts
    assert counts.recall >= 0.99, counts


@pytest.mark.models
def test_negative_samples_have_no_detections(analyzer: Analyzer) -> None:
    negatives = [s for s in SAMPLES if s.id.startswith("neg-")]
    assert negatives
    assert evaluate(analyzer, negatives).total().predicted == 0


@pytest.mark.models
@pytest.mark.parametrize("lang", ["en", "ru"])
def test_person_regression_floor(result: BenchmarkResult, lang: str) -> None:
    counts = result.total(lang=lang, entity_type="PERSON")
    assert counts.precision >= 0.9, counts
    assert counts.recall >= 0.9, counts
    assert counts.coverage >= 0.95, counts


@pytest.fixture(scope="module")
def real_analyzer() -> Analyzer:
    try:
        verify_model_dir(models_dir() / KAZAKH_NER.directory)
    except ModelNotInstalledError:
        pytest.skip("XLM-R NER model not installed (scripts/export_kazakh_ner.py)")
    return Analyzer(EngineSettings())


@pytest.mark.models
@pytest.mark.parametrize("langs", [("kk", "mixed"), ("ru",)])
def test_person_with_real_model(real_analyzer: Analyzer, langs: tuple[str, ...]) -> None:
    """XLM-R finds Kazakh and Russian names (ADR 0003, 0014)."""
    assert real_analyzer.models["ru"].startswith(KAZAKH_NER.source_repo)
    counts = evaluate(real_analyzer, [s for s in SAMPLES if s.lang in langs]).total(
        entity_type="PERSON"
    )
    # Same regression floor as en/ru. Measured: 100 % P/R on kk + mixed (2026-12-22) and
    # on ru (2026-12-23).
    assert counts.precision >= 0.9, counts
    assert counts.recall >= 0.9, counts
    assert counts.coverage >= 0.95, counts


@pytest.mark.models
def test_the_numero_sign_misread_by_ocr_is_no_name(real_analyzer: Analyzer) -> None:
    """Hidden on one line of a scan and left on another ("Договор Мо 45"), it made the
    export refuse the whole scan (BUG-010)."""
    text = "Удостоверение личности Мо 012345678."
    document = TextParser().parse(SourceFile("a.txt", text.encode())).document
    found = [(e.entity_type, e.original_text) for e in real_analyzer.analyze(document).entities]
    assert found == [("KZ_ID_CARD", "012345678")]
