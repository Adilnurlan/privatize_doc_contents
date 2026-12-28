"""A short run of the document fuzzer with fixed cases (the long runs:
scripts/fuzz_documents.py). Each case must be read or refused, quickly, without a
value in the log or an error message."""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.pipeline.probe import ProbeLimits
from engine.evaluation.corpus import load_corpus
from engine.evaluation.document_corpus import build_cases
from engine.evaluation.fuzz import Seed, code_seeds, image_seeds, mutate, run_case, seeds_of

CORPUS = Path(__file__).resolve().parents[1] / "fixtures" / "corpus"
CASES_PER_SEED = 6
SEEDS = [
    s
    for s in (
        *seeds_of(build_cases(load_corpus(sorted(CORPUS.glob("*.yaml"))))),
        *image_seeds(),
        *code_seeds(),
    )
    if s.name.startswith(("docx-ru", "xlsx-kk", "pdf-mixed", "csv-en", "scan", "code"))
]


@pytest.fixture(scope="module")
def analyzer() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


def test_mutations_are_reproducible() -> None:
    seed = SEEDS[0]
    assert mutate(seed, 3) == mutate(seed, 3)
    assert mutate(seed, 3) != seed.data


@pytest.mark.parametrize("seed", SEEDS, ids=lambda s: s.name)
def test_mutated_documents_are_read_or_refused(seed: Seed, analyzer: Analyzer) -> None:
    for case in range(CASES_PER_SEED):
        result = run_case(seed, case, analyzer, ProbeLimits(seconds=30), max_seconds=60)
        assert result.outcome != "failed", f"case {case}: {result.detail}"


# Cases that failed before their fix: MuPDF's errors (RuntimeError, FzErrorFormat,
# ValueError from an outline past the last page or a document left without pages).
FOUND = [("pdf-en.pdf", 14), ("pdf-kk.pdf", 12), ("pdf-kk.pdf", 14), ("pdf-en.pdf", 78)]
FOUND += [("pdf-en.pdf", 90), ("pdf-en.pdf", 99), ("pdf-ru.pdf", 64), ("pdf-mixed.pdf", 66)]
FOUND += [("pdf-mixed.pdf", 103)]
ALL_SEEDS = {s.name: s for s in seeds_of(build_cases(load_corpus(sorted(CORPUS.glob("*.yaml")))))}


@pytest.mark.parametrize(("name", "case"), FOUND, ids=lambda x: str(x))
def test_cases_the_fuzzer_found(name: str, case: int, analyzer: Analyzer) -> None:
    result = run_case(ALL_SEEDS[name], case, analyzer, ProbeLimits(seconds=30), max_seconds=60)
    assert result.outcome != "failed", result.detail
