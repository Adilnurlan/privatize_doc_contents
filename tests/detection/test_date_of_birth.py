import datetime as dt

import pytest

from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.date_of_birth import DateOfBirthRecognizer
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> DateOfBirthRecognizer:
    return DateOfBirthRecognizer("ru", today=lambda: dt.date(2026, 12, 22))


@pytest.mark.parametrize(
    ("text", "date"),
    [
        ("Дата рождения: 13.03.1998", "13.03.1998"),
        ("Дата рожд. 13.03.1998", "13.03.1998"),
        ("Д.р.: 13.03.1998", "13.03.1998"),
        ("Дата и место рождения: г. Караганда, 03.11.1987", "03.11.1987"),
        ("Родился 13 марта 1998 года", "13 марта 1998"),
        ("Родилась в городе Караганда 4 мая 1995 г.", "4 мая 1995"),
        ("Белова Анна, 12.08.1992 г.р., ИИН", "12.08.1992"),
        ("Белова Анна, 12.08.1992 г. р.", "12.08.1992"),
        ("дочь, 14 мая 2012 года рождения", "14 мая 2012"),
        ("13.03.98 г.р.", "13.03.98"),
        ("Туған күні: 13.03.1998", "13.03.1998"),
        ("Туған күні: 1995 жылғы 4 мамыр", "1995 жылғы 4 мамыр"),
        ("1995 жылы 4 мамырда туған", "1995 жылы 4 мамырда"),
        ("1995 жылы 4 мамырда Шымкент қаласында туған", "1995 жылы 4 мамырда"),
        ("13 наурыз 1998 ж.т.", "13 наурыз 1998"),
        ("Date of birth: 17 September 1979", "17 September 1979"),
        ("DOB: 1990-05-02", "1990-05-02"),
        ("D.O.B. 03/13/1998", "03/13/1998"),
        ("born on 2 May 1990", "2 May 1990"),
        ("Born March 13th, 1998 in Almaty", "March 13th, 1998"),
        # a label that ends the line before
        ("Дата рождения\n13.03.1998", "13.03.1998"),
        # no-break spaces, as PDF and DOCX often have
        ("Дата\u00a0рождения:\u00a013.03.1998", "13.03.1998"),
        ("13\u00a0марта\u00a01998\u00a0г.р.", "13\u00a0марта\u00a01998"),
        # no space, a hyphen, a comma
        ("Дата рождения:13.03.1998", "13.03.1998"),
        ("Дата рождения-13.03.1998", "13.03.1998"),
        ("Белова Анна,12.08.1992 г.р.", "12.08.1992"),
        # a label that wraps, or ends the line before
        ("Дата\nрождения: 13.03.1998", "13.03.1998"),
        ("Date of\nbirth: 13/03/1998", "13/03/1998"),
        ("Туған\nкүні: 13.03.1998", "13.03.1998"),
        ("Дата\nрождения:\n13.03.1998", "13.03.1998"),
        # a format hint in brackets
        ("Дата рождения (дд.мм.гггг): 13.03.1998", "13.03.1998"),
        ("Дата рождения заявителя (полностью): 13.03.1998.", "13.03.1998"),
        # more labels
        ("13.03.1998 г. рожд.", "13.03.1998"),
        ("13.03.1998 г/р", "13.03.1998"),
        ("Я родился 13.03.1998", "13.03.1998"),
        ("Birthday: 13.03.1998", "13.03.1998"),
        ("My birthday is on 13 March 1998", "13 March 1998"),
        ("День рождения — 13.03.1998", "13.03.1998"),
        # Kazakh: hyphenated days, "жылдың", the verb last
        ("1995 жылы 4-мамырда туған", "1995 жылы 4-мамырда"),
        ("Туған күні: 4-мамыр 1995 ж.", "4-мамыр 1995"),
        ("1995 жылдың 4 мамырында туған", "1995 жылдың 4 мамырында"),
        ("1995 жылғы 4 қыркүйегінде туған", "1995 жылғы 4 қыркүйегінде"),
        ("Мен 1995 жылы 4 мамырда Шымкент қаласында дүниеге келдім.", "1995 жылы 4 мамырда"),
        ("Мен 1995 жылы 4 мамырда туылдым.", "1995 жылы 4 мамырда"),
        # a field before the label ends before it
        ("Өтініш күні: 12.05.2024; Туған күні: 13.03.1998", "13.03.1998"),
        ("Бұйрық 12.05.2024 ж. Туған күні: 13.03.1998", "13.03.1998"),
        # more formats
        ("DOB: 13-Mar-1998", "13-Mar-1998"),
        ("DOB: 1998-Mar-13", "1998-Mar-13"),
        ("She was born on the 13th of March, 1998", "the 13th of March, 1998"),
        ("Дата рождения: «13» марта 1998 г.", "«13» марта 1998"),
        ("Дата рождения: \u201c13\u201d марта 1998 г.", "\u201c13\u201d марта 1998"),
        # a two-digit year that would be in the future is a past century
        ("Дата рождения: 25.12.26", "25.12.26"),
    ],
)
def test_dates_with_a_birth_label(recognizer: DateOfBirthRecognizer, text: str, date: str) -> None:
    assert found(recognizer, text) == [date]


