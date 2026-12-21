"""Phone numbers, parsed and validated with ``phonenumbers`` (offline metadata).

The default region decides how numbers written without ``+`` are read. With ``KZ`` the
domestic forms ``8 701 123 45 67`` and ``8 (727) 250-00-00`` are understood; Russian
domestic numbers resolve correctly too because Kazakhstan and Russia share the +7 plan.
Numbers written with ``+`` are recognized whatever the region list is.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import ClassVar

import phonenumbers

from engine.core.detection.entity_types import PHONE_NUMBER
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = ["DEFAULT_PHONE_REGIONS", "PhoneRecognizer"]

DEFAULT_PHONE_REGIONS: tuple[str, ...] = ("KZ", "US", "GB")


class PhoneRecognizer(DeterministicRecognizer):
    ENTITY = PHONE_NUMBER
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "phone",
        "tel",
        "mobile",
        "cell",
        "call",
        "whatsapp",
        "тел",
        "моб",
        "сот",
        "номер",
        "звон",
        "контакт",
        "ұялы",
        "байланыс",
        "қоңырау",
    )
    SCORE: ClassVar[float] = 0.75

    def __init__(
        self,
        supported_language: str = "en",
        regions: Sequence[str] = DEFAULT_PHONE_REGIONS,
    ) -> None:
        self.regions = tuple(regions)
        super().__init__(supported_language=supported_language)

    def find(self, text: str) -> Iterable[Candidate]:
        # Regions are tried in order and earlier regions win: a later region must not
        # re-read part of a number already found ("(727) 250-00-00" inside the Almaty
        # number "8 (727) 250-00-00" is also a valid US number).
        taken: list[tuple[int, int]] = []
        for region in self.regions:
            matcher = phonenumbers.PhoneNumberMatcher(
                text, region, leniency=phonenumbers.Leniency.VALID
            )
            for match in matcher:
                if any(match.start < end and start < match.end for start, end in taken):
                    continue
                taken.append((match.start, match.end))
                yield Candidate(match.start, match.end, self.SCORE, True, "phone: valid number")
