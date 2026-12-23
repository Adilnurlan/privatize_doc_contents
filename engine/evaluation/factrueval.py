"""Read the FactRuEval-2016 Russian corpus (MIT, Dialogue Evaluation) as benchmark samples.

https://github.com/dialogue-evaluation/factRuEval-2016; not stored in this repository.
Gold: the ``Person`` mentions of the second layer (``*.objects``). A mention covers its
spans (``*.spans``: name, surname, patronymic, nickname) from the first to the last
character.

The format is checked, not assumed: every token (``*.tokens``) must be found at its
offset, and every span must start at its first token and end at its last, otherwise
:class:`FormatError` is raised.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from engine.evaluation.corpus import Sample, Span

__all__ = ["PERSON_PARTS", "FormatError", "read_document", "read_folder"]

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
