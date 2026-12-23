"""What the Kazakhstan IIN and BIN share: the check digit, the labels, and how a value
that lost its leading zero is read back.

Check digit (12th digit): weighted sum of the first 11 digits with weights 1..11,
modulo 11. If that gives 10, repeat with weights 3..11, 1, 2. If it is 10 again, no
valid number exists.

Labels: either label covers both identifiers. A "БИН/ИИН" field holds one or the other,
and a sole entrepreneur's BIN is their IIN. A number found only through a label is typed
by its shape: the 5th digit is a day (0..3) in an IIN and a legal-entity type (4..6) in a
BIN.

Leading zero: a spreadsheet or a CSV saved by one stores an IIN of someone born in
2000..2009, or a BIN registered then, as a number, so ``050440123454`` becomes the 11
digits ``50440123454``. A cell holding exactly 11 digits is read with the zero put back.

Spaces: forms print the number in groups, ``900101 300126`` (date and the rest) or
``9001 0130 0126``. A group of a longer run (a card's ``4400 4301 2345 6789``) is not
one.

A Russian ИНН of a person has 12 digits too. Under an "ИНН" label the number is the
Russian recognizer's (:mod:`engine.recognizers.russian.inn`), unless an IIN or BIN label
is closer to it.
"""

from __future__ import annotations

from typing import Final

import regex

from engine.recognizers.base import context_pattern, label_gap
from engine.recognizers.russian.identifiers import INN_LABEL_RE

__all__ = [
    "BIN_LABELS",
    "ID_LABELS",
    "IIN_LABELS",
    "kz_check_digit",
    "lost_leading_zero",
    "russian_label_closer",
    "twelve_digits",
]

_WEIGHTS_1 = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
_WEIGHTS_2 = (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)

IIN_LABELS: Final = (
    "иин",
    "iin",
    "жсн",
    "индивидуальный идентификационный",
    "идентификационный номер",
    "жеке сәйкестендіру",
    "сәйкестендіру нөмірі",
    "individual identification",
)
BIN_LABELS: Final = (
    "бин",
    "bin",
    "бсн",
    "бизнес-идентификационный",
    "бизнес идентификационный",
    "бизнес-сәйкестендіру",
    "бизнес сәйкестендіру",
    "business identification",
)
ID_LABELS = context_pattern((*IIN_LABELS, *BIN_LABELS))

# 12 digits not glued to other digits or Latin letters (IBANs, hex ids, order numbers).
# Cyrillic letters may touch the number: "ИИН900101300123" is still an IIN. Written in
# groups (6-6, 4-4-4), they must not be the groups of a longer run.
_TWELVE = regex.compile(
    r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])"
    r"|(?<![0-9A-Za-z])(?<![0-9][ \u00a0])"
    r"(?:[0-9]{6}[ \u00a0][0-9]{6}|[0-9]{4}[ \u00a0][0-9]{4}[ \u00a0][0-9]{4})"
    r"(?![0-9A-Za-z])(?![ \u00a0][0-9])"
)
_SPACE = regex.compile(r"[ \u00a0]")
_ELEVEN_ALONE = regex.compile(r"\s*([0-9]{11})\s*")


def kz_check_digit(first_eleven: str) -> int | None:
    """Check digit for 11 leading digits, or ``None`` if no valid digit exists."""
    if len(first_eleven) != 11 or not first_eleven.isascii() or not first_eleven.isdigit():
        raise ValueError("expected 11 ASCII digits")
    digits = [int(c) for c in first_eleven]
    for weights in (_WEIGHTS_1, _WEIGHTS_2):
        check = sum(d * w for d, w in zip(digits, weights, strict=True)) % 11
        if check != 10:
            return check
    return None


def twelve_digits(text: str) -> list[tuple[int, int, str]]:
    """Spans of 12-digit numbers, together or in groups, and their digits."""
    return [(m.start(), m.end(), _SPACE.sub("", m.group())) for m in _TWELVE.finditer(text)]


def russian_label_closer(text: str, start: int) -> bool:
    """Whether an "ИНН" label, not an IIN or BIN one, names the number at ``start``."""
    inn = label_gap(text, start, INN_LABEL_RE)
    if inn is None:
        return False
    kazakh = label_gap(text, start, ID_LABELS)
    return kazakh is None or inn < kazakh


def lost_leading_zero(text: str) -> tuple[int, int] | None:
    """The span of an 11-digit number that is the whole text, if there is one."""
    match = _ELEVEN_ALONE.fullmatch(text)
    return match.span(1) if match else None
