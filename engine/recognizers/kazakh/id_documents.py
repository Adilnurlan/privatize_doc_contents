"""Kazakhstan identity documents: the ID card (удостоверение личности, жеке куәлік) and
the passport.

* **ID card**: a number of 9 digits, no check digit, a zero first. ADR 0040. Reported
  after an ID card's label ("Удостоверение личности № 012345678", "уд. личн.", "жеке
  куәлік"), written together or in groups; and after the label with the date of issue or
  who issued it in between ("удостоверение личности, выданное МВД РК 12.03.2019, №
  012345678"). Labels that are also other words ("УЛ", "Документ", "ID") count right
  before the number only. Where a document names such a card anywhere,
  :func:`find_far_id_numbers` finds every number of the shape: a form or a table without
  lines puts the label far from the number.
* **Passport**: ``N`` and 8 digits, ``N12345678``. The letter makes the shape rare
  enough to report without a label at a modest score; a passport label raises it, and
  only after one may a space follow the letter. Russian texts write "N" for "№": after
  the name of another document ("Договор N12345678", "заказ N12345678") the number is
  that document's.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from typing import ClassVar, Final

import regex

from engine.core.detection.entity_types import KZ_ID_CARD, KZ_PASSPORT
from engine.core.kazakh_latin import to_latin
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    context_pattern,
    has_barrier,
    has_label_before,
    label_gap,
)
from engine.recognizers.common.dates import find_dates
from engine.recognizers.common.vehicle import CERTIFICATE_LABEL_RE

__all__ = [
    "ID_CARD_LABELS",
    "ID_CARD_LABEL_RE",
    "KZ_PASSPORT_LABELS",
    "KzIdCardRecognizer",
    "KzPassportRecognizer",
    "find_far_id_numbers",
    "find_id_numbers",
    "has_id_card_shape",
    "is_document_title",
    "is_id_card_title",
    "names_id_card",
    "names_other_number",
]

_KAZAKH_ID_CARD_LABELS = ("жеке куәлік", "жеке куәлігі", "жеке куәліктің", "куәлік")
ID_CARD_LABELS: Final = (
    "удостоверение личности гражданина республики казахстан",
    "удостоверение личности гражданина рк",
    "удостоверение личности",
    "удостоверения личности",
    "удост",
    "уд. личности",
    "уд. личн",
    "уд. л.",
    "у/л",
    "документ, удостоверяющий личность",
    "документ удостоверяющий личность",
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
# Kazakh words as people type them: "ə" or "a" for "ә", "i" or "и" for "і", "к" for "қ".
_KUALIK = r"[кk]у[әəаa]л[іiи][кқгғ]\p{L}*"
# "удост-ие", "удостовере-\nние": a word written short, or cut at the end of a line.
_CUT = r"(?:[-–—](?:[^\S\n]{0,3}\n\s{0,3})?\p{L}+)?"
# Whose it is: "гражданина РК", "гр-на Республики Казахстан", "ҚР азаматының".
_CITIZEN = (
    r"(?:[\s,.]{1,3}(?:гражд\w*|граж|гр)(?:[-–—]\p{L}+)?\.?)?"
    r"(?:[\s,.]{0,3}(?<!\w)(?:РК|ҚР|Респ\w*\.?\s+Казахстан\w*)(?!\w))?(?:\s+азаматы\p{L}*)?"
)
ID_CARD_LABEL_RE: Final = regex.compile(
    r"(?<!\w)(?:"
    rf"удост\w*{_CUT}\.?(?:\s*/?\s*личн\w*\.?)?"
    r"|уд[-–—]\p{L}{1,4}(?:\s*личн\w*\.?)?"
    r"|уд\.?\s*/?\s*лич\w*\.?"
    r"|уд\.\s*л\.?(?!\w)"
    r"|у\s?/\s?л(?!\w)|у\.\s?л\.?(?!\w)|удл(?!\w)"
    r"|(?:документ\w*,?\s+)?удостоверяющ\w+\s+личность"
    rf"|(?:жеке\s+(?:бас\w*\s+)?)?{_KUALIK}"
    # "Jeke kýálik" without its accents, as people type it and OCR reads it.
    r"|(?:zh|j)eke\s+k[uúyýūw]{1,2}[aáäə]l[iıí][kgǵğ]\p{L}*"
    r"|жеке\s+бас\w*\s+к[ууүұ][әəаa]ланд\p{L}*\s+[құқук]+жат\p{L}*"
    r"|(?:(?:national|personal)\s+)?(?:id|identity|identification)\s+(?:card|document)s?"
    r"|national\s+id(?:\s+(?:card|number|no))?(?!\w)|personal\s+id(?!\w)"
    + "".join(
        "|" + r"\s+".join(regex.escape(word) for word in to_latin(label, v).text.split())
        for label in _KAZAKH_ID_CARD_LABELS
        for v in ("2021", "2018")
    )
    + rf"){_CITIZEN}",
    regex.IGNORECASE,
)
# Also a street, any document, any identifier: right before the number only.
_SHORT_LABEL_RE = regex.compile(
    r"(?<!\w)(?:ул|уд|(?:номер\w*\s+|№\s?)?документ\w*|құжат\w*|id|document)"
    rf"(?!\w){_CITIZEN}(?:\s+(?:номер\w*|нөмірі|number|no)(?!\w))?",
    regex.IGNORECASE,
)
_PASSPORT_LABEL_RE = context_pattern(KZ_PASSPORT_LABELS)

# Documents whose number is written "N…" in Russian and English texts.
_OTHER_DOCUMENT_RE = context_pattern(
    (
        "договор", "контракт", "счет", "счёт", "заказ", "приказ", "накладн", "акт", "заявк",
        "исх", "вх", "дело", "протокол", "лицензи", "сертификат", "шарт", "бұйрық",
        "contract", "invoice", "order", "ref", "case", "license", "certificate",
    )
)  # fmt: skip
# Numbers of something else, in whose place no ID card's is. Not "Актобе" nor "дел".
_OTHER_NUMBER_RE = regex.compile(
    r"(?<!\w)(?:"
    r"(?:договор|контракт|сч[её]т|заказ|приказ|распоряжени|накладн|заявк|протокол|лицензи|"
    r"сертификат|свидетельств|доверенност|полис|парти|артикул|квитанци|плат[её]ж|телефон|"
    r"мобильн|факс|паспорт|тех\.?\s?паспорт|сумм|шарт|бұйры|төлқұжат|шот|сенімхат|"
    r"contract|invoice|order|license|certificate|account|phone|fax|passport|batch|amount)\w*"
    r"|(?:акт|чек|код)(?:а|у|ом|е|ы|ов)?|дел[оау]|сч|исх|вх|тел|моб|бик|кпп|окпо|октмо|оквэд|инн|"
    r"рнн|иин|жсн|бин|бсн|снилс|огрн|р/с|к/с|иик|кбе|ref|case|tel|code|bic|swift|iban|iin|bin"
    r")(?!\w)",
    regex.IGNORECASE,
)
# Who issues ID cards in Kazakhstan: the ministry of internal affairs, once that of justice.
_ISSUER_RE = regex.compile(
    r"(?<!\w)(?:МВД|МЮ|ІІМ|IIM)(?!\w)|(?i:министерств\w*\s+(?:внутренних\s+дел|юстиции)"
    r"|ішкі\s+істер\s+министрлі\p{L}*|кем\s+(?:и\s+когда\s+)?выдан\w*"
    r"|ministry\s+of\s+(?:internal\s+affairs|justice))"
)
_S = r"[ \u00a0\u2009\u202f]"
# Or a line break, where a paragraph goes on: only between the groups people write.
_GAP = rf"(?:{_S}|{_S}?\r?\n(?=\d))"
# "№ 012345678", also "N012345678" and "012345678МВД".
_NINE = regex.compile(
    r"(?:(?<![0-9A-Za-z])|(?<=(?<![0-9A-Za-z])N)|(?<=(?<![0-9A-Za-z])No))"
    r"[0-9]{9}(?![0-9A-Za-z])"
)
# "0123 45678", "012-345-678", "0 1 2 3 4 5 6 7 8": a digit in each box of a form.
_NINE_IN_GROUPS = regex.compile(
    rf"(?<![\w+])(?<!\d[-.,/:]|\d{_S})\d(?:(?:{_S}|-)?\d){{8}}(?!\w|[.,/:-]\d)"
    # A date may follow, no other digits.
    rf"(?!{_S}\d(?!\d?\.\d\d?\.))"
)
# As those of ID cards are, but for "000000123": the number of a bill in 1C.
_SHAPE = regex.compile(r"0(?!000)[0-9]{8}")
# The same in the groups people write, not "0 10 20 30 40"; a sum has no zero first.
_SHAPE_IN_GROUPS = regex.compile(
    rf"0(?:\d{{2}}(?:(?:{_GAP}\d{{3}}){{2}}|(?:-\d{{3}}){{2}})"
    rf"|\d{{3}}(?:{_GAP}|-)\d{{5}}|\d{{2}}(?:{_GAP}|-)\d{{6}}|\d(?:{_GAP}|-)\d{{7}})"
)
# "012345678.5", not "012345678,12.03.2019".
_DECIMAL = regex.compile(r"(?<=\d[.,])\d+|\d+[.,]\d{1,2}(?![\d.])")
_GROUPS_OVER_LINES = regex.compile(
    rf"(?<![\w+])(?<!\d[-.,/:]|\d\s)(?=[\d \u00a0]{{2,9}}\r?\n)"
    rf"{_SHAPE_IN_GROUPS.pattern}(?![\w-]|[.,/:]\d)"
)
_NUMBER_SIGN = regex.compile(r"(?:№|(?<!\w)(?:N[oо]?|номер\w*|нөмірі|number))\W{0,3}$", regex.I)
_PASSPORT = regex.compile(r"(?<![\w-])N(?P<space>[ \u00a0]?)[0-9]{8}(?![\w-])")
_LABEL_DISTANCE = 25  # "Удостоверение личности (новое) № …"
_SHORT_LABEL_DISTANCE = 5  # "УЛ № …"
_ISSUE_DISTANCE = 160  # "…, выданное Министерством внутренних дел РК от 12.03.2019 года за № …"
# The end of a line, or of a cell of a CSV file.
_CELL_END = regex.compile(r"[\r\n;\t]|,(?=\S)")
_BLANK_LINE = regex.compile(r"\n[^\S\n]*\n")


class KzIdCardRecognizer(DeterministicRecognizer):
    ENTITY = KZ_ID_CARD
    CONTEXT: ClassVar[tuple[str, ...]] = ID_CARD_LABELS
    SCORE: ClassVar[float] = 0.7

    def __init__(self, supported_language: str = "en", *, structured_only: bool = False) -> None:
        """``structured_only``: only nine digits together, after a label that is nothing
        else on their line, for reading an output: a title of a table is the line before
        the number of an order there, and the XML of an office file is read too."""
        super().__init__(supported_language)
        self._structured_only = structured_only

    def find(self, text: str) -> Iterable[Candidate]:
        for start, end in find_id_numbers(text):
            if self._structured_only:
                line = _CELL_END.split(text[max(0, start - _ISSUE_DISTANCE) : start])[-1]
                if end - start == 9 and _is_labelled(line, len(line)):
                    yield Candidate(start, end, self.SCORE, False, "id card: label, line", False)
                continue
            reason = self._reason(text, start, end)
            if reason is not None:
                yield Candidate(start, end, self.SCORE, False, f"id card: {reason}", False)

    @staticmethod
    def _reason(text: str, start: int, end: int) -> str | None:
        together = end - start == 9
        signed = _NUMBER_SIGN.search(text[max(0, start - 12) : start]) is not None
        if not together and text[start] != "0" and not signed:
            return None  # "100 000 000": a sum
        if _is_labelled(text, start):
            return "label and shape"
        shaped = _SHAPE.fullmatch(text, start, end) is not None
        if shaped and has_label_before(text, start, _SHORT_LABEL_RE, _SHORT_LABEL_DISTANCE):
            return "short label"
        if together and (shaped or signed) and _is_issued(text, start):
            return "label, issue"
        return None


def find_id_numbers(text: str) -> list[tuple[int, int]]:
    """Where nine digits stand, together or in groups: any number of nine digits."""
    spans = [m.span() for m in _NINE.finditer(text)]
    for pattern in (_NINE_IN_GROUPS, _GROUPS_OVER_LINES):
        taken = sorted(spans)
        for match in pattern.finditer(text):
            at = bisect_left(taken, match.span())
            before = at > 0 and taken[at - 1][1] > match.start()
            if not before and (at == len(taken) or taken[at][0] >= match.end()):
                spans.append(match.span())
    return sorted(spans)


def has_id_card_shape(text: str) -> bool:
    """Whether nine digits together in ``text`` look like an ID card's."""
    return any(_SHAPE.fullmatch(m.group()) for m in _NINE.finditer(text))


