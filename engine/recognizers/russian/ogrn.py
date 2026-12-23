"""Russian state registration numbers: ОГРН (13 digits, an organization) and ОГРНИП (15,
a sole entrepreneur), one type.

The record kind, the year and the check digit (:mod:`engine.recognizers.russian.identifiers`)
leave one random 13- or 15-digit number in a few hundred; a label raises the score. Under
the label a number that fails them gets a low one.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import RU_OGRN
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.russian.identifiers import OGRN_LABEL_RE, OGRN_LABELS, is_valid_ogrn

__all__ = ["RuOgrnRecognizer"]

_OGRN = regex.compile(r"(?<![0-9A-Za-z])(?:[0-9]{15}|[0-9]{13})(?![0-9A-Za-z])")


class RuOgrnRecognizer(DeterministicRecognizer):
    ENTITY = RU_OGRN
    CONTEXT: ClassVar[tuple[str, ...]] = OGRN_LABELS
    VALID_SCORE: ClassVar[float] = 0.7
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
        for match in _OGRN.finditer(text):
            start, end = match.span()
            if is_valid_ogrn(match.group(), today):
                yield Candidate(start, end, self.VALID_SCORE, True, "ogrn: kind, year, check digit")
            elif has_label_before(text, start, OGRN_LABEL_RE):
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="ogrn: invalid, OGRN label before it",
                    context_boost=False,
                )
