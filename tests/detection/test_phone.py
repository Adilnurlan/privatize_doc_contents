import pytest

from engine.recognizers.common.phone import PhoneRecognizer
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> PhoneRecognizer:
    return PhoneRecognizer("ru")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Тел.: +7 (701) 123-45-67", "+7 (701) 123-45-67"),
        ("моб. 8 701 123 45 67", "8 701 123 45 67"),
        ("звоните 87011234567", "87011234567"),
        ("Алматы: 8 (727) 250-00-00", "8 (727) 250-00-00"),
        ("Москва +7 495 123-45-67", "+7 495 123-45-67"),
        ("ұялы: +77011234567", "+77011234567"),
        ("call (415) 555-0132", "(415) 555-0132"),
        ("UK office +44 20 7946 0018", "+44 20 7946 0018"),
        ("Berlin +49 30 901820", "+49 30 901820"),
    ],
)
def test_finds_phone_numbers(recognizer: PhoneRecognizer, text: str, expected: str) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "сумма 1 250 000 тг",
        "дата 15.07.1985",
        "ИИН 900101300126",
        "IP 192.168.10.25",
        "год 2026",
        "+7 000 000 00 00",
    ],
)
def test_rejects_non_phone_numbers(recognizer: PhoneRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


@pytest.mark.parametrize("region_language", ["kk", "ru", "en"])
def test_a_dotted_date_is_not_a_phone(region_language: str) -> None:
    # libphonenumber reads some dates with dots as valid numbers of some region.
    recognizer = PhoneRecognizer(region_language)
    text = "Туған күні: 13.10.1964, тел. 8 701 123 45 67"
    assert found(recognizer, text) == ["8 701 123 45 67"]
    assert found(recognizer, "born 3.1.64") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A PDF line wrapped inside the number.
        ("Контакт: +7 775\n123 45 67.", ["+7 775\n123 45 67"]),
        ("call +44 20\r\n7946 0018", ["+44 20\r\n7946 0018"]),
        # Numbers on consecutive lines stay two numbers.
        ("+77011234567\n87017654321", ["+77011234567", "87017654321"]),
        ("+7 701 123 45 67\n2 copies", ["+7 701 123 45 67"]),
        # Without "+", a line break ends the number: the parts are not joined...
        ("8 701 123\n45 67", []),
        ("Итого 8 777 412 09\n63 шт.", []),
        ("Номер заказа 2025\n100 000 тенге", []),  # "номер" does not name a phone
        ("Сотрудников в 2025\n100 000 человек", []),
        # ...unless a phone label is directly before it.
        ("тел. 8 777 412 09\n63.", ["8 777 412 09\n63"]),
        # A blank line is not a wrap.
        ("+7 775\n\n123 45 67", []),
    ],
)
def test_plus_numbers_may_wrap_over_one_line(
    recognizer: PhoneRecognizer, text: str, expected: list[str]
) -> None:
    assert found(recognizer, text) == expected


def test_context_raises_score(recognizer: PhoneRecognizer) -> None:
    labelled, bare = results(recognizer, "тел. +77011234567\n+77017654321")
    assert labelled.score > bare.score == pytest.approx(PhoneRecognizer.SCORE)


def test_context_does_not_cross_lines(recognizer: PhoneRecognizer) -> None:
    _, second = results(recognizer, "моб. +77011234567\nUS (415) 555-0132")
    assert second.score == pytest.approx(PhoneRecognizer.SCORE)


def test_regions_are_configurable() -> None:
    kz_only = PhoneRecognizer("en", regions=("KZ",))
    gb_only = PhoneRecognizer("en", regions=("GB",))
    assert found(kz_only, "call 020 7946 0018") == []
    assert found(gb_only, "call 020 7946 0018") == ["020 7946 0018"]
    assert found(gb_only, "моб. 8 701 123 45 67") == []
    # Numbers with an explicit country code are found whatever the regions are.
    assert found(kz_only, "call +1 212 555 0199") == ["+1 212 555 0199"]


def test_earlier_region_wins_overlaps(recognizer: PhoneRecognizer) -> None:
    # "(727) 250-00-00" alone is a valid US number; it must not be reported twice.
    assert found(recognizer, "8 (727) 250-00-00") == ["8 (727) 250-00-00"]


def test_many_numbers_take_linear_time() -> None:
    import time

    text = " ".join(f"+7 701 {1000000 + i}" for i in range(5000))
    began = time.perf_counter()
    assert len(PhoneRecognizer("ru").analyze(text, None)) == 5000
    assert time.perf_counter() - began < 3.0


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # A column of a PDF table: the number is wrapped, another number is under it.
        ("+7 701 123 45\n67\n450000", ["+7 701 123 45\n67"]),
        ("450000\n+7 701 123 45\r\n67\r\n450000", ["+7 701 123 45\r\n67"]),
        ("тел. 8 702 555 12\n34\n390000", ["8 702 555 12\n34"]),
        ("+7 701 123 45\n67\n+7 702 555 12\n34", ["+7 701 123 45\n67", "+7 702 555 12\n34"]),
    ],
)
def test_a_wrapped_number_may_have_a_number_under_it(
    recognizer: PhoneRecognizer, text: str, found: list[str]
) -> None:
    assert [text[r.start : r.end] for r in results(recognizer, text)] == found
