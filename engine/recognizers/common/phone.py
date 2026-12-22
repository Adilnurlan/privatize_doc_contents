"""Phone numbers, parsed and validated with ``phonenumbers`` (offline metadata).

The default region decides how numbers written without ``+`` are read. With ``KZ`` the
domestic forms ``8 701 123 45 67`` and ``8 (727) 250-00-00`` are understood; Russian
domestic numbers resolve correctly too because Kazakhstan and Russia share the +7 plan.
Numbers written with ``+`` are recognized whatever the region list is.

A ``+`` number may be broken over two lines (a PDF line wraps inside it,
``+7 775\n123 45 67``): one line break between digit groups reads as a space. Without
``+`` only directly after a phone label ("тел. 8 777 412 09\n63") and read in the first
region, as the end of one line and the start of the next are too often different numbers
("2025\n100 000").
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import ClassVar

import phonenumbers
import regex

from engine.core.detection.entity_types import PHONE_NUMBER
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    context_pattern,
    has_label_before,
)

__all__ = ["DEFAULT_PHONE_REGIONS", "PhoneRecognizer"]

DEFAULT_PHONE_REGIONS: tuple[str, ...] = ("KZ", "US", "GB")

# Words that name a phone number, not just any number ("номер", "сотрудник" do not).
_PHONE_LABELS = context_pattern(("тел", "phone", "tel", "mobile", "моб", "whatsapp", "ұялы"))
# One line break between digit groups, with spaces around it (not a blank line).
_WRAP = regex.compile(r"(?<=\d[ \t]*)\r?\n(?=[ \t]*[\d(])")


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
        breaks = [m.start() for m in _WRAP.finditer(text)]
        texts = [text]
        if breaks:
            # Same length, so offsets stay valid ("\r\n" becomes two spaces). Only
            # numbers across a break are taken from it: joining lines can also spoil a
            # number that ends a line ("+7 701 123 45 67\n2 copies").
            texts.append(_WRAP.sub(lambda m: " " * len(m.group()), text))
        for region in self.regions:
            for source in texts:
                matcher = phonenumbers.PhoneNumberMatcher(
                    source, region, leniency=phonenumbers.Leniency.VALID
                )
                for match in matcher:
                    if source is not text and not (
                        any(match.start < b < match.end for b in breaks)
                        and (
                            match.raw_string.startswith("+")
                            or (
                                region == self.regions[0]
                                and has_label_before(text, match.start, _PHONE_LABELS)
                            )
                        )
                    ):
                        continue
                    if any(match.start < end and start < match.end for start, end in taken):
                        continue
                    taken.append((match.start, match.end))
                    yield Candidate(match.start, match.end, self.SCORE, True, "phone: valid number")
