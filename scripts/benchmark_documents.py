"""Run the whole pipeline on synthetic documents and print quality metrics.

    uv run python scripts/benchmark_documents.py [--mode blackout] [--errors]
        [--write DIR] [--allow-degraded] [corpus files...]

The documents (DOCX, XLSX, PDF, CSV per language group) are built in memory from the
text corpus; ``--write`` also saves them, with their anonymized versions, for a look.
Runs with networking blocked. ``--errors`` prints missed values and changed places with
their text: the corpus is synthetic, so that is safe here. Never use it on real data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.offline import block_network  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--mode", choices=["placeholder", "blackout"], default="placeholder")
    parser.add_argument("--errors", action="store_true", help="print misses and changes")
    parser.add_argument("--write", type=Path, help="save the documents to this folder")
    parser.add_argument("--allow-degraded", action="store_true")
    args = parser.parse_args()

    block_network()
    from engine.config import EngineSettings
    from engine.core.anonymization.models import AnonymizationMode
    from engine.core.detection.analyzer import Analyzer
    from engine.core.pipeline.documents import export_document, load_document
    from engine.evaluation.corpus import load_corpus
    from engine.evaluation.document_benchmark import evaluate_documents, format_document_table
    from engine.evaluation.document_corpus import build_cases
    from engine.parsers.base import SourceFile

    files = args.files or sorted((ROOT / "tests" / "fixtures" / "corpus").glob("*.yaml"))
    cases = build_cases(load_corpus(files))
    analyzer = Analyzer(EngineSettings(allow_degraded=args.allow_degraded))
    mode = AnonymizationMode(args.mode)
    results = evaluate_documents(analyzer, cases, mode)
    print(f"documents: {len(cases)}, mode: {mode.value}, models: {analyzer.models}")
    if analyzer.warnings:
        print("warnings:", [w.code for w in analyzer.warnings])
    print()
    print(format_document_table(results))

    if args.errors:
        print("\nerrors:")
        for result in results:
            case = result.case
            for gold, in_place, _ in result.removal:
                if not in_place:
                    print(
                        f"  {case.id:11} missed  {gold.place:16} {gold.entity_type:14} "
                        f"{gold.text!r}"
                    )
            for value in result.replaced_left:
                print(f"  {case.id:11} left    {value!r}")
            for value in result.extras:
                print(f"  {case.id:11} extra   {value!r}")
            for key in result.text_changed:
                print(f"  {case.id:11} text    {key}")
            for key in result.structure_changed:
                print(f"  {case.id:11} struct  {key}")
            if not result.verified:
                print(f"  {case.id:11} verification failed")

    if args.write:
        args.write.mkdir(parents=True, exist_ok=True)
        for case in cases:
            (args.write / case.name).write_bytes(case.data)
            loaded = load_document(SourceFile(case.name, case.data))
            outcome = export_document(loaded, analyzer.analyze(loaded.document), mode=mode)
            stem, suffix = case.name.rsplit(".", 1)
            (args.write / f"{stem}.anonymized.{suffix}").write_bytes(outcome.data)
        print(f"\ndocuments written to {args.write}")


if __name__ == "__main__":
    main()