def _is_labelled(text: str, start: int) -> bool:
    """Whether an ID card's label is before a number, and no other number's after it."""
    gap = label_gap(text, start, ID_CARD_LABEL_RE, _LABEL_DISTANCE)
    if gap is None:
        return False
    other = label_gap(text, start, _OTHER_NUMBER_RE, _LABEL_DISTANCE)
    return other is None or gap <= other


def _is_issued(text: str, start: int) -> bool:
    """Whether a number follows an ID card's label with only its issue in between: dates
    and who issued it, no other number and no other document."""
    left = text[max(0, start - _ISSUE_DISTANCE) : start].replace("\r\n", "\n")
    labels = [m.end() for m in ID_CARD_LABEL_RE.finditer(left)]
    if not labels:
        return False
    gap = left[labels[-1] :]
    if _BLANK_LINE.search(gap) or _OTHER_NUMBER_RE.search(gap):
        return False
    for date in reversed(find_dates(gap)):
        gap = gap[: date.start] + gap[date.end :]
    return not has_barrier(gap)


# --- Titles of columns and of a form's fields ----------------------------------------------

# What may stand in a title next to the label: "№ уд. личности, кем и когда выдано".
_TITLE_WORDS = regex.compile(
    r"(?:номер\w*|серия|серии|и|или|дата|выдач\w+|выдан\w*|кем|когда|орган\w*|выдавш\w+|"
    r"срок\w*|действия|действительн\w+|до|от|данные|реквизиты|рк|республики|казахстан|"
    r"гражданина|паспорт\w*|нөмірі|күні|берілген|кім|қашан|берген|және|"
    r"n|no|number|and|or|date|issued?|of|by|the|passport)",
    regex.IGNORECASE,
)
_WORD = regex.compile(r"\w+")
_DOCUMENT_TITLE = regex.compile(
    r"\W*(?:(?:номер|серия\s+и\s+номер|№)\s*документа|құжат\w*\s+нөмірі|"
    r"document\s+(?:number|no))\W*",
    regex.IGNORECASE,
)


