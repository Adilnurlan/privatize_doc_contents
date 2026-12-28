import pytest

from engine.recognizers.common.email import EmailRecognizer
from tests.detection.helpers import found


@pytest.fixture
def recognizer() -> EmailRecognizer:
    return EmailRecognizer("en")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Write to ivan.petrov@mail.kz.", "ivan.petrov@mail.kz"),
        ("Пишите: админ@почта.рф", "админ@почта.рф"),
        ("пошта: aigerim_n@gov.kz;", "aigerim_n@gov.kz"),
        ("<john+tag@sub.example.co.uk>", "john+tag@sub.example.co.uk"),
        ("(o'brien@example.com)", "o'brien@example.com"),
        ("contact: user@xn--80ak6aa92e.com", "user@xn--80ak6aa92e.com"),
    ],
)
def test_finds_emails(recognizer: EmailRecognizer, text: str, expected: str) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "user@localhost",
        "a..b@example.com",
        "user@-example.com",
        "user@example.c",
        "@example.com",
        "user@",
        "version 1.2@3.4",
        "user@123.456",
    ],
)
def test_rejects_non_emails(recognizer: EmailRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_finds_several_emails(recognizer: EmailRecognizer) -> None:
    text = "a@b.kz, c@d.ru и e@f.com"
    assert found(recognizer, text) == ["a@b.kz", "c@d.ru", "e@f.com"]


def test_a_line_may_break_after_the_at_sign(recognizer: EmailRecognizer) -> None:
    assert found(recognizer, "почта a.kim@\nexample.com, да") == ["a.kim@\nexample.com"]
    assert found(recognizer, "a.kim@example.com\nКим") == ["a.kim@example.com"]
    assert found(recognizer, "a.kim@\n\nexample.com") == []
