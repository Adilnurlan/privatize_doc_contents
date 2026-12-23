"""Evaluate person-name detection on the FactRuEval-2016 Russian corpus.

    uv run python scripts/eval_russian_ner.py path/to/factRuEval-2016/testset [--limit N]

FactRuEval-2016 (MIT): https://github.com/dialogue-evaluation/factRuEval-2016, news and
analytical texts with three annotation layers. Not stored in this repository. ``devset``
may be looked at while rules are tuned; ``testset`` is only scored.

Gold and the format check: :mod:`engine.evaluation.factrueval`. Every document is
analysed whole, as the engine analyses a text file, and scored with
:mod:`engine.evaluation.corpus` (exact, overlap, coverage) for ``PERSON``. Runs with
networking blocked; prints no text from the documents.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.evaluation.factrueval import PERSON_PARTS, read_folder  # noqa: E402
from engine.offline import block_network  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, help="factRuEval-2016/testset or devset")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    block_network()
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.evaluation.corpus import evaluate

    samples = read_folder(args.folder)[: args.limit]
    analyzer = Analyzer(EngineSettings())
    started = time.perf_counter()
    result = evaluate(analyzer, samples)
    elapsed = time.perf_counter() - started

    counts = result.total(entity_type="PERSON")
    characters = sum(len(s.text) for s in samples)
    print(f"documents: {len(samples)}, {characters} characters, models: {analyzer.models}")
    print(f"analysis time: {elapsed:.1f} s ({1000 * elapsed / max(1, len(samples)):.0f} ms/doc)")
    print(f"PERSON gold: {counts.gold}, predicted: {counts.predicted}")
    print(f"  parts of the gold mentions: {dict(PERSON_PARTS.most_common())}")
    print(f"  exact    P {counts.precision:7.2%}  R {counts.recall:7.2%}  F1 {counts.f1:7.2%}")
    print(f"  overlap  P {counts.overlap_precision:7.2%}  R {counts.overlap_recall:7.2%}")
    print(f"  coverage of gold characters by any detection: {counts.coverage:7.2%}")


if __name__ == "__main__":
    main()