@pytest.mark.parametrize(
    ("text", "year"),
    [
        ("Ахметов Ержан, 1985 г.р.", "1985"),
        ("1998 года рождения", "1998"),
        ("год рождения: 1998", "1998"),
        ("Туған жылы: 1998", "1998"),
        ("born in 1998", "1998"),
        ("родился в 1998 году", "1998"),
        ("1998 жылы туған", "1998"),
        ("1998 ж.т.", "1998"),
        ("Иванов,1998 г.р.", "1998"),
        ("1998 года рожд.", "1998"),
        ("1998 г/р", "1998"),
        ("1998 ж. туған", "1998"),
        ("1998 ж. туылған", "1998"),
        ("Год и место рождения: 1998, г. Алматы", "1998"),
        ("Birth year: 1998", "1998"),
        ("Year of birth: 1998", "1998"),
    ],
)
def test_years_with_a_birth_label(recognizer: DateOfBirthRecognizer, text: str, year: str) -> None:
    assert found(recognizer, text) == [year]


@pytest.mark.parametrize(
    "text",
    [
        "Договор от 15.03.2025",
        "Компания основана в 1998 году",
        "в 1998 году окончил школу",
        # dates after today are never dates of birth
        "Дата рождения: 13.03.2030",
        "2030 г.р.",
        # a label too far away, or a number between
        "Дата рождения: не указана, анкета от 12.05.2020",
        "Дата рождения ребёнка указывается в свидетельстве. Выдано 12.05.2020",
        "Дата рождения: см. п. 3 от 12.05.2020",
        # labels are whole words
        "Свидетельство о рождении выдано 12.05.2020",
        "2020 жылы туған-туыстарымен көшті",
        "first-born in 2021",
        "first-born 12.05.2020",
        "The company was born out of a 2019 merger",
        # "туған" before a noun is "native", "birth-": not the verb
        "Толтырылған күні 12.05.2024. Туған жері: Шымкент",
        "2020 жылғы 5 мамырда туған жеріне оралды",
        "2019 жылы туған күнін тойлады",
        "2020 жылы туған жерге оралды",
        # a year takes a label on its own line only
        "Бітірген жылы: 2015\nТуған жері: Алматы",
        "Компания основана в 2015 г.\nР/с KZ12345",
        "1998 г.\nр.",
        "12.08.1992 г.\nр.",
        # "г. р/с" is a bank account, "г.р.н." a vehicle number, "ж.т.б." "etc."
        "Договор № 15 от 12.05.2020 г. р/с",
        "1998 г.р.н.",
        "2010 ж.т.б.",
        # a day label labels only the date right after it
        "День рождения компании — 13.03.2010",
        "Happy birthday! Card sent 12.05.2024",
        "The birthday campaign ran from 01.03.2024",
        "Birthday party 2024 budget approved",
        # no label at all: the IIN link and the warning are for these
        "Ким Виталий,07.02.1983,830207350400",
        # a Kazakh verb ends its clause: the next date is not the birth date
        "Шымкент қаласында туған, 2017 жылғы 1 қыркүйектен бастап жұмыс істейді",
        "Шымкент қаласында туған, 2017 жылдан бері жұмыс істейді",
        # a blank line separates a label from the next line
        "Дата рождения\n\n13.03.1998",
    ],
)
def test_other_dates_are_not_dates_of_birth(recognizer: DateOfBirthRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_scores_and_methods(recognizer: DateOfBirthRecognizer) -> None:
    date, year = results(recognizer, "Дата рождения: 13.03.1998, отец 1960 г.р.")
    assert (date.score, date.recognition_metadata[DETECTION_METHOD_KEY]) == (
        0.85,
        DetectionMethod.PATTERN_VALIDATED.value,
    )
    assert (year.score, year.recognition_metadata[DETECTION_METHOD_KEY]) == (
        0.6,
        DetectionMethod.PATTERN.value,
    )


def test_a_year_inside_a_full_date_is_not_reported_twice(
    recognizer: DateOfBirthRecognizer,
) -> None:
    assert found(recognizer, "Дата рождения: 13.03.1998 г.р.") == ["13.03.1998"]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Дата рождения: март 1998", "март 1998"),
        ("Date of birth: March 1998", "March 1998"),
        ("born in March 1998", "March 1998"),
        ("родился в марте 1998 года", "марте 1998"),
        ("1998 жылы наурызда туған", "1998 жылы наурызда"),
    ],
)
def test_a_month_and_a_year_with_a_birth_label(
    recognizer: DateOfBirthRecognizer, text: str, value: str
) -> None:
    (result,) = results(recognizer, text)
    assert text[result.start : result.end] == value
    assert result.score == DateOfBirthRecognizer.YEAR_SCORE


