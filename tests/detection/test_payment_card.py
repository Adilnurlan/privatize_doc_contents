import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.payment_card import PaymentCardRecognizer, luhn_valid
from tests.detection.helpers import found, results

# Industry test numbers and invented ones with a computed Luhn digit.
VISA = "4111 1111 1111 1111"
MASTERCARD = "5555 5555 5555 4444"
INVENTED = "4276 3901 4528 3317"
AMEX = "3782 822463 10005"


def luhn_complete(prefix: str) -> str:
    """The prefix with its Luhn check digit: such a vector fails only its stated rule."""
    return next(prefix + d for d in "0123456789" if luhn_valid(prefix + d))


def spaced(digits: str) -> str:
    return " ".join(digits[i : i + 4] for i in range(0, len(digits), 4))


@pytest.fixture
def recognizer() -> PaymentCardRecognizer:
    return PaymentCardRecognizer("ru")


def test_luhn() -> None:
    assert luhn_valid("4111111111111111")
    assert luhn_valid("378282246310005")
    assert not luhn_valid("4111111111111112")
    assert not luhn_valid("")
    assert not luhn_valid("４１１１")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"Карта {VISA}", VISA),
        (f"card {MASTERCARD}.", MASTERCARD),
        (INVENTED, INVENTED),
        ("4276-3901-4528-3317", "4276-3901-4528-3317"),
        ("4276\u00a03901\u00a04528\u00a03317", "4276\u00a03901\u00a04528\u00a03317"),
        (AMEX, AMEX),
        ("4276390145283317", "4276390145283317"),  # contiguous
        # An expiry date after it is not part of the number.
        (f"карта {VISA} 12/27", VISA),
        # A PDF line wrap inside the number, also after a hyphen or a no-break space.
        ("карта 4276 3901\n4528 3317", "4276 3901\n4528 3317"),
        ("card 4276-3901-\n4528-3317 yesterday", "4276-3901-\n4528-3317"),
        ("карта 4276\u00a03901\u00a0\n4528\u00a03317", "4276\u00a03901\u00a0\n4528\u00a03317"),
        # Other separators.
        ("карта 4111  1111 1111 1111", "4111  1111 1111 1111"),
        ("карта 4111\t1111\t1111\t1111", "4111\t1111\t1111\t1111"),
        ("карта 4111–1111–1111–1111", "4111–1111–1111–1111"),
        # Punctuation right before it.
        ("Card No.4111 1111 1111 1111", VISA),
        ("card,4111111111111111", "4111111111111111"),
        # American Express without spaces, Mir.
        ("Amex 378282246310005 принята", "378282246310005"),
        (spaced(luhn_complete("220431098812734")), spaced(luhn_complete("220431098812734"))),
        # A number before the card does not shift it.
        (f"на сумму 2000\n{MASTERCARD} принята", MASTERCARD),
        (f"Оплачено 2000 {MASTERCARD}", MASTERCARD),
    ],
)
def test_finds_cards(recognizer: PaymentCardRecognizer, text: str, expected: str) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "4111 1111 1111 1112",  # Luhn fails, no label
        spaced(luhn_complete("111111111111111")),  # no issuer starts with 1
        spaced(luhn_complete("811111111111111")),
        "2023 2024 2025 2026",  # four years, Luhn holds: 2023 is no issuer range
        luhn_complete("422222222222"),  # 13 contiguous digits (EAN-13 length)
        "4111\n1111\n1111\n1111",  # a column of numbers, Luhn holds
        "Сумма 4276390145283317.50",  # a decimal number
        "Сумма 1.4111 1111 1111 1111",
        "+7 701 123 45 67",
        "1 250 000 тенге",
        "ИИН 900101300126",
        "4276 3901 4528 33170",  # last group too long
        "оплата **** 5523",  # masked, no card label
        "4111    1111    1111    1111",  # wide gaps are table columns
    ],
)
def test_rejects_non_cards(recognizer: PaymentCardRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Карта: **** **** **** 5523", "**** **** **** 5523"),
        ("карта Visa *5523", "*5523"),
        ("с карты 4400 43** **** 1234", "4400 43** **** 1234"),
        ("card XXXX-XXXX-XXXX-5523", "XXXX-XXXX-XXXX-5523"),
        ("the card ending in\n*9921 is closed", "*9921"),  # label before a wrap
        ("Карта ХХХХ ХХХХ ХХХХ 5523", "ХХХХ ХХХХ ХХХХ 5523"),  # Cyrillic Х
    ],
)
def test_masked_numbers_after_a_card_label(
    recognizer: PaymentCardRecognizer, text: str, expected: str
) -> None:
    assert found(recognizer, text) == [expected]


