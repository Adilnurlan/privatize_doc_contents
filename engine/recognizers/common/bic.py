"""Bank identifier codes (БИК / БСК / BIC / SWIFT), ISO 9362, Kazakh banks only.

Structure: 4 letters (bank), 2 letters (country, ``KZ``), 2 letters or digits (location),
optionally 3 more (branch): ``CASPKZKA``, ``HSBKKZKXXXX``. In Kazakhstan the БИК is the
SWIFT code.

A BIC identifies a bank, not a person or a client, so the type is off by default
(``DEFAULT_ENTITY_TYPES``). There is no checksum: a capitalised 8- or 11-letter code
with ``KZ`` in the right place is the whole evidence, and the score is modest unless a
"БИК" label is near.

Russian banks (Phase 4, step 5): a БИК of 9 digits starting ``04``, under a "БИК" label
only (nine digits are also a Kazakh ID card number), and the bank's correspondent
account (``30101…``, 20 digits) when its key agrees with a БИК of the text or a "к/с"
label is before it. See :mod:`engine.recognizers.russian.identifiers`.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import BIC
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.russian.identifiers import (
    BIK_LABEL_RE,
    CORRESPONDENT_LABEL_RE,
    account_key_valid,
    find_accounts,
    find_biks,
    is_correspondent,
)

__all__ = ["BicRecognizer", "normalize_bic"]

_CANDIDATE = regex.compile(r"(?<![\w-])[A-Z]{4}KZ[A-Z0-9]{2}(?:[A-Z0-9]{3})?(?![\w-])")
_RU_BIK = regex.compile(r"(?<![0-9A-Za-z])04[0-9]{7}(?![0-9A-Za-z])")
_SPACES = regex.compile(r"[\s\u00a0]+")


def normalize_bic(value: str) -> str:
    """``CASPKZKAXXX`` (head office) and ``CASPKZKA`` are the same bank."""
    value = value.strip().upper()
    if _SPACES.sub("", value).isdigit():
        return _SPACES.sub("", value)  # a Russian БИК or correspondent account
    return value[:8] if len(value) == 11 and value.endswith("XXX") else value


class BicRecognizer(DeterministicRecognizer):
    ENTITY = BIC
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "бик",
        "bic",
        "bik",
        "swift",
        "бск",
        "банк",
        "bank",
        "к/с",
        "корр",
    )
    SCORE: ClassVar[float] = 0.5

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _CANDIDATE.finditer(text):
            yield Candidate(match.start(), match.end(), self.SCORE, False, "bic: kz structure")
        for match in _RU_BIK.finditer(text):
            if has_label_before(text, match.start(), BIK_LABEL_RE):
                yield Candidate(*match.span(), self.SCORE, False, "bic: ru bik with label")
        biks = None
        for start, end, digits in find_accounts(text):
            if not is_correspondent(digits):
                continue
            biks = find_biks(text) if biks is None else biks
            if any(account_key_valid(digits, bik) for bik in biks):
                yield Candidate(start, end, self.SCORE, True, "bic: correspondent account key")
            elif has_label_before(text, start, CORRESPONDENT_LABEL_RE, 20):
                yield Candidate(start, end, self.SCORE, False, "bic: correspondent account label")
