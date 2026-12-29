"""Kazakhstan identity documents: the ID card (удостоверение личности, жеке куәлік) and
the passport.

* **ID card**: a number of 9 digits, no check digit. Reported only under an ID card
  label directly before it ("Удостоверение личности № 012345678").
* **Passport**: ``N`` and 8 digits, ``N12345678``. The letter makes the shape rare
  enough to report without a label at a modest score; a passport label raises it, and
  only after one may a space follow the letter. Russian texts write "N" for "№": after
  the name of another document ("Договор N12345678", "заказ N12345678") the number is
  that document's.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar, Final

import regex

from engine.core.detection.entity_types import KZ_ID_CARD, KZ_PASSPORT
from engine.core.kazakh_latin import to_latin
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    context_pattern,
    has_label_before,
)
from engine.recognizers.common.vehicle import CERTIFICATE_LABEL_RE

__all__ = [
    "ID_CARD_LABELS",
    "ID_CARD_LABEL_RE",
    "KZ_PASSPORT_LABELS",
    "KzIdCardRecognizer",
    "KzPassportRecognizer",
]

_KAZAKH_ID_CARD_LABELS = ("жеке куәлік", "жеке куәлігі", "жеке куәліктің", "куәлік")
ID_CARD_LABELS: Final = (
    "удостоверение личности гражданина республики казахстан",
    "удостоверение личности гражданина рк",
    "удостоверение личности",
    "удостоверения личности",
    "удостоверени",
    "уд. личности",
    "уд. л.",
    "у/л",
    *_KAZAKH_ID_CARD_LABELS,
    # Kazakh in the Latin alphabet: "Jeke kýálik", "Jeke kuälık".
    *(to_latin(label, v).text for label in _KAZAKH_ID_CARD_LABELS for v in ("2021", "2018")),
    "id card",
    "identity card",
    "identification card",
    "national id",
)
KZ_PASSPORT_LABELS: Final = (
    "паспорт",
    "passport",
    "төлқұжат",
    *(to_latin("төлқұжат", v).text for v in ("2021", "2018")),
)
ID_CARD_LABEL_RE = context_pattern(ID_CARD_LABELS)
_PASSPORT_LABEL_RE = context_pattern(KZ_PASSPORT_LABELS)

# Documents whose number is written "N…" in Russian and English texts.
_OTHER_DOCUMENT_RE = context_pattern(
    (
        "договор", "контракт", "счет", "счёт", "заказ", "приказ", "накладн", "акт", "заявк",
        "исх", "вх", "дело", "протокол", "лицензи", "сертификат", "шарт", "бұйрық",
        "contract", "invoice", "order", "ref", "case", "license", "certificate",
    )
)  # fmt: skip
_NINE = regex.compile(r"(?<![0-9A-Za-z])[0-9]{9}(?![0-9A-Za-z])")
_PASSPORT = regex.compile(r"(?<![\w-])N(?P<space>[ \u00a0]?)[0-9]{8}(?![\w-])")
_LABEL_DISTANCE = 25  # "Удостоверение личности (новое) № …"


class KzIdCardRecognizer(DeterministicRecognizer):
    ENTITY = KZ_ID_CARD
    CONTEXT: ClassVar[tuple[str, ...]] = ID_CARD_LABELS
    SCORE: ClassVar[float] = 0.7

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _NINE.finditer(text):
            if has_label_before(text, match.start(), ID_CARD_LABEL_RE, _LABEL_DISTANCE):
                yield Candidate(*match.span(), self.SCORE, False, "id card: label and shape", False)


class KzPassportRecognizer(DeterministicRecognizer):
    ENTITY = KZ_PASSPORT
    CONTEXT: ClassVar[tuple[str, ...]] = KZ_PASSPORT_LABELS
    SCORE: ClassVar[float] = 0.6

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _PASSPORT.finditer(text):
            if has_label_before(text, match.start(), CERTIFICATE_LABEL_RE, _LABEL_DISTANCE):
                continue  # "Техпаспорт N12345678": a vehicle's
            if not has_label_before(text, match.start(), _PASSPORT_LABEL_RE, _LABEL_DISTANCE) and (
                match.group("space") or has_label_before(text, match.start(), _OTHER_DOCUMENT_RE)
            ):
                continue
            yield Candidate(*match.span(), self.SCORE, False, "passport: N and 8 digits")
