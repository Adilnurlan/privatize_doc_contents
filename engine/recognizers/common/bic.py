"""Bank identifier codes (БИК / БСК / BIC / SWIFT), ISO 9362, Kazakh banks only.

Structure: 4 letters (bank), 2 letters (country, ``KZ``), 2 letters or digits (location),
optionally 3 more (branch): ``CASPKZKA``, ``HSBKKZKXXXX``. In Kazakhstan the БИК is the
SWIFT code.

A BIC identifies a bank, not a person or a client, so the type is off by default
(``DEFAULT_ENTITY_TYPES``). There is no checksum: a capitalised 8- or 11-letter code
with ``KZ`` in the right place is the whole evidence, and the score is modest unless a
"БИК" label is near.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import BIC
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = ["BicRecognizer", "normalize_bic"]

_CANDIDATE = regex.compile(r"(?<![\w-])[A-Z]{4}KZ[A-Z0-9]{2}(?:[A-Z0-9]{3})?(?![\w-])")


def normalize_bic(value: str) -> str:
    """``CASPKZKAXXX`` (head office) and ``CASPKZKA`` are the same bank."""
    value = value.strip().upper()
    return value[:8] if len(value) == 11 and value.endswith("XXX") else value


class BicRecognizer(DeterministicRecognizer):
    ENTITY = BIC
    CONTEXT: ClassVar[tuple[str, ...]] = ("бик", "bic", "swift", "бск", "банк", "bank")
    SCORE: ClassVar[float] = 0.5

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _CANDIDATE.finditer(text):
            yield Candidate(match.start(), match.end(), self.SCORE, False, "bic: kz structure")
