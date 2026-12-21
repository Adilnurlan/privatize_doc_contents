"""Run the analyzer on the synthetic corpus and print quality metrics.

    uv run python scripts/benchmark.py [--errors] [--allow-degraded] [corpus files...]

Runs with networking blocked. ``--errors`` also prints missed and extra detections with
their text: the corpus is synthetic, so that is safe here. Never use it on real data.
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
    args = parser.parse_args()

    block_network()
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.evaluation.corpus import evaluate, format_table, load_corpus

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


if __name__ == "__main__":
    main()
