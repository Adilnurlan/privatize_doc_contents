"""Russian taxpayer number (ИНН / INN): 10 digits (organization) or 12 (person).

Check digits: :mod:`engine.recognizers.russian.identifiers`.

* A 10-digit ИНН is reported only under an "ИНН" label: one random 10-digit number in
  ten passes the check, and phone numbers have 10 digits.
* A 12-digit one under the label; without it when its two check digits agree (one in a
  hundred by chance) and it is not a valid Kazakh IIN or BIN, which keep their type.
* Under the label with wrong check digits: a low score, for the reviewer.

An IIN or BIN label closer to the number than the "ИНН" one makes it theirs.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import RU_INN
from engine.recognizers.base import Candidate, DeterministicRecognizer, label_gap
from engine.recognizers.kazakh.bin import is_valid_bin
from engine.recognizers.kazakh.identifiers import ID_LABELS, russian_label_closer, twelve_digits
from engine.recognizers.kazakh.iin import is_valid_iin
from engine.recognizers.russian.identifiers import INN_LABELS, is_valid_inn

__all__ = ["RuInnRecognizer"]

_TEN = regex.compile(r"(?<![0-9A-Za-z])[0-9]{10}(?![0-9A-Za-z])")


class RuInnRecognizer(DeterministicRecognizer):
    ENTITY = RU_INN
    CONTEXT: ClassVar[tuple[str, ...]] = INN_LABELS
    VALID_SCORE: ClassVar[float] = 0.85
    # Twelve digits, both check digits right, no label: context may still raise it.
    UNLABELLED_SCORE: ClassVar[float] = 0.6
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _TEN.finditer(text):
            if russian_label_closer(text, match.start()):
                yield self._labelled(match.start(), match.end(), match.group())
        for start, end, value in twelve_digits(text):
            if russian_label_closer(text, start):
                yield self._labelled(start, end, value)
            elif (
                is_valid_inn(value)
                and label_gap(text, start, ID_LABELS) is None
                and not is_valid_iin(value)
                and not is_valid_bin(value)
            ):
                yield Candidate(start, end, self.UNLABELLED_SCORE, True, "inn: check digits")

    def _labelled(self, start: int, end: int, value: str) -> Candidate:
        if is_valid_inn(value):
            return Candidate(
                start, end, self.VALID_SCORE, True, "inn: label and check digits", False
            )
        return Candidate(
            start,
            end,
            self.CONTEXT_ONLY_SCORE,
            validated=False,
            reason="inn: invalid check digits, INN label before it",
            context_boost=False,
        )
