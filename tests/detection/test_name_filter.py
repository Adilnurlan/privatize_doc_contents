import pytest

from engine.core.detection.name_filter import is_plausible_person


def plausible(text: str, span: str) -> bool:
    start = text.index(span)
    return is_plausible_person(text, start, start + len(span))


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("Стэк: React, Node.js, Golang", "Node.js"),
        ("Навыки: Docker      React Native      Git", "Docker      React Native"),
        ("Гражданство: Казахстан", "Гражданство: Казахстан"),
        ("Март 2022 — Ноябрь 2026", "Март"),
        ("Ноябрь 2026", "Ноябрь"),
        ("родился 13 марта 1998", "марта"),
        ("2021 жылғы 5 наурызда", "наурызда"),
        ("Joined in March 2020", "March"),
        ("Stack: Docker, Kubernetes", "Docker"),
        ("Stack: Docker, Kubernetes", "Docker, Kubernetes"),
        ("React Native developer", "React Native"),
        ("Room 214 with Ivanov", "Room 214"),
        ("ivan@example.com", "ivan@example.com"),
        # Payment-document labels at the start of a line.
        ("Счёт на оплату № 47", "Счёт"),
        ("Алушы: «Жібек Жолы» ЖШС", "Алушы"),
        ("Payee: Northwind", "Payee"),
        ("Bill to: Sarah Collins", "Bill"),  # an invoice's field
        ("Ship to: Apt 5B", "Ship"),
        # Headings of meeting minutes.
        ("Слушали: Морозову Е.В. о плане продаж.", "Слушали"),
        ("Постановили: утвердить план.", "Постановили"),
        # "№" as OCR reads it on a scan.
        ("Удостоверение личности Мо 012345678.", "Мо"),
        ("Договор Мо\u00a045 от 10.01.2026", "Мо"),
    ],
)
def test_not_names(text: str, span: str) -> None:
    assert not plausible(text, span)


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("Подписал Ким А.В. сегодня", "Ким А.В."),
        ("Dear Anna Petrova,", "Anna Petrova"),
        ("Michael O'Brien confirmed", "Michael O'Brien"),
        ("Анна-Мария Петрова", "Анна-Мария Петрова"),
        ("Иванов\nИван подписал", "Иванов\nИван"),  # a name wrapped over two lines
        ("Ask June about it", "June"),  # a month that is a name, no date around it
        ("Наурыз Бекова келді", "Наурыз Бекова"),
        ("Taylor Swift and Ruby Rose", "Ruby Rose"),
        ("Ruby wrote the report", "Ruby"),  # a language that is also a name
        ("Mr. Docker Smith", "Docker Smith"),  # a term next to a name: kept
        ("Martin Luther King Jr. spoke", "Martin Luther King Jr."),
        ("Получатель Иванов Иван", "Получатель Иванов Иван"),  # a label and a name: kept
        ("Bill to Anna: thanks", "Bill"),
        ("Bill Evans signed", "Bill"),
        ("Мистер Бин пришёл", "Бин"),  # in capitals only is it an identifier's name
        ("ИИН Иванов", "ИИН Иванов"),
        ("Книгу Мо Янь прислал 5 марта", "Мо Янь"),
        ("Передайте Мо договор 45", "Мо"),  # no number right after it
        ("Мо\n45", "Мо"),
        ("Call Mo 212 555 0123", "Mo"),  # in Latin letters it is a name
    ],
)
def test_names_are_kept(text: str, span: str) -> None:
    assert plausible(text, span)


@pytest.mark.parametrize("title", ["ИИН", "БИН", "ЖСН", "ФИО", "IIN", "ИИН БИН"])
def test_titles_of_identifier_columns_are_no_names(title: str) -> None:
    assert not plausible(title, title)