def test_masked_number_separated_by_a_blank_line(recognizer: PaymentCardRecognizer) -> None:
    assert found(recognizer, "Карта\n\n**** 5523") == []


def test_scores_and_methods(recognizer: PaymentCardRecognizer) -> None:
    text = (
        f"карта {VISA}\n{MASTERCARD}\n4276390145283317\nкарта 4111 1111 1111 1112\nкарта **** 5523"
    )
    by_value = {text[r.start : r.end]: r for r in results(recognizer, text)}
    assert by_value[VISA].score == pytest.approx(1.0)
    assert by_value[MASTERCARD].score == pytest.approx(PaymentCardRecognizer.GROUPED_SCORE)
    assert by_value["4276390145283317"].score == pytest.approx(
        PaymentCardRecognizer.CONTIGUOUS_SCORE
    )
    for typo in ("4111 1111 1111 1112", "**** 5523"):
        assert by_value[typo].score == pytest.approx(PaymentCardRecognizer.CONTEXT_ONLY_SCORE)
        assert by_value[typo].recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN
    assert by_value[VISA].recognition_metadata[DETECTION_METHOD_KEY] == (
        DetectionMethod.PATTERN_VALIDATED
    )


def test_two_cards_in_one_run(recognizer: PaymentCardRecognizer) -> None:
    assert found(recognizer, f"{VISA} {MASTERCARD}") == [VISA, MASTERCARD]


def test_explanations_never_contain_the_value(recognizer: PaymentCardRecognizer) -> None:
    for result in results(recognizer, f"карта {VISA}, карта **** 5523"):
        assert "1111" not in str(result.analysis_explanation.textual_explanation)
        assert "5523" not in str(result.analysis_explanation.textual_explanation)


@given(st.text(alphabet="0123456789", min_size=15, max_size=15))
def test_one_check_digit_per_prefix(prefix: str) -> None:
    assert sum(luhn_valid(prefix + d) for d in "0123456789") == 1


def test_overlapping_valid_windows_are_merged(recognizer: PaymentCardRecognizer) -> None:
    # Find a four-digit amount whose window with the card's first groups also passes
    # Luhn: the shifted window must not leave the card's last group out.
    card = "5555 5555 5555 4444"
    amount = next(
        str(n)
        for n in range(5000, 5100)
        if luhn_valid(f"{n}555555555555")  # amount + the card's first three groups
    )
    text = f"сумма {amount} {card}"
    (candidate,) = results(recognizer, text)
    assert text[candidate.start : candidate.end] == f"{amount} {card}"


def test_no_card_inside_a_valid_iban(recognizer: PaymentCardRecognizer) -> None:
    from engine.recognizers.kazakh.iban import is_valid_kz_iban

    inner = "4596 6637 4766 2994"
    assert luhn_valid(inner.replace(" ", ""))
    iban = next(
        f"KZ{check:02d} {inner}"
        for check in range(100)
        if is_valid_kz_iban(f"KZ{check:02d}{inner.replace(' ', '')}")
    )
    assert found(recognizer, f"Оплата с карты на {iban}") == []


@pytest.mark.parametrize(
    ("cell", "score"),
    [
        ("4.276390145283317E+15", PaymentCardRecognizer.CONTIGUOUS_SCORE),  # E-notation
        ("4276390145283310", PaymentCardRecognizer.CONTEXT_ONLY_SCORE),  # Excel's 15 digits
        ("4.2763901452833E+15", PaymentCardRecognizer.CONTEXT_ONLY_SCORE),
    ],
)
def test_number_cells(recognizer: PaymentCardRecognizer, cell: str, score: float) -> None:
    (candidate,) = results(recognizer, cell)
    assert (candidate.start, candidate.end) == (0, len(cell))
    assert candidate.score == pytest.approx(score)


@pytest.mark.parametrize("cell", ["1.5E+03", "1234567890123450", "сумма 4276390145283310"])
def test_other_numbers_are_not_number_cell_cards(
    recognizer: PaymentCardRecognizer, cell: str
) -> None:
    assert found(recognizer, cell) == []


def test_card_digits() -> None:
    from engine.recognizers.common.payment_card import card_digits

    assert card_digits("4.276390145283317E+15") == "4276390145283317"
    assert card_digits("4276-3901-4528-3317") == "4276390145283317"