def test_a_plural_label_labels_its_list(recognizer: DateOfBirthRecognizer) -> None:
    text = "Даты рождения детей: 13.03.2010, 14.04.2012 и 01.06.2015"
    assert found(recognizer, text) == ["13.03.2010", "14.04.2012", "01.06.2015"]
    # A singular label labels its own date only.
    assert found(recognizer, "Дата рождения: 13.03.1998, 12.05.2024") == ["13.03.1998"]
    # A list ends at the first gap that is not a separator.
    assert found(recognizer, "Даты рождения: 13.03.2010, выдано 12.05.2024") == ["13.03.2010"]


def test_a_date_with_two_readings_is_past_if_either_is(recognizer: DateOfBirthRecognizer) -> None:
    # 12/05/2026 is 12 May (past) or December 5 (past): either way a date of birth.
    assert found(recognizer, "DOB: 12/05/2026") == ["12/05/2026"]


@pytest.mark.parametrize(
    ("text", "dates"),
    [
        (
            "Даты рождения детей: 13.03.2010 г., 14.04.2012 г. и 01.06.2015 г.",
            ["13.03.2010", "14.04.2012", "01.06.2015"],
        ),
        (
            "Даты рождения детей: 13 марта 2010 года, 14 апреля 2012 года.",
            ["13 марта 2010", "14 апреля 2012"],
        ),
        ("Dates of birth: 13.03.2010 (son), 14.04.2012 (daughter)", ["13.03.2010", "14.04.2012"]),
        # A label after the list labels all of it.
        ("Дети 13.03.2010 и 14.04.2012 г.р.", ["13.03.2010", "14.04.2012"]),
        ("Балалары 2010, 2012 ж.т.", ["2010", "2012"]),  # "жылы туған"
        ("Сроки: 13.03.2010, 14.04.2012 г.", []),
    ],
)
def test_a_list_runs_over_year_words_and_notes(
    recognizer: DateOfBirthRecognizer, text: str, dates: list[str]
) -> None:
    assert found(recognizer, text) == dates


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Туған күні мен жері: 13.03.1998, Алматы қ.", "13.03.1998"),
        ("Туған жері мен күні: Алматы қ., 13.03.1998", "13.03.1998"),
        ("Туған күні, айы, жылы: 13.03.1998", "13.03.1998"),
        ("Число, месяц, год рождения: 13.03.1998", "13.03.1998"),
        ("Год рожд.: 1998", "1998"),
    ],
)
def test_form_labels(recognizer: DateOfBirthRecognizer, text: str, value: str) -> None:
    assert found(recognizer, text) == [value]


def test_a_surname_before_a_birth_year_stays_out_of_it(recognizer: DateOfBirthRecognizer) -> None:
    text = "Свидетели: Иванов И.И. 1980 г.р., Мартынов П.П. 1985 г.р., Мартынов 1990 г.р."
    assert found(recognizer, text) == ["1980", "1985", "1990"]
