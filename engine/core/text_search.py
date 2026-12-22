"""Find many values in a text at word boundaries, in time linear in the text.

Compiling one regular expression per value and scanning the whole text with each is
quadratic: a 5,000-row table has 15,000 values. :class:`WordIndex` indexes the text's
words once; a value can only occur where its first word occurs as a whole word, so only
those positions are checked.

Semantics are exactly those of ``(?<![^\\W_])VALUE(?![^\\W_])``, case-sensitive or not:
the first word of the value must be a complete word of the text (the value's own
characters around it are either word boundaries or non-word characters that must match
too). A word is letters and digits; unlike regex ``\\w``, an underscore separates words,
as in file names ("Иванов_договор.docx") and identifiers.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator, Sequence

import regex

__all__ = ["NOT_AFTER_WORD", "NOT_BEFORE_WORD", "BlockIndex", "WordIndex"]

_WORD = regex.compile(r"[^\W_]+")
_WORD_CHAR = regex.compile(r"[^\W_]")
# Lookarounds for "at a word boundary", for patterns built elsewhere.
NOT_AFTER_WORD = r"(?<![^\W_])"
NOT_BEFORE_WORD = r"(?![^\W_])"


class WordIndex:
    def __init__(self, text: str) -> None:
        self.text = text
        self._exact: dict[str, list[int]] = {}
        self._folded: dict[str, list[int]] = {}
        for match in _WORD.finditer(text):
            word = match.group()
            self._exact.setdefault(word, []).append(match.start())
            self._folded.setdefault(word.lower(), []).append(match.start())

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int]]:
        """Spans where ``value`` occurs at word boundaries."""
        first = _WORD.search(value)
        if first is None or (ignore_case and len(value.lower()) != len(value)):
            yield from _regex_find(self.text, value, ignore_case)
            return
        lead = first.start()
        if ignore_case:
            starts = self._folded.get(first.group().lower(), ())
            wanted = value.lower()
        else:
            starts = self._exact.get(first.group(), ())
            wanted = value
        text, size = self.text, len(value)
        for word_start in starts:
            start = word_start - lead
            end = start + size
            if start < 0 or end > len(text):
                continue
            candidate = text[start:end]
            if (candidate.lower() if ignore_case else candidate) != wanted:
                continue
            # Before: a looked-up word start is a boundary already; a value that begins
            # with non-word characters ("+7 ...") needs a non-word character before it.
            if lead and start > 0 and _WORD_CHAR.match(text, start - 1):
                continue
            if end < len(text) and _WORD_CHAR.match(text, end):
                continue
            yield start, end

    def contains(self, value: str, ignore_case: bool = False) -> bool:
        return next(self.find(value, ignore_case), None) is not None


def _regex_find(text: str, value: str, ignore_case: bool) -> Iterator[tuple[int, int]]:
    flags = regex.IGNORECASE if ignore_case else 0
    pattern = regex.compile(rf"{NOT_AFTER_WORD}{regex.escape(value)}{NOT_BEFORE_WORD}", flags)
    for match in pattern.finditer(text):
        yield match.span()


class BlockIndex:
    """A :class:`WordIndex` over many blocks at once; matches never cross blocks."""

    SEPARATOR = "\n"

    def __init__(self, texts: Sequence[str]) -> None:
        self.starts: list[int] = []
        position = 0
        for text in texts:
            self.starts.append(position)
            position += len(text) + len(self.SEPARATOR)
        self.lengths = [len(t) for t in texts]
        self.index = WordIndex(self.SEPARATOR.join(texts))

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int, int]]:
        """``(block number, start, end)`` of every occurrence, block-relative."""
        for start, end in self.index.find(value, ignore_case):
            block = bisect_right(self.starts, start) - 1
            offset = self.starts[block]
            if end - offset <= self.lengths[block]:
                yield block, start - offset, end - offset
