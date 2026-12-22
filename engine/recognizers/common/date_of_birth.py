"""Dates of birth: a date with a birth label next to it.

A date is personal data when it is someone's birth date, and nothing in the date itself
says so: contract, invoice and log dates look the same. So a date counts only with a
label close before it ("Дата рождения:", "DOB", within 20 characters; a verb, "родился",
"born", within 30; "birthday", "туған күні" right before it) or right after it ("г.р.",
"года рождения", "ж.т."; the Kazakh verb "туған" within 30), with no digit in between
and on the same line, or on the line before for a label ending it. A plural label
("Даты рождения детей:") labels every date of the list after it. A year alone counts
only with a label right next to it ("1998 г.р.", "год рождения: 1998", "born in 1998",
"1998 жылы туған"). Dates after today are never dates of birth.

Dates without a label are not reported; the analysis warns how many there were. A date
that equals the birth date in a detected IIN, or a detected date of birth written
another way, is linked to it after detection
(:mod:`engine.core.detection.birth_dates`).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import ClassVar

import regex

from engine.core.detection.entity_types import DATE_OF_BIRTH
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    has_barrier,
    has_label_after,
    has_label_before,
    label_regex,
    same_line_after,
)
from engine.recognizers.common.dates import MIN_YEAR, find_dates, find_month_years

__all__ = ["DateOfBirthRecognizer", "is_birth_label"]

# Labels are whole words or phrases: "рожден" must not match "о рождении" (a birth
# certificate's issue date is not a birth date), "born" not "first-born", "туған" not
# "туған-туыстар" (relatives). A dot in a label may be followed by spaces ("г.р" is
# also "г. р"), and a space matches any whitespace, a line break included.
NOUN_LABELS: tuple[str, ...] = (
    # ru
    "дата рождения",
    "дата и место рождения",
    "дата, место рождения",
    "дата/место рождения",
    "дата рожд",
    "день рождения",
    "год рождения",
    "год рожд",
    "число, месяц, год рождения",
    "год и место рождения",
    "год, место рождения",
    "д.р.",
    "д/р",
    # kk
    "туған күні",
    "туған жылы",
    "туған күні мен жылы",
    "туған күні, айы, жылы",
    "туған күні мен жері",
    "туған жері мен күні",
    "туылған күні",
    "туылған жылы",
    # en
    "date of birth",
    "date and place of birth",
    "birth date",
    "birthdate",
    "birth year",
    "year of birth",
    "birthday",
    "dob",
    "d.o.b",
)
# A list: "Даты рождения детей: 13.03.2010, 14.04.2012" labels every date in it.
PLURAL_LABELS: tuple[str, ...] = (
    "даты рождения",
    "годы рождения",
    "туған күндері",
    "туған жылдары",
    "dates of birth",
    "birth dates",
    "years of birth",
)
# Labels of the day, not the year: a year alone after them is a celebration ("Birthday
# party 2024", "туған күні 2024 жылы тойланды"). They label only a date right after them
# ("Birthday: 13.03.1998", "my birthday is on 13 March 1998"), not one later in the
# sentence ("The birthday campaign ran from 01.03.2024", "Happy birthday! Sent 12.05.2024").
DAY_LABELS: frozenset[str] = frozenset({"день рождения", "birthday", "туған күні"})
# A verb may be further from its date: "родился в г. Алматы 13 марта 1998". Kazakh
# puts the verb after the date, so "туған" before a date is not a label: "...қаласында
# туған, 2017 жылдан бері..." is the start of a new clause.
VERB_LABELS: tuple[str, ...] = (
    "родился",
    "родилась",
    "рожден",
    "рождён",
    "рождена",
    "рождённый",
    "born",
)
AFTER_LABELS: tuple[str, ...] = (
    "г.р",
    "г/р",
    "г.рожд",
    "г.рождения",
    "года рожд",
    "года рождения",
    "ж.т",
)
# Kazakh puts the verb last: "1995 жылы 4 мамырда Шымкент қаласында туған", "Мен 1995
# жылы 4 мамырда дүниеге келдім".
AFTER_VERBS: tuple[str, ...] = (
    "туған",
    "туылған",
    "туылды",
    "туылдым",
    "тудым",
    "дүниеге келген",
    "дүниеге келді",
    "дүниеге келдім",
)

NOUN_DISTANCE = 20
VERB_DISTANCE = 30
AFTER_DISTANCE = 8
YEAR_DISTANCE = 15


def _alternatives(words: Iterable[str]) -> str:
    return "|".join(label_regex(w) for w in sorted(set(words), key=len, reverse=True))


# Not part of a longer word or a hyphenated one ("first-born", "туған-туыстар"); a hyphen
# before a digit is a separator ("Дата рождения-13.03.1998").
_START = r"(?<!\w|\w-)"
_END = r"(?!\w|-\p{L})"


def _words(words: Iterable[str], guard: str = _END) -> regex.Pattern[str]:
    return regex.compile(rf"{_START}(?:{_alternatives(words)}){guard}", regex.IGNORECASE)


# "г.р" but not "г. р/с" (a bank account) or "г.р.н." (a vehicle number).
_AFTER_GUARD = r"(?![\w/]|-\p{L}|\.\w)"
# "туған" is the adjective "native" or starts the next field before a noun: "туған
# күні" (birthday; "Туған күні:"), "туған жері" (birthplace), "туған жер, ауыл, тіл".
_NOT_A_VERB = _END + r"(?!\s+(?:күн|жер|ауыл|қала|тіл|ел|үй|бауыр|туыс|өлке)\p{L}*)"

_NOUNS = _words(set(NOUN_LABELS + PLURAL_LABELS) - DAY_LABELS)
_PLURALS = _words(PLURAL_LABELS)
_BLANK_LINE = regex.compile(r"\n[^\S\n]*\n")
# A day label, then at most a colon or dash, "is (on)", a format hint in brackets, or a
# line break, and the date.
_DAY_BEFORE = regex.compile(
    rf"{_START}(?:{_alternatives(DAY_LABELS)}){_END}"
    r"[^\S\r\n]*(?:\([^()\d\r\n]{1,60}\)[^\S\r\n]*)?(?:[:=—–-][^\S\r\n]*)?"
    r"(?:(?:is|was)[^\S\r\n]+(?:on[^\S\r\n]+)?)?(?:(?:\r\n|\r|\n)[^\S\r\n]*)?$",
    regex.IGNORECASE,
)
# Between two dates of a list: "13.03.2010, 14.04.2012", "13.03.2010 г. и 14.04.2012",
# "13 марта 2010 года, …", "13.03.2010 (son), 14.04.2012".
_LIST_GAP = regex.compile(
    r"(?:\s*(?:(?:г|гг|ж)\.|года|году|жылы|жылғы))?(?:\s*\([^()\d\r\n]{1,40}\))?"
    r"\s*(?:[,;]\s*(?:(?:и|and|және)\s+)?|(?:и|and|және)\s+)",
    regex.IGNORECASE,
)
_VERBS = _words(VERB_LABELS)
_AFTER = _words(AFTER_LABELS, _AFTER_GUARD)
_AFTER_VERBS = _words(AFTER_VERBS, _NOT_A_VERB)
# Not part of a longer number, a decimal, a range or a date ("1,1998", "1997-1998");
# after a comma is fine ("Иванов,1998 г.р.").
_YEAR = regex.compile(r"(?<!\d|\d[.,/-]|[./-])(\d{4})(?![\d]|[.,/-]\d)")
# A year alone takes a verb only right next to it: "born in 1998", "родился в 1998 году",
# "2019 жылы туған"; never "born out of a 2019 merger". Same line only.
_YEAR_VERB_BEFORE = regex.compile(
    rf"{_START}(?:родился|родилась|рожд[её]н[аы]?|born)[^\S\r\n]+(?:(?:в|in)[^\S\r\n]+)?$",
    regex.IGNORECASE,
)
_YEAR_AFTER = regex.compile(
    rf"^[^\S\r\n]*(?:(?:{_alternatives(AFTER_LABELS)}){_AFTER_GUARD}"
    rf"|(?:(?:жылы|ж\.)[^\S\r\n]*)?(?:{_alternatives(AFTER_VERBS)}){_NOT_A_VERB})",
    regex.IGNORECASE,
)
# Between a date and a Kazakh verb after it: a clause or field ends at these.
_CLAUSE_END = regex.compile(r"[.;:!?]")
# "ж.", "г.", "қ." (қаласы) are abbreviations inside the clause, not its end.
_ABBREVIATION = regex.compile(r"(?<!\w)\p{L}{1,3}\.")


# A whole paragraph that is only a label: "Год рождения:", "Дата рождения (дд.мм.гггг)".
_LABEL_ONLY = regex.compile(
    rf"\s*{_START}(?:{_alternatives(NOUN_LABELS + PLURAL_LABELS)}){_END}"
    r"\s*(?:\([^()\d\r\n]{1,60}\)\s*)?[:—–-]?\s*",
    regex.IGNORECASE,
)


def is_birth_label(text: str) -> bool:
    """Whether ``text`` is a birth label and nothing else."""
    return _LABEL_ONLY.fullmatch(text) is not None


def _verb_after(text: str, end: int) -> bool:
    right = same_line_after(text, end, VERB_DISTANCE + 40)
    found = _AFTER_VERBS.search(right)
    if found is None or found.start() > VERB_DISTANCE:
        return False
    gap = _ABBREVIATION.sub("", right[: found.start()])
    return not has_barrier(gap) and _CLAUSE_END.search(gap) is None


def _day_label_before(text: str, start: int) -> bool:
    found = _DAY_BEFORE.search(text[max(0, start - 100) : start])
    return found is not None and _BLANK_LINE.search(found.group()) is None


def _date_labelled(text: str, start: int, end: int) -> bool:
    return (
        has_label_before(text, start, _NOUNS, NOUN_DISTANCE)
        or _day_label_before(text, start)
        or has_label_before(text, start, _VERBS, VERB_DISTANCE)
        or has_label_after(text, end, _AFTER, AFTER_DISTANCE)
        or _verb_after(text, end)
    )


def _year_labelled(text: str, start: int, end: int) -> bool:
    return (
        has_label_before(text, start, _NOUNS, YEAR_DISTANCE)
        or _YEAR_VERB_BEFORE.search(text[max(0, start - 30) : start]) is not None
        or _YEAR_AFTER.match(same_line_after(text, end, 60)) is not None
    )


class DateOfBirthRecognizer(DeterministicRecognizer):
    ENTITY = DATE_OF_BIRTH
    CONTEXT: ClassVar[tuple[str, ...]] = NOUN_LABELS + PLURAL_LABELS + VERB_LABELS
    SCORE: ClassVar[float] = 0.85
    # A year, or a month and a year: less than a date, and more often a false match.
    YEAR_SCORE: ClassVar[float] = 0.6

    def __init__(
        self,
        supported_language: str = "en",
        today: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self._today = today
        super().__init__(supported_language=supported_language)

    def find(self, text: str) -> Iterable[Candidate]:
        today = self._today()
        dates = find_dates(text, self._today)
        month_years = find_month_years(text, dates)
        items: list[_Item] = []
        for date in dates:
            past = date.value <= today or (
                date.alternative is not None and date.alternative <= today
            )
            items.append(
                _Item(
                    date.start, date.end, "date", past, _date_labelled(text, date.start, date.end)
                )
            )
        # "Дата рождения: март 1998", "born in March 1998", "1998 жылы наурызда туған".
        for month in month_years:
            labelled = _year_labelled(text, month.start, month.end)
            items.append(_Item(month.start, month.end, "month", month.year <= today.year, labelled))
        # A year alone needs its label right next to it: "1998 г.р.", "born in 1998".
        spans = sorted([(d.start, d.end) for d in dates] + [(m.start, m.end) for m in month_years])
        index = 0
        for match in _YEAR.finditer(text):
            if not MIN_YEAR <= int(match.group(1)) <= today.year:
                continue
            start, end = match.span()
            while index < len(spans) and spans[index][1] <= start:
                index += 1
            if index < len(spans) and spans[index][0] <= start:
                continue  # part of a date
            items.append(_Item(start, end, "year", True, _year_labelled(text, start, end)))
        items.sort(key=lambda i: i.start)
        _label_lists(text, items)
        for item in items:
            if not (item.past and item.labelled):
                continue
            if item.kind == "date":
                yield Candidate(
                    item.start, item.end, self.SCORE, True, "dob: date with a birth label", False
                )
            else:
                reason = "dob: month and year" if item.kind == "month" else "dob: year"
                yield Candidate(
                    item.start,
                    item.end,
                    self.YEAR_SCORE,
                    False,
                    f"{reason} with a birth label",
                    False,
                )


@dataclass(slots=True)
class _Item:
    """A date, a month and a year, or a year alone, of the text."""

    start: int
    end: int
    kind: str
    past: bool
    labelled: bool


def _label_lists(text: str, items: list[_Item]) -> None:
    """Spread a label over its list: a plural label before it ("Даты рождения детей:
    13.03.2010, 14.04.2012") or one after it ("Дети 13.03.2010 и 14.04.2012 г.р.")."""

    def joined(a: _Item, b: _Item) -> bool:
        return _LIST_GAP.fullmatch(text, a.end, b.start) is not None

    listing = False
    for number, item in enumerate(items):
        if listing and joined(items[number - 1], item):
            item.labelled = True
        else:
            listing = has_label_before(text, item.start, _PLURALS, NOUN_DISTANCE)
    listing = False
    for number in range(len(items) - 1, -1, -1):
        item = items[number]
        if listing and joined(item, items[number + 1]):
            item.labelled = True
        else:
            listing = has_label_after(text, item.end, _AFTER, AFTER_DISTANCE)
