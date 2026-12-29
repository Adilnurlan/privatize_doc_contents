"""Russian passport numbers (паспорт РФ): a series of four digits and a number of six,
``45 06 123456``, ``4506 № 123456``, ``серия 45 06 номер 123456``; a passport for
travel abroad: ``75 1234567``.

There is no check digit, and ten digits are also a phone number or a sum, so only a
passport label directly before the value ("паспорт", "серия") makes it one. The span is
the series and the number together, with a "№" between them.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import RU_PASSPORT
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.common.vehicle import CERTIFICATE_LABEL_RE
from engine.recognizers.russian.identifiers import PASSPORT_LABEL_RE, PASSPORT_LABELS

__all__ = ["RuPassportRecognizer"]

_SPACE = r"[ \u00a0]"
_NUMBER_SIGN = rf"{_SPACE}*,?{_SPACE}*(?:№|N|No\.?|номер){_SPACE}*"
_PASSPORT = regex.compile(
    r"(?<![0-9A-Za-z])(?<![0-9][ \u00a0])"
    r"(?:[0-9]{10}"
    rf"|[0-9]{{2}}{_SPACE}?[0-9]{{2}}(?:{_SPACE}+|{_NUMBER_SIGN})[0-9]{{6}}"
    rf"|[0-9]{{2}}(?:{_SPACE}+|{_NUMBER_SIGN})[0-9]{{7}}"
    r"|[0-9]{9})"
    r"(?![0-9A-Za-z])(?![ \u00a0][0-9])",
    regex.IGNORECASE,
)
# "Паспорт гражданина Российской Федерации: …": words of the label between it and the
# value.
_LABEL_DISTANCE = 30


class RuPassportRecognizer(DeterministicRecognizer):
    ENTITY = RU_PASSPORT
    CONTEXT: ClassVar[tuple[str, ...]] = PASSPORT_LABELS
    SCORE: ClassVar[float] = 0.7

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _PASSPORT.finditer(text):
            start, end = match.span()
            if has_label_before(text, start, CERTIFICATE_LABEL_RE, _LABEL_DISTANCE):
                continue  # "Паспорт транспортного средства", "СТС серия …"
            if has_label_before(text, start, PASSPORT_LABEL_RE, _LABEL_DISTANCE):
                yield Candidate(start, end, self.SCORE, False, "passport: label and shape", False)
