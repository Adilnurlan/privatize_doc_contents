"""Calendar dates in text, in the forms Russian, Kazakh and English documents use.

* numeric, day first: ``13.03.1998``, ``13/03/1998``, ``13-03-1998``, ``13.03.98`` (a
  two-digit year needs a two-digit day and month); a first number above 12 that leaves
  a valid month second is read month first (``03/13/1998``, American);
* numeric, year first: ``1998-03-13``, ``1998.03.13``;
* with a month name: ``13 марта 1998``, ``«13» марта 1998``, ``"13" марта 1998``,
  ``13 наурыз 1998``, ``4-мамыр 1995``, ``1998 жылғы 13 наурыз``, ``1995 жылы 4
  мамырда``, ``1995 жылдың 4-мамырында``, ``13 March 1998``, ``13-Mar-1998``,
  ``1998-Mar-13``, ``March 13th, 1998``, ``the 13th of March, 1998``.

Only real calendar dates between 1900 and 2100 are returned. A date's *key* is its ISO
form, so ``13.03.1998`` and ``13 марта 1998`` are the same date. A two-digit year is read
as the latest such date not after today: in December 2026, ``13.03.98`` is 1998,
``13.03.05`` is 2005 and ``25.12.26`` is 1926.

``05/06/1979``, with a slash and both numbers 12 or less, is 5 June to a Russian reader
and May 6 to an American one: it has both *keys*, so either reading is recognised as the
same date elsewhere.

A number glued to the date makes it part of something else: ``1.13.03.1998``,
``13.03.1998.5``. A comma does not: ``Ким,07.02.1983,830207350400`` is a list. A hyphen
between two dates is a period: ``01.01.2015-31.12.2015``.

Months with a year and no day (``март 1998``, ``March 1998``, ``1998 жылы наурызда``)
are found separately, by :func:`find_month_years`.

This module finds dates; deciding that a date is a date of birth is
:mod:`engine.recognizers.common.date_of_birth`'s job.
"""

from __future__ import annotations

import bisect
import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

import regex

__all__ = [
    "FoundDate",
    "MonthYear",
    "date_key",
    "date_keys",
    "find_dates",
    "find_month_years",
    "month_number",
    "month_year_key",
]

MIN_YEAR = 1900
MAX_YEAR = 2100

