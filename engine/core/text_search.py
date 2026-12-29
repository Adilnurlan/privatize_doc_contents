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

The words of a value may be parted otherwise in another place: a line breaks between them
("ТОО «Ромашка\\nТест»"), or the space is a no-break one or two spaces. :class:`Respaced`
finds those places. A blank line parts paragraphs and is no space. A word broken over a
line after a hyphen is read both ways: the hyphen is its own ("Иванова-\nПетрова"), or is
there for the line only ("Ива-\nнова").

A code (a vehicle's plate) is written in groups or not, in Latin or in look-alike
Cyrillic letters: :func:`find_codes` finds it by its key.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Iterator, Sequence

import regex

__all__ = [
    "NOT_AFTER_WORD",
    "NOT_BEFORE_WORD",
    "BlockIndex",
    "Respaced",
    "WordIndex",
    "find_codes",
    "is_broken",
]

_WORD = regex.compile(r"[^\W_]+")
_WORD_CHAR = regex.compile(r"[^\W_]")
Span = tuple[int, int]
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


# What stands between two words other than one plain space: spaces of any kind, with
# ``lines`` one line break among them.
_SPACES = regex.compile(r"(?<=\S)(?! \S)[^\S\r\n]+(?=\S)")
_SPACES_OR_BREAK = regex.compile(
    r"(?<=\S)(?! \S)(?:[^\S\r\n]*(?:\r\n|\n|\r)[^\S\r\n]*|[^\S\r\n]+)(?=\S)"
)
_TOKEN_BEFORE = regex.compile(r"\S+$")
_TOKEN_AFTER = regex.compile(r"\S+")
# An e-mail address is shorter than this.
_LONGEST_TOKEN = 320

_HYPHENS = "-\u00ad\u2010\u2011"  # the second is shown at the end of a line only
_LETTER = regex.compile(r"\p{L}")
# A word broken after a hyphen; the line break may have become a space since.
_BROKEN = regex.compile(rf"(?<=[^\W_])[{_HYPHENS}]\s+(?=[^\W_])")
_BROKEN_BY_LINE = regex.compile(rf"(?<=[^\W_])[{_HYPHENS}][^\S\r\n]*[\r\n]\s*(?=[^\W_])")


def is_broken(text: str) -> bool:
    """Whether a line of ``text`` ends in a hyphen inside a word."""
    return _BROKEN_BY_LINE.search(text) is not None


def _unbroken(text: str) -> list[str]:
    """``text`` with one space between its words, and what a broken word in it may be."""
    readings = [text]
    if _BROKEN.search(text):
        readings += [_BROKEN.sub(lambda m: m.group()[0], text), _BROKEN.sub("", text)]
    return [" ".join(reading.split()) for reading in readings]


class _Reading:
    """A text with some of its pieces written otherwise, and the way back to it."""

    def __init__(self, text: str, changes: Sequence[tuple[int, int, str]]) -> None:
        pieces: list[str] = []
        position = length = 0
        # The place after each change in the reading, and how much longer the text was.
        self._after: list[int] = []
        self._longer: list[int] = []
        for start, end, new in changes:
            pieces += (text[position:start], new)
            length += start - position + len(new)
            self._after.append(length)
            self._longer.append(end - length)
            position = end
        self.index = WordIndex("".join((*pieces, text[position:])))

    def find(self, value: str, ignore_case: bool) -> Iterator[tuple[int, int]]:
        """Where ``value`` is in the reading, as places of the text."""
        for start, end in self.index.find(value, ignore_case):
            first = bisect_right(self._after, start) - 1
            last = bisect_left(self._after, end) - 1
            yield (
                start + (self._longer[first] if first >= 0 else 0),
                end + (self._longer[last] if last >= 0 else 0),
            )


class Respaced:
    """Finds the places where the words of a value are parted otherwise than in the value.
    The places where it stands letter for letter are :class:`WordIndex`'s to find."""

    def __init__(self, text: str, *, lines: bool = True) -> None:
        """``lines``: a line break in ``text`` is one, not the end of a cell or a record."""
        gaps = (_SPACES_OR_BREAK if lines else _SPACES).finditer(text)
        self._gaps = [m.span() for m in gaps]
        self._text = text
        # Those after a hyphen inside a word: a line break there parts nothing.
        self._breaks = [
            gap for gap in self._gaps if _BROKEN_BY_LINE.match(text, gap[0] - 1, gap[1] + 1)
        ]
        self._spaced: _Reading | None = None
        self._mended: tuple[_Reading, ...] | None = None
        self._tokens: dict[str, list[tuple[int, int]]] | None = None

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int]]:
        """Spans of a value with other spaces, or broken inside a word, but for those that
        are the value itself."""
        wanted = value.lower() if ignore_case else value
        seen: set[tuple[int, int]] = set()
        for plain in _unbroken(value):
            if not plain:
                continue
            for span in self._find(plain, plain == value, ignore_case):
                found = self._text[slice(*span)]
                if span not in seen and (found.lower() if ignore_case else found) != wanted:
                    seen.add(span)
                    yield span

    def _find(self, plain: str, letter_for_letter: bool, ignore_case: bool) -> Iterator[Span]:
        if (" " in plain and self._gaps) or not letter_for_letter:
            if self._spaced is None:
                self._spaced = _Reading(self._text, [(*gap, " ") for gap in self._gaps])
            yield from self._spaced.find(plain, ignore_case)
        if not self._breaks:
            return
        if self._mended is None:
            self._mended = self._mend()
        for reading in self._mended:
            yield from reading.find(plain, ignore_case)

    def _mend(self) -> tuple[_Reading, _Reading]:
        """The text with its broken words whole: with the hyphens, and without."""
        text, broken = self._text, set(self._breaks)
        kept, dropped = [], []
        for start, end in self._gaps:
            inside = (start, end) in broken
            kept.append((start, end, "" if inside else " "))
            # Digits are never hyphenated.
            letters = inside and _LETTER.match(text, start - 2) and _LETTER.match(text, end)
            dropped.append((start - 1, end, "") if letters else kept[-1])
        return _Reading(text, kept), _Reading(text, dropped)

    def find_token(self, value: str) -> list[tuple[int, int]]:
        """Spans of a value without spaces that a line break cuts in two
        ("a.kim@exam\\nple.com"), whatever its case."""
        if self._tokens is None:
            self._tokens = {}
            for start, end in self._gaps:
                if not any(c in "\r\n" for c in self._text[start:end]):
                    continue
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

