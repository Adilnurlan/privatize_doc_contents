"""Evaluate person-name detection on the FactRuEval-2016 Russian corpus.

    uv run python scripts/eval_russian_ner.py path/to/factRuEval-2016/testset [--limit N]

FactRuEval-2016 (MIT): https://github.com/dialogue-evaluation/factRuEval-2016, news and
analytical texts with three annotation layers. Not stored in this repository. ``devset``
may be looked at while rules are tuned; ``testset`` is only scored.

Gold: the ``Person`` mentions of the second layer (``*.objects``). A mention covers its
spans (``*.spans``: name, surname, patronymic, nickname) from the first to the last
character. Every document is analysed whole, as the engine analyses a text file, and
scored with :mod:`engine.evaluation.corpus` (exact, overlap, coverage) for ``PERSON``.

The format is checked, not assumed: every token (``*.tokens``) must be found at its
offset, and every span must start at its first token and end at its last, otherwise the
script stops. Runs with networking blocked; prints no
text from the documents.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.evaluation.corpus import Sample, Span  # noqa: E402
from engine.offline import block_network  # noqa: E402

PERSON_OBJECT = "Person"
# Span types inside Person mentions, counted to check how the format was read.
PERSON_PARTS: Counter[str] = Counter()


class FormatError(Exception):
    pass


def _read(path: Path) -> str:
    # newline="" keeps "\r\n" as two characters: offsets count them as the file stores them.
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return handle.read()


def _lines(path: Path) -> list[str]:
    return [line for line in _read(path).splitlines() if line.strip()]


def read_document(folder: Path, stem: str) -> Sample:
    text = _read(folder / f"{stem}.txt")
    tokens: dict[str, tuple[int, int]] = {}
    for line in _lines(folder / f"{stem}.tokens"):
        token_id, start, length, token = line.split(" ", 3)
        begin, end = int(start), int(start) + int(length)
        if text[begin:end] != token:
            raise FormatError(f"{stem}.tokens: token {token_id} is not at its offset")
        tokens[token_id] = (begin, end)
    spans: dict[str, tuple[int, int, str]] = {}
    for line in _lines(folder / f"{stem}.spans"):
        head, _, reference = line.partition("#")
        span_id, span_type, start, length, first_token, count = head.split()[:6]
        begin, end = int(start), int(start) + int(length)
        # The listed tokens; a token split later ("Жан-Мари") is not listed, so the span
        # is checked at its ends only.
        listed = reference.split()[: int(count)]
        if listed[0] != first_token or any(t not in tokens for t in listed):
            raise FormatError(f"{stem}.spans: span {span_id} lists unknown tokens")
        if (begin, end) != (tokens[listed[0]][0], tokens[listed[-1]][1]):
            raise FormatError(f"{stem}.spans: span {span_id} does not match its tokens")
        spans[span_id] = (begin, end, span_type)
    gold: set[Span] = set()
    for line in _lines(folder / f"{stem}.objects"):
        fields = line.partition("#")[0].split()
        if len(fields) < 3 or fields[1] != PERSON_OBJECT:
            continue
        parts = [spans[span_id] for span_id in fields[2:]]
        PERSON_PARTS.update(t for _, _, t in parts)
        gold.add((min(a for a, _, _ in parts), max(b for _, b, _ in parts), "PERSON"))
    return Sample(stem, "ru", "news", text, tuple(sorted(gold)))


def read_folder(folder: Path) -> list[Sample]:
    stems = sorted(path.stem for path in folder.glob("*.objects"))
    if not stems:
        raise FormatError(f"no *.objects files in {folder}")
    return [read_document(folder, stem) for stem in stems]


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