# Month words: a stem and the endings it takes, so "наурызда" and "марта" are months and
# the surnames "Наурызбаев", "Мартынов" are not.
_KK_ENDINGS = frozenset(
    {
        "",
        *("да", "де", "та", "те", "дағы", "дегі", "тағы", "тегі"),
        *("ды", "ді", "ты", "ті", "ны", "ні", "ы", "і"),
        *("дың", "дің", "тың", "тің", "ның", "нің", "ының", "інің"),
        *("ға", "ге", "қа", "ке", "на", "не", "ына", "іне"),
        *("дан", "ден", "тан", "тен", "нан", "нен", "ынан", "інен"),
        *("ында", "інде", "ындағы", "індегі", "мен", "бен", "пен"),
    }
)
_RU_ENDINGS = frozenset({"", "а", "е", "у", "ом", "ь", "я", "ю", "ем", "ём", "и"})
_EN_ENDINGS = frozenset({""})
_PREFIXES: tuple[tuple[str, int, frozenset[str]], ...] = (
    # kk first: "мамыр" and "маусым" must not be read as the Russian "ма-" of May
    *(
        (stem, month, _KK_ENDINGS)
        for stem, month in (
            ("қаңтар", 1),
            ("ақпан", 2),
            ("наурыз", 3),
            ("сәуір", 4),
            ("мамыр", 5),
            ("маусым", 6),
            ("шілде", 7),
            ("тамыз", 8),
            ("қыркүйек", 9),
            ("қыркүйег", 9),  # "қыркүйегінде": к becomes г before a vowel
            ("қазан", 10),
            ("қараша", 11),
            ("желтоқсан", 12),
        )
    ),
    # ru, any case
    *(
        (stem, month, _RU_ENDINGS)
        for stem, month in (
            ("январ", 1),
            ("феврал", 2),
            ("март", 3),
            ("апрел", 4),
            ("июн", 6),
            ("июл", 7),
            ("август", 8),
            ("сентябр", 9),
            ("октябр", 10),
            ("ноябр", 11),
            ("декабр", 12),
        )
    ),
    # en, full names
    *(
        (stem, month, _EN_ENDINGS)
        for stem, month in (
            ("january", 1),
            ("february", 2),
            ("march", 3),
            ("april", 4),
            ("june", 6),
            ("july", 7),
            ("august", 8),
            ("september", 9),
            ("october", 10),
            ("november", 11),
            ("december", 12),
        )
    ),
)
_EXACT: dict[str, int] = {
    "май": 5,
    "мая": 5,
    "маю": 5,
    "мае": 5,
    "may": 5,
    # abbreviations, with or without a dot
    "янв": 1,
    "фев": 2,
    "февр": 2,
    "мар": 3,
    "апр": 4,
    "авг": 8,
    "сен": 9,
    "сент": 9,
    "окт": 10,
    "ноя": 11,
    "нояб": 11,
    "дек": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

# Numeric dates are matched at every position; what may touch them is checked in code.
_NUMERIC_DAY_FIRST = regex.compile(r"(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})")
_NUMERIC_YEAR_FIRST = regex.compile(r"(\d{4})([./-])(\d{1,2})\2(\d{1,2})")
# A date right before or after a hyphen: the other end of a period.
_PERIOD_END = r"(?:\d{1,2}[./]\d{1,2}[./](?:\d{4}|\d{2})|\d{4}-\d{1,2}-\d{1,2})"
_DATE_BEFORE = regex.compile(rf"(?<!\d){_PERIOD_END}$")
_DATE_AFTER = regex.compile(rf"{_PERIOD_END}(?!\d)")

_QUOTES = "«»\"“”„'"
_DAY = (
    rf"(?:[{_QUOTES}]\s*)?(\d{{1,2}})(?:\s*[{_QUOTES}])?"
    r"(?:-?(?:st|nd|rd|th|го|ое|е|ші|шы))?"
)
_MONTH = r"(\p{L}{3,12})\.?"
# Between day and month: "13 марта", "4-мамыр", "13-Mar", "13.Mar", "13th of March"; a
# dot only with no space, so "п. 3. Мая" is not a date.
_DAY_MONTH_GAP = r"(?:\s+(?:of\s+)?|\s*-\s*|[./])"
# Between month and year: "марта 1998", "March, 1998", "Mar-1998", "Mar.1998".
_MONTH_YEAR_GAP = r"(?:,?\s+|\s*-\s*|[./]|(?<=\.))"
_DAY_MONTH_YEAR = regex.compile(
    rf"(?<![\d\p{{L}}])(?:the\s+)?{_DAY}{_DAY_MONTH_GAP}{_MONTH}{_MONTH_YEAR_GAP}(\d{{4}})(?!\d)",
    regex.IGNORECASE,
)
_MONTH_DAY_YEAR = regex.compile(
    r"(?<![\d\p{L}])(\p{L}{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)"
)
_YEAR_MONTH_DAY = regex.compile(
    r"(?<![\d\p{L}])(\d{4})(?:\s*-\s*|[./]|\s+)(\p{L}{3,9})\.?(?:\s*-\s*|[./]|\s+)(\d{1,2})(?!\d)"
)
_KK_YEAR = r"(\d{4})\s*(?:ж\.|жылғы|жылы|жылдың)"
_YEAR_DAY_MONTH = regex.compile(
    rf"(?<![\d\p{{L}}]){_KK_YEAR}\s*(\d{{1,2}})(?:\s*-\s*(?:ші|шы))?(?:\s+|\s*-\s*)(\p{{L}}{{3,14}})"
)
_MONTH_YEAR = regex.compile(rf"(?<![\d\p{{L}}]){_MONTH}{_MONTH_YEAR_GAP}(\d{{4}})(?!\d)")
_KK_YEAR_MONTH = regex.compile(rf"(?<![\d\p{{L}}]){_KK_YEAR}\s+(\p{{L}}{{3,14}})")


@dataclass(frozen=True, slots=True)
class FoundDate:
    start: int
    end: int
    value: dt.date
    # The other reading of an ambiguous US-style date ("05/06/1979"), if there is one.
    alternative: dt.date | None = None

    @property
    def key(self) -> str:
        return self.value.isoformat()

    @property
    def keys(self) -> frozenset[str]:
        if self.alternative is None:
            return frozenset({self.key})
        return frozenset({self.key, self.alternative.isoformat()})


@dataclass(frozen=True, slots=True)
class MonthYear:
    start: int
    end: int
    year: int
    month: int

    @property
    def key(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def month_number(word: str) -> int | None:
    word = word.casefold().rstrip(".").replace("ё", "е")
    if word in _EXACT:
        return _EXACT[word]
    for stem, month, endings in _PREFIXES:
        if word.startswith(stem) and word[len(stem) :] in endings:
            return month
    return None


def _date(year: int, month: int, day: int) -> dt.date | None:
    if not MIN_YEAR <= year <= MAX_YEAR:
        return None
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def _numeric(year: str, month: int, day: int, today: dt.date) -> dt.date | None:
    """A numeric date; ``yy`` as the latest such date not after today."""
    if len(year) == 4:
        return _date(int(year), month, day)
    value = _date(2000 + int(year), month, day)
    if value is not None and value <= today:
        return value
    return _date(1900 + int(year), month, day)


def _numeric_bounds(text: str, start: int, end: int) -> bool:
    """Whether nothing glued to ``text[start:end]`` makes it part of a longer number."""
    before = text[start - 1] if start else ""
    if before.isdigit() or before.isalpha():
        return False
    if before in "./" and start >= 2 and text[start - 2].isdigit():
        return False
    if (
        before == "-"
        and start >= 2
        and text[start - 2].isdigit()
        and not _DATE_BEFORE.search(text, 0, start - 1)
    ):
        return False
    after = text[end] if end < len(text) else ""
    following = text[end + 1] if end + 1 < len(text) else ""
    if after.isdigit():
        return False
    if after in "./" and following.isdigit():
        return False
    return not (after == "-" and following.isdigit() and not _DATE_AFTER.match(text, end + 1))


def find_dates(text: str, today: Callable[[], dt.date] = dt.date.today) -> list[FoundDate]:
    """Every date in ``text``, in order, not overlapping (the first and longest wins)."""
    now = today()
    found: list[FoundDate] = []

    def add(start: int, end: int, value: dt.date | None, other: dt.date | None = None) -> None:
        if value is not None:
            found.append(FoundDate(start, end, value, other if other != value else None))

    for m in _NUMERIC_DAY_FIRST.finditer(text, overlapped=True):
        if not _numeric_bounds(text, m.start(), m.end()):
            continue
        day, separator, month, year = m.groups()
        if len(year) == 2 and (len(day) < 2 or len(month) < 2):
            continue  # "1.2.34" is a section or version number far more often than a date
        first, second = int(day), int(month)
        value = _numeric(year, second, first, now)
        if value is None:
            if first <= 12:  # "03/13/1998": month first
                add(m.start(), m.end(), _numeric(year, first, second, now))
            continue
        other = _numeric(year, first, second, now) if separator == "/" else None
        add(m.start(), m.end(), value, other)
    for m in _NUMERIC_YEAR_FIRST.finditer(text, overlapped=True):
        if _numeric_bounds(text, m.start(), m.end()):
            add(m.start(), m.end(), _date(int(m.group(1)), int(m.group(3)), int(m.group(4))))
    for m in _DAY_MONTH_YEAR.finditer(text):
        month = month_number(m.group(2))
        if month:
            add(m.start(), m.end(), _date(int(m.group(3)), month, int(m.group(1))))
    for m in _MONTH_DAY_YEAR.finditer(text):
        month = month_number(m.group(1))
        if month:
            add(m.start(), m.end(), _date(int(m.group(3)), month, int(m.group(2))))
    for m in _YEAR_MONTH_DAY.finditer(text):
        month = month_number(m.group(2))
        if month:
            add(m.start(), m.end(), _date(int(m.group(1)), month, int(m.group(3))))
    for m in _YEAR_DAY_MONTH.finditer(text):
        month = month_number(m.group(3))
        if month:
            add(m.start(), m.end(), _date(int(m.group(1)), month, int(m.group(2))))

    found.sort(key=lambda d: (d.start, -d.end))
    result: list[FoundDate] = []
    for date in found:
        if result and date.start < result[-1].end:
            continue
        result.append(date)
    return result


def find_month_years(text: str, dates: list[FoundDate] | None = None) -> list[MonthYear]:
    """Months with a year and no day, outside the full ``dates`` of the text."""
    taken = find_dates(text) if dates is None else dates
    starts = [d.start for d in taken]  # in order, not overlapping
    found: list[MonthYear] = []
    for pattern, year_group, month_group in ((_MONTH_YEAR, 2, 1), (_KK_YEAR_MONTH, 1, 2)):
        for m in pattern.finditer(text):
            month = month_number(m.group(month_group))
            year = int(m.group(year_group))
            if month is None or not MIN_YEAR <= year <= MAX_YEAR:
                continue
            index = bisect.bisect_left(starts, m.end())  # dates starting before the end
            if index and taken[index - 1].end > m.start():
                continue  # inside or across a full date
            found.append(MonthYear(m.start(), m.end(), year, month))
    found.sort(key=lambda d: (d.start, -d.end))
    result: list[MonthYear] = []
    for item in found:
        if result and item.start < result[-1].end:
            continue
        result.append(item)
    return result


def _only_date(text: str, today: Callable[[], dt.date]) -> FoundDate | None:
    dates = find_dates(text, today)
    return dates[0] if len(dates) == 1 else None


def date_key(text: str, today: Callable[[], dt.date] = dt.date.today) -> str | None:
    """ISO key of the one date in ``text`` ("13.03.1998 г.", "1998-03-13 08:30:00"), or
    ``None`` if it holds no date or several."""
    date = _only_date(text, today)
    return date.key if date else None


def date_keys(text: str, today: Callable[[], dt.date] = dt.date.today) -> frozenset[str]:
    """Every reading of the one date in ``text``; empty if it holds no date or several."""
    date = _only_date(text, today)
    return date.keys if date else frozenset()


def month_year_key(text: str) -> str | None:
    """``YYYY-MM`` of the one month and year in ``text`` with no full date, or ``None``."""
    dates = find_dates(text)
    if dates:
        return None
    items = find_month_years(text, dates)
    return items[0].key if len(items) == 1 else None
