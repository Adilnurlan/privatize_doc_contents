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

A number without ``+`` directly after the label of another identifier ("Паспорт:",
"ИНН", "р/с", "Удостоверение личности №") is that identifier, not a phone.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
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
from engine.recognizers.common.vehicle import CERTIFICATE_LABEL_RE
from engine.recognizers.kazakh.id_documents import ID_CARD_LABELS
from engine.recognizers.kazakh.identifiers import BIN_LABELS, IIN_LABELS
from engine.recognizers.russian.identifiers import (
    ACCOUNT_LABELS,
    BIK_LABELS,
    CORRESPONDENT_LABELS,
    INN_LABELS,
    OGRN_LABELS,
    PASSPORT_LABELS,
    SNILS_LABELS,
)

__all__ = ["DEFAULT_PHONE_REGIONS", "PhoneRecognizer"]

DEFAULT_PHONE_REGIONS: tuple[str, ...] = ("KZ", "US", "GB")

# Words that name a phone number, not just any number ("номер", "сотрудник" do not).
_PHONE_LABELS = context_pattern(("тел", "phone", "tel", "mobile", "моб", "whatsapp", "ұялы"))
# Labels of other identifiers: "Паспорт: 4506 123456" is a valid Russian phone number
# and a passport. A number written without "+" right after one of them is not a phone.
_OTHER_LABELS = context_pattern(
    (
        *IIN_LABELS,
        *BIN_LABELS,
        *ID_CARD_LABELS,
        *PASSPORT_LABELS,
        *INN_LABELS,
        *SNILS_LABELS,
        *OGRN_LABELS,
        *ACCOUNT_LABELS,
        *CORRESPONDENT_LABELS,
        *BIK_LABELS,
    )
)
# A date with dots ("13.10.1964"): libphonenumber reads some as valid numbers.
_DOTTED_DATE = regex.compile(r"(0?[1-9]|[12]\d|3[01])\.(0?[1-9]|1[0-2])\.(?:\d{2}|\d{4})")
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
        taken: list[tuple[int, int]] = []  # sorted, without overlaps
        breaks = [m.start() for m in _WRAP.finditer(text)]
        texts = [text]
        if breaks:
            # Same length, so offsets stay valid ("\r\n" becomes two spaces). Only
            # numbers across a break are taken from it: joining lines can also spoil a
            # number that ends a line ("+7 701 123 45 67\n2 copies").
            texts.append(_joined(text, breaks))
            if len(breaks) > 1:
                # A number under the wrapped one ("+7 701 123 45\n67\n450000", a column
                # of a table) would join it too, and the whole is no number. With every
                # other break joined, one of the two texts joins a break and not the next.
                texts += [_joined(text, breaks[::2]), _joined(text, breaks[1::2])]
        for region in self.regions:
            for source in texts:
                matcher = phonenumbers.PhoneNumberMatcher(
                    source, region, leniency=phonenumbers.Leniency.VALID
                )
                for match in matcher:
                    if source is not text and not (
                        _breaks_inside(breaks, match.start, match.end)
                        and (
                            match.raw_string.startswith("+")
                            or (
                                region == self.regions[0]
                                and has_label_before(text, match.start, _PHONE_LABELS)
                            )
                        )
                    ):
                        continue
                    if _overlaps_taken(taken, match.start, match.end):
                        continue
                    if _DOTTED_DATE.fullmatch(match.raw_string):
                        continue
                    if not match.raw_string.startswith("+") and has_label_before(
                        text, match.start, _OTHER_LABELS
                    ):
                        continue
                    if not match.raw_string.startswith("+") and has_label_before(
                        text, match.start, CERTIFICATE_LABEL_RE
                    ):
                        continue
                    insort(taken, (match.start, match.end))
                    yield Candidate(match.start, match.end, self.SCORE, True, "phone: valid number")


def _joined(text: str, breaks: Sequence[int]) -> str:
    """The text with spaces for the line breaks at these places, as long as before."""
    pieces: list[str] = []
    position = 0
    for start in breaks:
        end = start + (2 if text.startswith("\r\n", start) else 1)
        pieces += (text[position:start], " " * (end - start))
        position = end
    return "".join((*pieces, text[position:]))


def _breaks_inside(breaks: list[int], start: int, end: int) -> bool:
    """Whether a line break of the sorted ``breaks`` lies strictly inside the span."""
    index = bisect_right(breaks, start)
    return index < len(breaks) and breaks[index] < end


def _overlaps_taken(taken: list[tuple[int, int]], start: int, end: int) -> bool:
    """Whether the span overlaps one of ``taken``: sorted spans that do not overlap, so
    only the last one starting before ``end`` can."""
    index = bisect_left(taken, (end, -1)) - 1
    return index >= 0 and taken[index][1] > start
