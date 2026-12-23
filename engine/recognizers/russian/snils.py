"""Russian pension insurance number (СНИЛС / SNILS), ``XXX-XXX-XXX YY``.

Written in its own shape (groups of three joined by hyphens or spaces, then the check
number) with a correct check number, it needs no label. As 11 bare digits it does: so
are many phone numbers. Under a "СНИЛС" label a wrong check number gets a low score, and
an old number without one (up to 001-001-998) a modest one.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import RU_SNILS
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.russian.identifiers import (
    SNILS_LABEL_RE,
    SNILS_LABELS,
    is_valid_snils,
)

__all__ = ["RuSnilsRecognizer"]

_SNILS = regex.compile(
    r"(?<![0-9A-Za-z])(?<![0-9][ \u00a0-])"
    r"(?:(?P<shaped>[0-9]{3}([- \u00a0])[0-9]{3}\2[0-9]{3}[ \u00a0-][0-9]{2})|[0-9]{11})"
    r"(?![0-9A-Za-z])(?![ \u00a0-][0-9])"
)
_NOT_DIGIT = regex.compile(r"\D")


class RuSnilsRecognizer(DeterministicRecognizer):
    ENTITY = RU_SNILS
    CONTEXT: ClassVar[tuple[str, ...]] = SNILS_LABELS
    VALID_SCORE: ClassVar[float] = 0.85
    UNCHECKED_SCORE: ClassVar[float] = 0.6
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _SNILS.finditer(text):
            start, end = match.span()
            digits = _NOT_DIGIT.sub("", match.group())
            labelled = has_label_before(text, start, SNILS_LABEL_RE)
            if is_valid_snils(digits) and (labelled or match.group("shaped")):
                yield Candidate(start, end, self.VALID_SCORE, True, "snils: check number")
            elif labelled and int(digits[:9]) <= 1001998:
                yield Candidate(
                    start, end, self.UNCHECKED_SCORE, False, "snils: label, no check number", False
                )
            elif labelled:
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="snils: invalid check number, SNILS label before it",
                    context_boost=False,
                )