def is_id_card_title(text: str) -> bool:
    """Whether a cell is the title of ID cards' numbers and says nothing else."""
    label = ID_CARD_LABEL_RE.search(text)
    if label is None or len(text) > 150:
        return False
    rest = ID_CARD_LABEL_RE.sub(" ", text)
    return all(_TITLE_WORDS.fullmatch(word) for word in _WORD.findall(rest))


def is_document_title(text: str) -> bool:
    """ "Номер документа": a person's, or a bill's; the shape of the number tells."""
    return _DOCUMENT_TITLE.fullmatch(text) is not None


def names_id_card(text: str) -> bool:
    """Whether ``text`` names an ID card, or who issues them."""
    return ID_CARD_LABEL_RE.search(text) is not None or _ISSUER_RE.search(text) is not None


def names_other_number(text: str) -> bool:
    """Whether a title is of another kind of number: "БИК", "№ заказа"."""
    return (
        len(text) <= 60
        and not any(c.isdigit() for c in text)
        and _OTHER_NUMBER_RE.search(text) is not None
        and ID_CARD_LABEL_RE.search(text) is None
    )


# --- Far from the label --------------------------------------------------------------------


def find_far_id_numbers(texts: Sequence[str]) -> list[tuple[int, int, int]]:
    """``(text, start, end)`` of every number of an ID card's shape, when an ID card or
    who issues it is named anywhere in ``texts``; but not after the label of something
    else ("заказ 012345678")."""
    if not any(names_id_card(text) for text in texts):
        return []
    return [
        (number, start, end)
        for number, text in enumerate(texts)
        for start, end in find_id_numbers(text)
        if (_SHAPE.fullmatch(text, start, end) or _SHAPE_IN_GROUPS.fullmatch(text, start, end))
        and not _DECIMAL.match(text, start)
        and not has_label_before(text, start, _OTHER_NUMBER_RE)
    ]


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
