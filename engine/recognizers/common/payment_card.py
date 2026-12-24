"""Payment card numbers (PAN): Luhn check, issuer range, the usual print layouts.

Accepted forms:

* grouped as printed on cards: 4-4-4-4, 4-4-4-4-1..3 (19 digits), 4-4-4-1 (13), 4-6-5
  (15) and 4-6-4 (14), separated by one or two spaces of any width, a tab, a hyphen or
  a dash;
* contiguous, 16 to 19 digits, and 15 for American Express (34, 37). Shorter runs are
  mostly something else (EAN-13 barcodes), and a random 16-digit number passes the Luhn
  check one time in ten, so a contiguous number gets a lower score and goes to review
  like everything else;
* masked as PCI DSS allows (``4400 43** **** 1234``, ``**** 1234``, ``*1234``), only
  directly after a card label ("карта", "card"), with a low score;
* a spreadsheet number cell: written in E-notation (``4.276390145283317E+15``), or
  with its last digits turned to zeros, as Excel keeps 15 significant digits
  (``4276390145283310``). The first 15 digits of a card give away the rest (the last one
  is the Luhn digit), so such a cell is a candidate too.

Issuer ranges (by length): Visa 4 (13, 16, 19); Mastercard 51-55 and 2221-2720, Mir
2200-2204, JCB 3528-3589, Maestro 50 and 56-58, Maestro, UnionPay and Discover 6
(16 to 19); American Express 34, 37 (15); Diners 30, 36, 38, 39 (14). Years
(2000..2199) are not an issuer range, so "2023 2024 2025 2026" is not a card.

Digits around a card do not shift it: every layout is tried at every group, and valid
layouts that overlap are merged, so an amount before a card ("сумма 2000 5555 5555 5555
4444") and an expiry date after it are covered rather than part of the card left out.
A PDF line may wrap once inside a number; a run over more line breaks is a column of
numbers, not a card. Digits inside a valid IBAN are not read as a card.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import ClassVar, NamedTuple

import regex

from engine.core.detection.entity_types import PAYMENT_CARD
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.kazakh.iban import find_kz_ibans

__all__ = ["PaymentCardRecognizer", "card_digits", "issuer_matches", "luhn_valid"]

_LAYOUTS: tuple[tuple[int, ...], ...] = (
    (4, 4, 4, 4, 3),
    (4, 4, 4, 4, 2),
    (4, 4, 4, 4, 1),
    (4, 4, 4, 4),
    (4, 6, 5),
    (4, 6, 4),
    (4, 4, 4, 1),
)
_CONTIGUOUS = range(15, 20)
_LONGEST_LAYOUT = max(len(layout) for layout in _LAYOUTS)
EXCEL_DIGITS = 15

# Digit groups separated by one or two spaces, a tab, a hyphen or a dash, or by a line
# break (a PDF line wrapping inside the number, also right after a hyphen). Not part of
# a word, a decimal number or a longer slashed code; "No.4111…" and "card,4111…" are
# fine.
_SPACE = r"[ \t\u00a0\u2007\u2009\u202f]"
_SEP = rf"(?:{_SPACE}{{1,2}}|[-\u2013]|[-\u2013]?{_SPACE}*\r?\n{_SPACE}*)"
_RUN = regex.compile(rf"(?<![\w/])(?<!\d[.,])\d+(?:{_SEP}\d+)*(?![\w]|[.,]\d)")
_GROUP = regex.compile(r"\d+")
_MASK = "*xX•∗Хх"
_MASKED = regex.compile(
    rf"(?<![\w{_MASK}])"
    rf"(?:\d{{4}}{_SPACE}?-?\d{{2}}(?:\d{{2}})?{_SPACE}?-?)?"
    rf"(?:[{_MASK}](?:{_SPACE}|-)?){{1,12}}"
    r"\d{4}(?![\w])"
)
_E_NOTATION = regex.compile(r"\s*(\d\.\d+[eE]\+?\d{2})\s*")
_INTEGER_ALONE = regex.compile(r"\s*(\d{16,19})\s*")


class _Window(NamedTuple):
    first: int  # group index
    last: int
    score: float
    reason: str


def luhn_valid(digits: str) -> bool:
    if not digits.isascii() or not digits.isdigit() or len(digits) < 2:
        return False
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def issuer_matches(digits: str) -> bool:
    """Whether a card of this length can start with these digits."""
    if len(digits) < 13 or not digits.isascii() or not digits.isdigit():
        return False
    length, two, four = len(digits), int(digits[:2]), int(digits[:4])
    if length == 13:
        return digits[0] == "4"
    if length == 14:
        return two in (30, 36, 38, 39)
    if length == 15:
        return two in (34, 37)
    if length > 19:
        return False
    return (
        digits[0] in "46"
        or 50 <= two <= 58
        or 2200 <= four <= 2204
        or 2221 <= four <= 2720
        or 3528 <= four <= 3589
    )


def card_digits(value: str) -> str:
    """The digits of a card as written, or as stored in E-notation by a spreadsheet."""
    notation = _E_NOTATION.fullmatch(value)
    if notation:
        number = Decimal(notation.group(1))
        if number == number.to_integral_value():
            return str(int(number))
    return "".join(c for c in value if c.isdigit())


def _is_card(digits: str) -> bool:
    return issuer_matches(digits) and luhn_valid(digits)


def _excel_rounded(digits: str) -> bool:
    """A 16- to 19-digit card whose digits past the 15th Excel turned to zeros."""
    return (
        16 <= len(digits) <= 19
        and set(digits[EXCEL_DIGITS:]) == {"0"}
        and issuer_matches(digits)
        and not luhn_valid(digits)
    )


class PaymentCardRecognizer(DeterministicRecognizer):
    ENTITY = PAYMENT_CARD
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "карт",
        "card",
        "pan",
        "visa",
        "mastercard",
        "maestro",
        "unionpay",
    )
    GROUPED_SCORE: ClassVar[float] = 0.85
    CONTIGUOUS_SCORE: ClassVar[float] = 0.5
    # Wrong check digit or a masked number after a card label; a number cell whose last
    # digits Excel dropped.
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def find(self, text: str) -> Iterable[Candidate]:
        ibans = find_kz_ibans(text)
        taken: list[tuple[int, int]] = []
        for run in _RUN.finditer(text):
            offset = run.start()
            groups = [(m.start() + offset, m.end() + offset) for m in _GROUP.finditer(run.group())]
            for candidate in self._cards_in_run(text, groups):
                if not any(candidate.start < e and s < candidate.end for s, e in ibans):
                    taken.append((candidate.start, candidate.end))
                    yield candidate
        for match in _MASKED.finditer(text):
            start, end = match.span()
            if any(start < e and s < end for s, e in taken):
                continue
            if has_label_before(text, start, self._context_re):
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="card: masked number, card label before it",
                    context_boost=False,
                )
        if not taken:
            yield from self._number_cell(text)

    def _shapes(
        self, text: str, groups: list[tuple[int, int]], index: int
    ) -> list[tuple[int, float, str]]:
        """Layouts that fit the groups from ``index``: (groups taken, score, reason)."""
        # Only as many groups as a layout can take: a run of thousands of groups is not
        # read again from each one.
        lengths = tuple(end - start for start, end in groups[index : index + _LONGEST_LAYOUT])
        shapes = [
            (len(layout), self.GROUPED_SCORE, "card: luhn, grouped")
            for layout in _LAYOUTS
            if lengths[: len(layout)] == layout
        ]
        if lengths[0] in _CONTIGUOUS:
            shapes.append((1, self.CONTIGUOUS_SCORE, "card: luhn, contiguous"))
        # A line may wrap once inside a card; more breaks are a column of numbers.
        first = groups[index][0]
        return [s for s in shapes if text.count("\n", first, groups[index + s[0] - 1][1]) <= 1]

    def _cards_in_run(self, text: str, groups: list[tuple[int, int]]) -> list[Candidate]:
        windows: list[_Window] = []
        for index in range(len(groups)):
            for size, score, reason in self._shapes(text, groups, index):
                last = index + size - 1
                span = text[groups[index][0] : groups[last][1]]
                if _is_card("".join(c for c in span if c.isdigit())):
                    windows.append(_Window(index, last, score, reason))
        if not windows:
            return self._label_only(text, groups)
        # Overlapping windows become one: no part of any of them is left out.
        merged: list[_Window] = []
        for window in sorted(windows):
            if merged and window.first <= merged[-1].last:
                top = merged[-1]
                merged[-1] = top._replace(
                    last=max(top.last, window.last), score=max(top.score, window.score)
                )
            else:
                merged.append(window)
        return [
            Candidate(groups[w.first][0], groups[w.last][1], w.score, True, w.reason)
            for w in merged
        ]

    def _label_only(self, text: str, groups: list[tuple[int, int]]) -> list[Candidate]:
        for index in range(len(groups)):
            shapes = self._shapes(text, groups, index)
            if shapes and has_label_before(text, groups[index][0], self._context_re):
                end = groups[index + shapes[0][0] - 1][1]
                candidate = Candidate(
                    groups[index][0],
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="card: luhn failed, card label before it",
                    context_boost=False,
                )
                return [candidate]
        return []

    def _number_cell(self, text: str) -> Iterable[Candidate]:
        """A card stored as a spreadsheet number: the text is nothing but the number."""
        notation = _E_NOTATION.fullmatch(text)
        if notation:
            value = Decimal(notation.group(1))
            digits = str(int(value)) if value == value.to_integral_value() else ""
            span = notation.span(1)
            if _is_card(digits):
                yield Candidate(*span, self.CONTIGUOUS_SCORE, True, "card: luhn, number cell")
                return
        else:
            integer = _INTEGER_ALONE.fullmatch(text)
            if integer is None:
                return
            digits, span = integer.group(1), integer.span(1)
        if _excel_rounded(digits):
            yield Candidate(
                *span,
                self.CONTEXT_ONLY_SCORE,
                validated=False,
                reason="card: number cell, last digits lost",
                context_boost=False,
            )
