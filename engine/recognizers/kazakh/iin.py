"""Kazakhstan Individual Identification Number (ИИН / ЖСН / IIN).

Structure, 12 digits: ``YYMMDD C NNNN K``

* ``YYMMDD`` date of birth;
* ``C`` century and sex: 1/2 = 1800s, 3/4 = 1900s, 5/6 = 2000s (odd male, even female);
* ``NNNN`` serial number;
* ``K`` check digit.

Check digit, labels, and the leading zero a spreadsheet drops:
:mod:`engine.recognizers.kazakh.identifiers`.

A Business Identification Number (БИН) uses the same checksum but its 5th digit is 4, 5
or 6, so its "day" would be 40..69 and it fails the date check: BINs are not reported as
IINs, not even under a combined "БИН/ИИН" label (see :mod:`engine.recognizers.kazakh.bin`).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from typing import ClassVar

from engine.core.detection.entity_types import KZ_IIN
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.kazakh.bin import is_bin_shaped
from engine.recognizers.kazakh.identifiers import (
    ID_LABELS,
    IIN_LABELS,
    kz_check_digit,
    lost_leading_zero,
    russian_label_closer,
    twelve_digits,
)

__all__ = ["KzIinRecognizer", "iin_birth_date", "iin_check_digit", "is_valid_iin"]

_CENTURY = {1: 1800, 2: 1800, 3: 1900, 4: 1900, 5: 2000, 6: 2000}


def iin_check_digit(first_eleven: str) -> int | None:
    """Check digit for 11 leading digits, or ``None`` if no valid digit exists."""
    return kz_check_digit(first_eleven)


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
    CONTEXT: ClassVar[tuple[str, ...]] = IIN_LABELS
    VALID_SCORE: ClassVar[float] = 0.85
    # An 11-digit cell that is a valid IIN with its leading zero put back.
    LOST_ZERO_SCORE: ClassVar[float] = 0.6
    # Checksum or date failed, but an IIN or BIN label directly precedes it: likely a
    # typo. Reported with a low score so the reviewer decides.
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
        for start, end, value in twelve_digits(text):
            if russian_label_closer(text, start):
                continue  # a Russian ИНН: engine.recognizers.russian.inn
            if is_valid_iin(value, today):
                yield Candidate(start, end, self.VALID_SCORE, True, "iin: checksum and date valid")
            elif not is_bin_shaped(value) and has_label_before(text, start, ID_LABELS):
                # BIN-shaped numbers under a label are the BIN recognizer's.
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="iin: invalid checksum or date, IIN or BIN label before it",
                    context_boost=False,
                )
        eleven = lost_leading_zero(text)
        if eleven and is_valid_iin("0" + text[eleven[0] : eleven[1]], today):
            yield Candidate(*eleven, self.LOST_ZERO_SCORE, True, "iin: leading zero lost")
