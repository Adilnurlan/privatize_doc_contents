import pytest

from engine.recognizers.ner.spacy_ner import refine_person_span, trim_span
from engine.recognizers.russian.name_initials import NameInitialsRecognizer
from tests.detection.helpers import found


@pytest.fixture
def recognizer() -> NameInitialsRecognizer:
    return NameInitialsRecognizer("ru")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Исполнитель: Иванов И.И., дата", "Иванов И.И."),
        ("Подпись Петрова А. С. и печать", "Петрова А. С."),
        ("Согласовано: И.И. Иванов", "И.И. Иванов"),
        ("Нұрланов Ә.Б. қол қойды", "Нұрланов Ә.Б."),
        ("Римский-Корсаков Н.А.", "Римский-Корсаков Н.А."),
        ("Ответственный Сидоров П.", "Сидоров П."),
        ("Жұмабаев Е. орындаушы", "Жұмабаев Е."),
    ],
)
def test_finds_names_with_initials(
    recognizer: NameInitialsRecognizer, text: str, expected: str
) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "см. Приложение А.",
        "Раздел Б. Условия",
        "Город Алматы",
        "ИВАНОВ И.И.",  # all caps is not handled by this pattern
    ],
)
def test_ignores_non_names(recognizer: NameInitialsRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("«Иван Петров»,", "Иван Петров"),
        (" (John Smith) ", "John Smith"),
        ("Иванов И.И.", "Иванов И.И."),
        ("—Айгүл—", "Айгүл"),
    ],
)
def test_trim_span(text: str, expected: str) -> None:
    start, end = trim_span(text, 0, len(text))
    assert text[start:end] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Лебедева Е.А. Представитель", ["Лебедева Е.А."]),
        ("Абдрахманов Р.С.\nСлушали", ["Абдрахманов Р.С."]),
        ("Абдрахманов Р.С.\r\nСлушали", ["Абдрахманов Р.С."]),
        ("А.\nРаздел Б. Ответственность", []),
        ("Раздел Б.", []),
        ("Петров А.", ["Петров А."]),
        ("Dear Anna Petrova", ["Anna Petrova"]),
        ("Уважаемый Алексей Николаевич", ["Алексей Николаевич"]),
        ("Құрметті Бауыржан Ахметұлы", ["Бауыржан Ахметұлы"]),
        ("John Smith\nMary Jones", ["John Smith", "Mary Jones"]),
        ("И.И.", []),
        ("Марат", ["Марат"]),
    ],
)
def test_refine_person_span(text: str, expected: list[str]) -> None:
    spans = refine_person_span(text, 0, len(text))
    assert [text[s:e] for s, e in spans] == expected
