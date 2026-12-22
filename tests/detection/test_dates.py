import datetime as dt

import pytest

from engine.recognizers.common.dates import (
    date_key,
    date_keys,
    find_dates,
    find_month_years,
    month_number,
    month_year_key,
)

TODAY = dt.date(2026, 12, 22)


def keys(text: str) -> list[tuple[str, str]]:
    return [(text[d.start : d.end], d.key) for d in find_dates(text, lambda: TODAY)]


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("13.03.1998", "1998-03-13"),
        ("13/03/1998", "1998-03-13"),
        ("13-03-1998", "1998-03-13"),
        ("3.3.1998", "1998-03-03"),
        ("13.03.98", "1998-03-13"),
        ("13.03.05", "2005-03-13"),
        ("03/13/1998", "1998-03-13"),  # a first number over 12 is not a month: US order
        ("1998-03-13", "1998-03-13"),
        ("1998.03.13", "1998-03-13"),
        ("13 марта 1998", "1998-03-13"),
        ("«13» марта 1998", "1998-03-13"),
        ("13-го марта 1998", "1998-03-13"),
        ("13 мар. 1998", "1998-03-13"),
        ("4 мая 1995", "1995-05-04"),
        ("13 Ноября 1998", "1998-11-13"),
        ("13 наурыз 1998", "1998-03-13"),
        ("1998 жылғы 13 наурыз", "1998-03-13"),
        ("1995 жылы 4 мамырда", "1995-05-04"),
        ("1995 ж. 4 маусым", "1995-06-04"),
        ("13 March 1998", "1998-03-13"),
        ("13 Mar 1998", "1998-03-13"),
        ("March 13th, 1998", "1998-03-13"),
        ("Sept. 2, 1990", "1990-09-02"),
        ("2 May 1990", "1990-05-02"),
        ("13-Mar-1998", "1998-03-13"),
        ("13-MAR-1998", "1998-03-13"),
        ("1998-Mar-13", "1998-03-13"),
        ("the 13th of March, 1998", "1998-03-13"),
        ('"13" марта 1998', "1998-03-13"),
        ("\u201c13\u201d марта 1998", "1998-03-13"),
        ("4-мамыр 1995", "1995-05-04"),
        ("1995 жылғы 4-мамыр", "1995-05-04"),
        ("1995 жылдың 4 мамырында", "1995-05-04"),
        ("1995 жылғы 4 қыркүйегінде", "1995-09-04"),
    ],
)
def test_formats(text: str, key: str) -> None:
    assert keys(text) == [(text, key)]


@pytest.mark.parametrize(
    "text",
    [
        "31.02.2020",  # no such day
        "13.13.1998",
        "01.01.1899",  # before 1900
        "01.01.2101",
        "1.2.34",  # a section or version number, not a date
        "v1.2.34",
        "Release 1.2.3.4",
        "10.10.0.2",  # an IP address
        "13.03.1998.5",
        "1.13.03.1998",
        "Ratio 1/2/3",
        "13 марта",  # no year
        "13 Mars 1998",  # not a month in our languages
        "13 мамонта 1998",
        "КБК 105402",
    ],
)
def test_non_dates(text: str) -> None:
    assert keys(text) == []


def test_several_dates_in_order_without_overlaps() -> None:
    text = "с 01.02.2015 по 2015-03-01, затем 1 апреля 2015 г."
    assert [k for _, k in keys(text)] == ["2015-02-01", "2015-03-01", "2015-04-01"]


def test_datetime_keeps_the_date() -> None:
    assert keys("2025-02-11 09:14:03") == [("2025-02-11", "2025-02-11")]


def test_two_digit_years_never_point_to_the_future() -> None:
    assert keys("01.01.26") == [("01.01.26", "2026-01-01")]
    assert keys("25.12.26") == [("25.12.26", "1926-12-25")]  # three days after TODAY
    assert keys("01.01.27") == [("01.01.27", "1927-01-01")]


@pytest.mark.parametrize(
    ("text", "dates"),
    [
        # separators of a list or a CSV record
        ("Ким Виталий,07.02.1983,830207350400", ["07.02.1983"]),
        ("Ким;07.02.1983;830207350400", ["07.02.1983"]),
        ("Дата рождения-13.03.1998", ["13.03.1998"]),
        ("с 01.02.2015-15.03.2015", ["01.02.2015", "15.03.2015"]),
        # part of a longer number
        ("1-13.03.1998", []),
        ("13.03.1998-5", []),
    ],
)
def test_boundaries(text: str, dates: list[str]) -> None:
    assert [t for t, _ in keys(text)] == dates


def test_a_slash_date_has_both_readings() -> None:
    (date,) = find_dates("05/06/1979", lambda: TODAY)
    assert date.keys == {"1979-06-05", "1979-05-06"}
    (date,) = find_dates("13/06/1979", lambda: TODAY)
    assert date.keys == {"1979-06-13"}


@pytest.mark.parametrize(
    ("text", "value", "key"),
    [
        ("Дата рождения: март 1998", "март 1998", "1998-03"),
        ("родился в марте 1998 года", "марте 1998", "1998-03"),
        ("born in March 1998", "March 1998", "1998-03"),
        ("1998 жылы наурызда туған", "1998 жылы наурызда", "1998-03"),
    ],
)
def test_months_with_a_year(text: str, value: str, key: str) -> None:
    (item,) = find_month_years(text)
    assert (text[item.start : item.end], item.key) == (value, key)


def test_a_full_date_is_not_a_month_with_a_year() -> None:
    assert find_month_years("13 марта 1998, 1998 жылғы 4 мамыр") == []


@pytest.mark.parametrize(
    ("word", "month"),
    [
        ("января", 1),
        ("Мая", 5),
        ("маусымда", 6),
        ("мамырдың", 5),
        ("сентябрь", 9),
        ("Sept.", 9),
        ("may", 5),
        ("мамонт", None),
        ("mars", None),
        # A month's stem with no ending of the month: surnames.
        ("Мартынов", None),
        ("Мартынова", None),
        ("Майоров", None),
        ("Наурызбаев", None),
        ("Маусымбеков", None),
        ("Augustine", None),
    ],
)
def test_month_names(word: str, month: int | None) -> None:
    assert month_number(word) == month


def test_a_surname_is_no_month() -> None:
    assert find_month_years("Свидетель: Наурызбаев 1985 г.р.") == []
    assert find_dates("Мартынов 12, 1998") == []


def test_date_key_is_the_one_date_in_the_text() -> None:
    assert date_key(" 12.08.1992 ") == "1992-08-12"
    assert date_key("12 августа 1992") == "1992-08-12"
    # A table cell holds more than the date: "13.03.1998 г.", a date and a time.
    assert date_key("12.08.1992 г.") == "1992-08-12"
    assert date_key("1992-08-12 08:30:00") == "1992-08-12"
    assert date_key("12.08.1992 (по паспорту 13.08.1992)") is None  # two dates
    assert date_key("1992") is None
    assert date_keys("05/06/1979") == {"1979-05-06", "1979-06-05"}
    assert date_keys("нет даты") == frozenset()
    assert month_year_key("март 1998") == "1998-03"
    assert month_year_key("13 марта 1998") is None
