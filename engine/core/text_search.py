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
finds those places. A blank line parts paragraphs and is no space.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Collection, Iterator, Sequence

import regex

__all__ = [
    "NOT_AFTER_WORD",
    "NOT_BEFORE_WORD",
    "BlockIndex",
    "Respaced",
    "WordIndex",
    "find_codes",
]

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


class Respaced:
    """Finds the places where the words of a value are parted otherwise than in the value.
    The places where it stands letter for letter are :class:`WordIndex`'s to find."""

    def __init__(self, text: str, *, lines: bool = True) -> None:
        """``lines``: a line break in ``text`` is one, not the end of a cell or a record."""
        gaps = (_SPACES_OR_BREAK if lines else _SPACES).finditer(text)
        self._gaps = [m.span() for m in gaps]
        self._text = text
        # Where each gap is in the text with single spaces, and how much longer the text
        # was by then.
        self._places: list[int] = []
        self._longer: list[int] = []
        self._index: WordIndex | None = None
        self._tokens: dict[str, list[tuple[int, int]]] | None = None

    def find(self, value: str, ignore_case: bool = False) -> Iterator[tuple[int, int]]:
        """Spans of a value of several words, but for those that are the value itself."""
        words = value.split()
        if len(words) < 2:
            return
        plain = " ".join(words)
        if not self._gaps and plain == value:
            return
        if self._index is None:
            self._index = self._spaced_index()
        wanted = value.lower() if ignore_case else value
        for start, end in self._index.find(plain, ignore_case):
            source = self._source(start), self._source(end)
            found = self._text[slice(*source)]
            if (found.lower() if ignore_case else found) != wanted:
                yield source

    def _spaced_index(self) -> WordIndex:
        pieces: list[str] = []
        position = length = 0
        for start, end in self._gaps:
            pieces += (self._text[position:start], " ")
            length += start - position
            self._places.append(length)
            length += 1
            self._longer.append(end - length)
            position = end
        return WordIndex("".join((*pieces, self._text[position:])))

    def _source(self, position: int) -> int:
        index = bisect_right(self._places, position - 1) - 1
        return position + (self._longer[index] if index >= 0 else 0)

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
        self, value: str, *, token: bool = False
    ) -> Iterator[tuple[tuple[int, int, int], ...]]:
        """The occurrences with other spaces or a line break between the words, as
        :meth:`find` gives them; one that runs over blocks as its piece in each.
        ``token``: of a value without spaces, whatever its case."""
        if self._respaced is None:
            self._respaced = Respaced(self._joined())
        found = self._respaced.find_token(value) if token else self._respaced.find(value)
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
