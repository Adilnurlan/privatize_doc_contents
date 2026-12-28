"""Find many values in a text at word boundaries, in time linear in the text.

Compiling one regular expression per value and scanning the whole text with each is
quadratic: a 5,000-row table has 15,000 values. :class:`WordIndex` indexes the text's
words once; a value can only occur where each of its words occurs as a whole word, so
only the positions of its rarest word are checked (the first word alone is not enough:
3,000 phone numbers "+7 701 …" all start with "7").

Semantics are exactly those of ``(?<![^\\W_])VALUE(?![^\\W_])``, case-sensitive or not:
the first word of the value must be a complete word of the text (the value's own
characters around it are either word boundaries or non-word characters that must match
too). A word is letters and digits; unlike regex ``\\w``, an underscore separates words,
as in file names ("Иванов_договор.docx") and identifiers.

A line may break inside a value: "ТОО «Ромашка\\nТест»" is "ТОО «Ромашка Тест»".
:class:`Unwrapped` reads a text with its single line breaks as spaces; a blank line parts
paragraphs and stays.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator, Sequence

import regex

__all__ = ["NOT_AFTER_WORD", "NOT_BEFORE_WORD", "BlockIndex", "Unwrapped", "WordIndex"]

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
        words = list(_WORD.finditer(value))
        if not words or (ignore_case and len(value.lower()) != len(value)):
            yield from _regex_find(self.text, value, ignore_case)
            return
        table = self._folded if ignore_case else self._exact
        wanted = value.lower() if ignore_case else value

        def positions(word: regex.Match[str]) -> list[int]:
            return table.get(word.group().lower() if ignore_case else word.group(), [])

        # A word of the value is a whole word of the text wherever the value occurs at
        # word boundaries: its neighbours are the value's own non-word characters or the
        # boundaries. So every occurrence is at a position of the rarest one.
        anchor = min(words, key=lambda w: len(positions(w)))
        text, size = self.text, len(value)
        for word_start in positions(anchor):
            start = word_start - anchor.start()
            end = start + size
            if start < 0 or end > len(text):
                continue
            candidate = text[start:end]
            if (candidate.lower() if ignore_case else candidate) != wanted:
                continue
            # No word character on either side, whatever the value begins or ends with.
            if start > 0 and _WORD_CHAR.match(text, start - 1):
                continue
            if end < len(text) and _WORD_CHAR.match(text, end):
                continue
            yield start, end

    def contains(self, value: str, ignore_case: bool = False) -> bool:
        return next(self.find(value, ignore_case), None) is not None


def _regex_find(text: str, value: str, ignore_case: bool) -> Iterator[tuple[int, int]]:
    flags = regex.IGNORECASE if ignore_case else 0
    pattern = regex.compile(rf"{NOT_AFTER_WORD}{regex.escape(value)}{NOT_BEFORE_WORD}", flags)
    # Overlapping too ("@@" twice in "@@@"), as the indexed search finds them.
    for match in pattern.finditer(text, overlapped=True):
        yield match.span()


# One line break with the spaces around it, between two characters.
_WRAP = regex.compile(r"(?<=\S)[^\S\r\n]*(?:\r\n|\n|\r)[^\S\r\n]*(?=\S)")
_TOKEN_BEFORE = regex.compile(r"\S+$")
_TOKEN_AFTER = regex.compile(r"\S+")
# An e-mail address is shorter than this.
_LONGEST_TOKEN = 320


class Unwrapped:
    """Finds the values of a text that a line break goes through. Values without one are
    :class:`WordIndex`'s to find."""

    def __init__(self, text: str) -> None:
        self._breaks = [m.span() for m in _WRAP.finditer(text)]
        pieces: list[str] = []
        # Where each break is in the joined text, and how much longer the text was by then.
        self._places: list[int] = []
        self._longer: list[int] = []
        position = length = 0
        for start, end in self._breaks:
            pieces += (text[position:start], " ")
            length += start - position
            self._places.append(length)
            length += 1
            self._longer.append(end - length)
            position = end
        self._text = text
        self._index = WordIndex("".join((*pieces, text[position:]))) if pieces else None
        self._tokens: dict[str, list[tuple[int, int]]] | None = None

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int]]:
        """Spans of a value of several words with a line break between two of them."""
        words = value.split()
        if self._index is None or len(words) < 2:
            return
        for start, end in self._index.find(" ".join(words), ignore_case):
            first = bisect_right(self._places, start)
            if first < len(self._places) and self._places[first] < end:
                yield self._source(start), self._source(end)

    def _source(self, position: int) -> int:
        index = bisect_right(self._places, position - 1) - 1
        return position + (self._longer[index] if index >= 0 else 0)

    def find_token(self, value: str) -> list[tuple[int, int]]:
        """Spans of a value without spaces that a line break cuts in two
        ("a.kim@exam\\nple.com"), whatever its case."""
        if self._tokens is None:
            self._tokens = {}
            for start, end in self._breaks:
                before = _TOKEN_BEFORE.search(self._text[max(0, start - _LONGEST_TOKEN) : start])
                after = _TOKEN_AFTER.match(self._text, end, end + _LONGEST_TOKEN)
                if before is None or after is None:
                    continue
                left, right = before.group(), after.group()
                # Punctuation around the value is not a part of it: "(a.kim@…com),".
                skipped = len(left) - len(left.lstrip(_AROUND))
                token = (left + right).strip(_AROUND)
                stop = end + len(token) - (len(left) - skipped)
                if stop > end:
                    span = (start - len(left) + skipped, stop)
                    self._tokens.setdefault(token.lower(), []).append(span)
        return self._tokens.get(value.lower(), [])


_AROUND = "()[]{}<>«»\"'“”„,;:.!?"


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
        self._texts = texts
        self._unwrapped: Unwrapped | None = None
        self._wrapped_starts: list[int] = []

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int, int]]:
        """``(block number, start, end)`` of every occurrence, block-relative."""
        for start, end in self.index.find(value, ignore_case):
            block = bisect_right(self.starts, start) - 1
            offset = self.starts[block]
            if end - offset <= self.lengths[block]:
                yield block, start - offset, end - offset

    def find_wrapped(self, value: str, *, token: bool = False) -> Iterator[tuple[int, int, int]]:
        """Like :meth:`find`, the occurrences with a line break inside; ``token``: of a
        value without spaces, whatever its case."""
        if self._unwrapped is None:
            # A blank line is no break inside a value, so none is found over two blocks.
            self._unwrapped = Unwrapped((self.SEPARATOR * 2).join(self._texts))
            self._wrapped_starts = [s + number for number, s in enumerate(self.starts)]
        found = self._unwrapped.find_token(value) if token else self._unwrapped.find(value)
        for start, end in found:
            block = bisect_right(self._wrapped_starts, start) - 1
            offset = self._wrapped_starts[block]
            yield block, start - offset, end - offset
