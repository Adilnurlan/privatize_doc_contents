import pytest

from engine.recognizers.base import context_pattern, has_context, has_label_before

PATTERN = context_pattern(["тел", "иин", "phone"])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("тел. 123", True),
        ("Телефон 123", True),
        ("отель 123", False),  # "тел" inside another word
        ("PHONE: 123", True),
        ("тел.\n123", False),  # other line
    ],
)
def test_has_context(text: str, expected: bool) -> None:
    start = text.index("123")
    assert has_context(text, start, start + 3, PATTERN) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ИИН: 123", True),
        ("ИИН 123", True),
        ("иин - 123", True),
        ("ИИН 900, номер 123", False),  # a digit between label and value
        ("ИИН (см. приложение к договору) 123", False),  # too far
        ("123 ИИН", False),  # label after the value
        # A PDF line wrapped after the label.
        ("ИИН:\n123", True),
        ("номер ИИН\r\n123", True),
        ("ИИН\n\n123", False),  # a blank line separates them
        ("ИИН 900\n123", False),  # the label belongs to the number on its line
        ("ИИН\nстрока\nещё строка 123", False),  # two lines up
        ("ИИН:\nДоговор № 123", False),  # words before the value on its line
    ],
)
def test_has_label_before(text: str, expected: bool) -> None:
    assert has_label_before(text, text.rindex("123"), PATTERN) is expected
