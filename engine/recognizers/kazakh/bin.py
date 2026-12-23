"""Kazakhstan Business Identification Number (БИН / БСН / BIN).

Structure, 12 digits: ``YYMM T A SSSSS K``

* ``YYMM`` year and month of registration;
* ``T`` type: 4 resident legal entity, 5 non-resident, 6 individual entrepreneur in joint
  entrepreneurship;
* ``A`` attribute: 0 head office, 1 branch, 2 representative office, 3 peasant farm;
* ``SSSSS`` serial number;
* ``K`` check digit, computed as for the IIN
  (:mod:`engine.recognizers.kazakh.identifiers`).

A BIN identifies an organization, not a person. A sole entrepreneur (ИП) has no BIN of
their own: the owner's IIN is used instead, so "БИН: <a valid IIN>" is reported as an
IIN, which it is.

The check-digit rule is published for the IIN; that BINs use it too was checked on real,
public BINs, not on the text of the 2023 rules (not available offline). Labels, typing
by shape and the lost leading zero: :mod:`engine.recognizers.kazakh.identifiers`.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

from engine.core.detection.entity_types import KZ_BIN
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.kazakh.identifiers import (
    BIN_LABELS,
    ID_LABELS,
    kz_check_digit,
    lost_leading_zero,
    russian_label_closer,
    twelve_digits,
)

__all__ = ["BIN_TYPE_DIGITS", "KzBinRecognizer", "is_bin_shaped", "is_valid_bin"]

BIN_TYPE_DIGITS = "456"
_ATTRIBUTE_DIGITS = "0123"


def is_bin_shaped(value: str) -> bool:
    """12 digits whose 5th digit is a BIN type. An IIN has a day there (0..3)."""
    return len(value) == 12 and value.isascii() and value.isdigit() and value[4] in BIN_TYPE_DIGITS


def is_valid_bin(value: str) -> bool:
    if not is_bin_shaped(value) or value[5] not in _ATTRIBUTE_DIGITS:
        return False
    if not 1 <= int(value[2:4]) <= 12:
        return False
    return kz_check_digit(value[:11]) == int(value[11])


class KzBinRecognizer(DeterministicRecognizer):
    ENTITY = KZ_BIN
    CONTEXT: ClassVar[tuple[str, ...]] = BIN_LABELS
    VALID_SCORE: ClassVar[float] = 0.85
    # An 11-digit cell that is a valid BIN with its leading zero put back.
    LOST_ZERO_SCORE: ClassVar[float] = 0.6
    # BIN-shaped, checksum or month wrong, an IIN or BIN label directly before it.
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def find(self, text: str) -> Iterable[Candidate]:
        for start, end, value in twelve_digits(text):
            if russian_label_closer(text, start):
                continue  # a Russian ИНН: engine.recognizers.russian.inn
            if is_valid_bin(value):
                yield Candidate(start, end, self.VALID_SCORE, True, "bin: structure and checksum")
            elif is_bin_shaped(value) and has_label_before(text, start, ID_LABELS):
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="bin: invalid checksum or month, IIN or BIN label before it",
                    context_boost=False,
                )
        eleven = lost_leading_zero(text)
        if eleven and is_valid_bin("0" + text[eleven[0] : eleven[1]]):
            yield Candidate(*eleven, self.LOST_ZERO_SCORE, True, "bin: leading zero lost")
