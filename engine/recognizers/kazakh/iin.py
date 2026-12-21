"""Kazakhstan Individual Identification Number (ИИН / ЖСН / IIN).

Structure, 12 digits: ``YYMMDD C NNNN K``

* ``YYMMDD`` date of birth;
* ``C`` century and sex: 1/2 = 1800s, 3/4 = 1900s, 5/6 = 2000s (odd male, even female);
* ``NNNN`` serial number;
* ``K`` check digit.

Check digit: weighted sum of the first 11 digits with weights 1..11, modulo 11. If that
gives 10, repeat with weights 3..11, 1, 2. If it is 10 again, the number is never issued.

A Business Identification Number (БИН) uses the same checksum but its 5th digit is 4, 5
or 6, so its "day" would be 40..69 and it fails the date check: BINs are not reported as
IINs.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import KZ_IIN
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before

__all__ = ["KzIinRecognizer", "iin_birth_date", "iin_check_digit", "is_valid_iin"]

_WEIGHTS_1 = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
_WEIGHTS_2 = (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)
_CENTURY = {1: 1800, 2: 1800, 3: 1900, 4: 1900, 5: 2000, 6: 2000}

# 12 digits not glued to other digits or Latin letters (IBANs, hex ids, order numbers).
# Cyrillic letters may touch the number: "ИИН900101300123" is still an IIN.
_CANDIDATE = regex.compile(r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])")


def iin_check_digit(first_eleven: str) -> int | None:
    """Check digit for 11 leading digits, or ``None`` if no valid digit exists."""
    if len(first_eleven) != 11 or not first_eleven.isascii() or not first_eleven.isdigit():
        raise ValueError("expected 11 ASCII digits")
    digits = [int(c) for c in first_eleven]
    for weights in (_WEIGHTS_1, _WEIGHTS_2):
        check = sum(d * w for d, w in zip(digits, weights, strict=True)) % 11
        if check != 10:
            return check
    return None


def iin_birth_date(iin: str) -> dt.date | None:
    """Date of birth encoded in the IIN, or ``None`` if it is not a real date."""
    century = _CENTURY.get(int(iin[6]))
    if century is None:
        return None
    try:
        return dt.date(century + int(iin[0:2]), int(iin[2:4]), int(iin[4:6]))
    except ValueError:
        return None


def is_valid_iin(value: str, today: dt.date | None = None) -> bool:
    if len(value) != 12 or not value.isascii() or not value.isdigit():
        return False
    birth = iin_birth_date(value)
    if birth is None or birth > (today or dt.date.today()):
        return False
    return iin_check_digit(value[:11]) == int(value[11])


class KzIinRecognizer(DeterministicRecognizer):
    ENTITY = KZ_IIN
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "иин",
        "iin",
        "жсн",
        "индивидуальный идентификационный",
        "идентификационный номер",
        "жеке сәйкестендіру",
        "сәйкестендіру нөмірі",
        "individual identification",
    )
    VALID_SCORE: ClassVar[float] = 0.85
    # Checksum or date failed, but an IIN label directly precedes it: likely a typo.
    # Reported with a low score so the reviewer decides.
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def __init__(
        self,
        supported_language: str = "en",
        today: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self._today = today
        super().__init__(supported_language=supported_language)

    def find(self, text: str) -> Iterable[Candidate]:
        today = self._today()
        for match in _CANDIDATE.finditer(text):
            start, end = match.span()
            if is_valid_iin(match.group(), today):
                yield Candidate(start, end, self.VALID_SCORE, True, "iin: checksum and date valid")
            elif has_label_before(text, start, self._context_re):
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="iin: invalid checksum or date, IIN label before it",
                    context_boost=False,
                )
