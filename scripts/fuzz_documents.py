"""Fuzz the document readers and exporters with mutated synthetic documents.

    uv run python scripts/fuzz_documents.py [--cases 200] [--start 0] [--only pdf]
        [--seconds 20] [--save DIR]

Seeds are the synthetic documents of the corpus (DOCX, XLSX, PDF, CSV) and an invented
PNG and JPEG; each case is one reproducible mutation (``engine/evaluation/fuzz.py``).
A case passes when the document is read or refused with a document error, no value of
the seed reaches the log or an error message, and it ends within ``--seconds``.
``--save`` writes the failing inputs there (they hold invented values only). Runs with
networking blocked. Exit code 1 when a case failed.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.offline import block_network  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=200, help="cases per seed")
    parser.add_argument("--start", type=int, default=0, help="first case number")
    parser.add_argument("--only", help="seeds whose name contains this")
    parser.add_argument("--seconds", type=float, default=20.0, help="limit per case")
    parser.add_argument("--save", type=Path, help="write failing inputs here")
    args = parser.parse_args()

    block_network()
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.core.pipeline.probe import ProbeLimits
    from engine.evaluation.corpus import load_corpus
    from engine.evaluation.document_corpus import build_cases
    from engine.evaluation.fuzz import code_seeds, image_seeds, run_case, seeds_of

    cases = build_cases(
        load_corpus(sorted((ROOT / "tests" / "fixtures" / "corpus").glob("*.yaml")))
    )
    seeds = [
        s
        for s in (*seeds_of(cases), *image_seeds(), *code_seeds())
        if not args.only or args.only in s.name
    ]
    # Deterministic recognizers only: the models add time, not reading paths.
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()))
    limits = ProbeLimits(seconds=args.seconds, memory_mb=2048)
    failed = 0
    for seed in seeds:
        outcomes: Counter[str] = Counter()
        slowest = 0.0
        for case in range(args.start, args.start + args.cases):
            result = run_case(seed, case, analyzer, limits, args.seconds)
            outcomes[result.outcome] += 1
            slowest = max(slowest, result.seconds)
            if result.outcome == "failed":
                failed += 1
                print(f"FAILED {seed.name} case {case}: {result.detail}")
                if args.save is not None:
                    args.save.mkdir(parents=True, exist_ok=True)
                    (args.save / f"{case}-{seed.name}").write_bytes(result.data)
        print(f"{seed.name}: {dict(outcomes)}, slowest {slowest:.2f} s")
    print(f"failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
