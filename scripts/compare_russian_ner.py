"""Compare Russian NER candidates inside the engine (Phase 4, step 2).

    uv run python scripts/compare_russian_ner.py CANDIDATE [--factrueval DIR] [--count N]

Candidates, each in place of the Russian spaCy pipeline, everything else unchanged
(propagation, name filters, the other recognizers):

* ``spacy-md``: ``ru_core_news_md`` (the engine's model so far);
* ``spacy-lg``: ``ru_core_news_lg``;
* ``slovnet``: Slovnet NER (``slovnet_ner_news_v1.tar`` and Navec
  ``navec_news_v1_1B_250K_300d_100q.tar`` in ``--slovnet-dir``; ``slovnet`` and
  ``navec`` installed);
* ``xlmr``: the installed XLM-R KazNERD model run on Russian text;
* ``xlmr+spacy-md``: both, the union of their names.

Scores ``PERSON`` on FactRuEval-2016 (devset and testset, if ``--factrueval`` is given),
the generated documents (Russian and mixed, both splits) and the hand-written corpus
(Russian and mixed). Prints one JSON line. Run once per candidate: the peak memory is the
process's. Networking is blocked; no document text is printed.
"""

from __future__ import annotations

import argparse
import importlib
import json
import resource
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.offline import block_network  # noqa: E402

CANDIDATES = ("spacy-md", "spacy-lg", "slovnet", "xlmr", "xlmr+spacy-md")


def slovnet_recognizer(folder: Path) -> Any:
    from presidio_analyzer import AnalysisExplanation, LocalRecognizer, RecognizerResult

    from engine.core.detection.entity_types import MODEL_ORGANIZATION, PERSON
    from engine.core.detection.models import DetectionMethod
    from engine.recognizers.base import DETECTION_METHOD_KEY
    from engine.recognizers.ner.spacy_ner import refine_span

    # Optional, untyped packages: only this candidate needs them.
    navec_class: Any = importlib.import_module("navec").Navec
    ner_class: Any = importlib.import_module("slovnet").NER
    labels = {"PER": PERSON, "ORG": MODEL_ORGANIZATION}
    name = "slovnet:ner_news_v1"

    class SlovnetRecognizer(LocalRecognizer):
        def __init__(self) -> None:
            navec = navec_class.load(str(folder / "navec_news_v1_1B_250K_300d_100q.tar"))
            self.ner = ner_class.load(str(folder / "slovnet_ner_news_v1.tar"))
            self.ner.navec(navec)
            super().__init__(
                supported_entities=list(labels.values()),
                supported_language="ru",
                name=name,
            )

        def load(self) -> None:
            pass

        def analyze(self, text: str, entities: Any, nlp_artifacts: Any = None) -> list[Any]:
            results = []
            for span in self.ner(text).spans:
                entity_type = labels.get(span.type)
                if entity_type is None or (entities and entity_type not in entities):
                    continue
                for start, end in refine_span(entity_type, text, span.start, span.stop):
                    results.append(
                        RecognizerResult(
                            entity_type, start, end, 0.85,
                            AnalysisExplanation(name, 0.85, textual_explanation="slovnet"),
                            {
                                RecognizerResult.RECOGNIZER_NAME_KEY: name,
                                RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                                DETECTION_METHOD_KEY: DetectionMethod.NER.value,
                            },
                        )
                    )  # fmt: skip
            return results

    return SlovnetRecognizer()


def build_analyzer(candidate: str, slovnet_dir: Path) -> Any:
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.core.document_ir.models import Language

    if candidate == "xlmr":
        return Analyzer(EngineSettings())  # the engine's default since ADR 0014
    kazakh_only = frozenset({Language.KK})
    defaults = EngineSettings().spacy_models
    if candidate == "spacy-md":
        return Analyzer(EngineSettings(xlmr_languages=kazakh_only))
    if candidate == "spacy-lg":
        models = {**defaults, Language.RU: "ru_core_news_lg"}
        return Analyzer(EngineSettings(xlmr_languages=kazakh_only, spacy_models=models))
    if candidate == "slovnet":
        without_ru = {lang: model for lang, model in defaults.items() if lang is not Language.RU}
        analyzer = Analyzer(EngineSettings(xlmr_languages=kazakh_only, spacy_models=without_ru))
        analyzer.engine.registry.add_recognizer(slovnet_recognizer(slovnet_dir))
        return analyzer
    # xlmr+spacy-md: spaCy's Russian names, and XLM-R's added to them.
    from engine.recognizers.kazakh.xlmr_ner import KazakhNerRecognizer

    analyzer = Analyzer(EngineSettings(xlmr_languages=kazakh_only))
    analyzer.engine.registry.add_recognizer(KazakhNerRecognizer(supported_language="ru"))
    return analyzer


def scores(analyzer: Any, samples: list[Any]) -> dict[str, float | int]:
    from engine.evaluation.corpus import evaluate

    started = time.perf_counter()
    counts = evaluate(analyzer, samples).total(entity_type="PERSON")
    elapsed = time.perf_counter() - started
    return {
        "gold": counts.gold,
        "P": round(counts.precision, 4),
        "R": round(counts.recall, 4),
        "F1": round(counts.f1, 4),
        "P~": round(counts.overlap_precision, 4),
        "R~": round(counts.overlap_recall, 4),
        "cover": round(counts.coverage, 4),
        "ms": round(1000 * elapsed / max(1, len(samples))),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("candidate", choices=CANDIDATES)
    parser.add_argument("--factrueval", type=Path, default=None)
    parser.add_argument("--slovnet-dir", type=Path, default=Path.home() / "Code/datasets/models")
    parser.add_argument("--count", type=int, default=25)
    args = parser.parse_args()

    block_network()
    from engine.evaluation.corpus import load_corpus
    from engine.evaluation.factrueval import read_folder
    from engine.evaluation.generator import generate

    sets: dict[str, list[Any]] = {}
    if args.factrueval:
        sets["factru-dev"] = read_folder(args.factrueval / "devset")
        sets["factru-test"] = read_folder(args.factrueval / "testset")
    for split in ("dev", "held-out"):
        for lang in ("ru", "mixed"):
            sets[f"gen-{split}-{lang}"] = generate(split, count=args.count, langs=(lang,))
    corpus = ROOT / "tests" / "fixtures" / "corpus"
    sets["corpus-ru+mixed"] = load_corpus([corpus / "ru.yaml", corpus / "mixed.yaml"])

    started = time.perf_counter()
    analyzer = build_analyzer(args.candidate, args.slovnet_dir)
    load_seconds = round(time.perf_counter() - started, 1)
    result: dict[str, Any] = {"candidate": args.candidate, "load_s": load_seconds}
    for name, samples in sets.items():
        result[name] = scores(analyzer, samples)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["peak_rss_mb"] = round(peak / (1 << 20) if sys.platform == "darwin" else peak / 1024)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
