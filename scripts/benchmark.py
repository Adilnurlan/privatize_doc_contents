"""Run the analyzer on the synthetic corpus and print quality metrics.

    uv run python scripts/benchmark.py [--errors] [--allow-degraded] [corpus files...]
    uv run python scripts/benchmark.py --generated dev [--count N] [--seed S] [--errors]
    uv run python scripts/benchmark.py --generated held-out [--count N] [--seed S]

Runs with networking blocked. ``--errors`` also prints missed and extra detections with
their text: the corpus is synthetic, so that is safe here. Never use it on real data.

``--generated`` scores documents from :mod:`engine.evaluation.generator` instead of the
corpus files; with ``--placeholders`` it also scores whether the names of one person share
a placeholder (:mod:`engine.evaluation.consistency`). The held-out split is only scored:
its errors are not printed, so that rules are not tuned to it.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.offline import block_network  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--errors", action="store_true", help="print misses and extras")
    parser.add_argument("--allow-degraded", action="store_true")
    parser.add_argument("--generated", choices=("dev", "held-out"), default=None)
    parser.add_argument("--count", type=int, default=10, help="samples per language and kind")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--placeholders", action="store_true", help="placeholder consistency")
    args = parser.parse_args()
    if args.generated == "held-out" and args.errors:
        parser.error("the held-out split is only scored: --errors is for dev")
    if args.generated and args.files:
        parser.error("--generated and corpus files are exclusive")
    if args.placeholders and not args.generated:
        parser.error("--placeholders needs --generated: only generated names know their person")

    block_network()
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.evaluation.corpus import evaluate, format_table, load_corpus
    from engine.evaluation.generator import generate

    if args.generated:
        samples = generate(args.generated, count=args.count, seed=args.seed)
    else:
        files = args.files or sorted((ROOT / "tests" / "fixtures" / "corpus").glob("*.yaml"))
        samples = load_corpus(files)
    analyzer = Analyzer(EngineSettings(allow_degraded=args.allow_degraded))
    started = time.perf_counter()
    result = evaluate(analyzer, samples)
    elapsed = time.perf_counter() - started
    print(f"samples: {len(samples)}, models: {analyzer.models}")
    if analyzer.warnings:
        print("warnings:", [w.code for w in analyzer.warnings])
    print(f"analysis time: {elapsed:.2f} s ({1000 * elapsed / len(samples):.0f} ms/sample)\n")
    print(format_table(result))
    if args.errors:
        print("\nerrors:")
        for sample_id, kind, entity_type, value in sorted(result.errors):
            print(f"  {sample_id:22} {kind:7} {entity_type:14} {value!r}")
    if args.placeholders:
        from engine.evaluation.consistency import evaluate_consistency, format_consistency

        consistency = evaluate_consistency(analyzer, samples)
        print("\nplaceholders:")
        print(format_consistency(consistency))
        if args.errors:
            for sample_id, kind, names in sorted(consistency["all"].errors):
                print(f"  {sample_id:22} {kind:6} {names}")


if __name__ == "__main__":
    main()
