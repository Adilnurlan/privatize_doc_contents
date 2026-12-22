import pytest

from engine.recognizers.base import (
    context_pattern,
    has_context,
    has_label_after,
    has_label_before,
)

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
        ("ИИН указан в приложении к договору 123", False),  # too far
        # A hint in brackets does not count towards the distance; "not given" is no hint.
        ("ИИН (индивидуальный идентификационный номер): 123", True),
        ("ИИН (не указан, см. приложение) 123", False),
        # A label may wrap.
        ("номер\nИИН: 123", True),
        ("номер\n\nИИН 123", True),  # a blank line before the label does not matter
        ("И\n\nИН 123", False),
        ("123 ИИН", False),  # label after the value
        # A PDF line wrapped after the label.
        ("ИИН:\n123", True),
        ("номер ИИН\r\n123", True),
        ("ИИН\n\n123", False),  # a blank line separates them
        ("ИИН 900\n123", False),  # the label belongs to the number on its line
        ("ИИН\nстрока\nещё строка 123", False),  # two lines up
        ("ИИН:\nДоговор № 123", False),  # words before the value on its line
        ("ИИН █████, номер 123", False),  # a blacked-out value took the label with it
    ],
)
def test_has_label_before(text: str, expected: bool) -> None:
    assert has_label_before(text, text.rindex("123"), PATTERN) is expected


AFTER = context_pattern(["г.р", "года рождения"])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1998 г.р.", True),
        ("1998 года рождения", True),
        ("1998, г.р.", True),
        ("1998 (отец Ивана) г.р.", False),  # too far
        ("1998 и 2001 г.р.", False),  # a number between: the label is the other one's
        ("1998\nг.р.", False),  # another line
        ("г.р. 1998", False),  # before, not after
        ("1998 █████ г.р.", False),  # the label belongs to the blacked-out value
    ],
)
def test_has_label_after(text: str, expected: bool) -> None:
    end = text.index("1998") + 4
    assert has_label_after(text, end, AFTER) is expected


def test_spaces_in_labels_match_any_whitespace() -> None:
    pattern = context_pattern(["номер телефона"])
    for text in ("номер телефона 123", "номер\u00a0телефона 123", "номер\nтелефона 123"):
        assert pattern.search(text), repr(text)