# Between two groups of one code: spaces, a dash, a bar, a number sign, one line break.
_CODE_GAP = regex.compile(r"[^\S\r\n]{0,2}(?:[-–—|/№.]|\r\n|\n|\r)?[^\S\r\n]{0,2}")


def find_codes(
    text: str, keys: Collection[str], fold: Callable[[str], str]
) -> Iterator[tuple[str, int, int]]:
    """``(key, start, end)`` of every place where whole words next to each other are one
    of ``keys``, once ``fold`` has made each of them comparable. Linear in the text."""
    if not keys:
        return
    longest = max(map(len, keys))
    words = [(m.start(), m.end()) for m in _WORD.finditer(text)]
    folded = [fold(text[start:end]) if end - start <= longest else None for start, end in words]
    for first, (start, _) in enumerate(words):
        joined = ""
        for index in range(first, len(words)):
            word = folded[index]
            if word is None or len(joined) + len(word) > longest:
                break
            if index > first and not _CODE_GAP.fullmatch(
                text, words[index - 1][1], words[index][0]
            ):
                break
            joined += word
            if joined in keys:
                yield joined, start, words[index][1]


class BlockIndex:
    """A :class:`WordIndex` over many blocks at once."""

    SEPARATOR = "\n"

    def __init__(self, texts: Sequence[str], follows: Sequence[bool] = ()) -> None:
        """``follows``: whether the text of each block goes on from the block before it, so
        that a value may start there. Without it, no value runs over two blocks."""
        self.starts: list[int] = []
        position = 0
        for text in texts:
            self.starts.append(position)
            position += len(text) + len(self.SEPARATOR)
        self.lengths = [len(t) for t in texts]
        self.index = WordIndex(self.SEPARATOR.join(texts))
        self._texts = texts
        self._follows = follows
        self._respaced: Respaced | None = None
        self._respaced_starts: list[int] = []
        self._joined_text: str | None = None

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int, int]]:
        """``(block number, start, end)`` of every occurrence, block-relative."""
        for start, end in self.index.find(value, ignore_case):
            block = bisect_right(self.starts, start) - 1
            offset = self.starts[block]
            if end - offset <= self.lengths[block]:
                yield block, start - offset, end - offset

    def find_respaced(
        self, value: str, *, token: bool = False, ignore_case: bool = False
    ) -> Iterator[tuple[tuple[int, int, int], ...]]:
        """The occurrences with other spaces or a line break between the words, as
        :meth:`find` gives them; one that runs over blocks as its piece in each.
        ``token``: of a value without spaces, whatever its case."""
        if self._respaced is None:
            self._respaced = Respaced(self._joined())
        found = (
            self._respaced.find_token(value) if token else self._respaced.find(value, ignore_case)
        )
        for start, end in found:
            yield tuple(self._pieces(start, end))

    def find_codes(
        self, keys: Collection[str], fold: Callable[[str], str]
    ) -> Iterator[tuple[str, tuple[tuple[int, int, int], ...]]]:
        """:func:`find_codes` over the blocks: the key and the pieces, as
        :meth:`find_respaced` gives them."""
        if keys:
            for key, start, end in find_codes(self._joined(), keys, fold):
                yield key, tuple(self._pieces(start, end))

    def _joined(self) -> str:
        """The blocks as one text, a line break before one that goes on from the last."""
        if self._joined_text is None:
            parts: list[str] = []
            position = 0
            for number, text in enumerate(self._texts):
                if number:
                    # A blank line is no space inside a value.
                    joint = "\n" if self._follows and self._follows[number] else "\n\n"
                    parts.append(joint)
                    position += len(joint)
                self._respaced_starts.append(position)
                parts.append(text)
                position += len(text)
            self._joined_text = "".join(parts)
        return self._joined_text

    def _pieces(self, start: int, end: int) -> Iterator[tuple[int, int, int]]:
        block = bisect_right(self._respaced_starts, start) - 1
        while block < len(self._texts) and self._respaced_starts[block] < end:
            offset, text = self._respaced_starts[block], self._texts[block]
            first, last = max(start - offset, 0), min(end - offset, len(text))
            piece = text[first:last]
            first += len(piece) - len(piece.lstrip())
            last -= len(piece) - len(piece.rstrip())
            if first < last:
                yield block, first, last
            block += 1
