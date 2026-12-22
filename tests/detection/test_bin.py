import datetime as dt

import pytest

from engine.recognizers.kazakh.bin import KzBinRecognizer, is_bin_shaped, is_valid_bin
from engine.recognizers.kazakh.identifiers import kz_check_digit
from engine.recognizers.kazakh.iin import KzIinRecognizer
from tests.detection.helpers import found, results

# Invented, with the IIN check digit: 1705 4 0 00561 6 = registered 2017-05, resident
# legal entity, head office.
VALID = ["170540005616", "210940013873", "191160002454", "150440001236"]


@pytest.fixture
def recognizer() -> KzBinRecognizer:
    return KzBinRecognizer("ru")


@pytest.mark.parametrize("value", VALID)
def test_valid_vectors(value: str) -> None:
    assert is_valid_bin(value)


def with_check(first_eleven: str) -> str:
    """Append the right check digit, so a vector fails only the rule it is about."""
    check = kz_check_digit(first_eleven)
    assert check is not None, first_eleven
    return first_eleven + str(check)


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("170540005617", "wrong check digit"),
        (with_check("17134000561"), "month 13"),
        (with_check("17004000561"), "month 00"),
        (with_check("17057000561"), "type digit 7"),
        (with_check("17053000561"), "type digit 3: an IIN's day"),
        (with_check("17054600561"), "attribute digit 6"),
        ("900101300126", "a valid IIN"),
        ("17054000561", "11 digits"),
    ],
)
def test_invalid_values(value: str, why: str) -> None:
    assert not is_valid_bin(value), why


def test_shape() -> None:
    assert is_bin_shaped("170540005617")
    assert not is_bin_shaped("900101300126")
    assert not is_bin_shaped("１７０５４０００５６１６")  # full-width digits


@pytest.mark.parametrize(
    "text",
    [
        "БИН 170540005616",
        "БИН/ИИН: 170540005616",
        "БСН 170540005616 берілді",
        "BIN 170540005616.",
        "170540005616",
    ],
)
def test_finds_valid_bin(recognizer: KzBinRecognizer, text: str) -> None:
    assert found(recognizer, text) == ["170540005616"]


def test_label_only_candidate_needs_the_bin_shape(recognizer: KzBinRecognizer) -> None:
    typo = results(recognizer, "БИН: 170540005617")
    assert [r.score for r in typo] == [KzBinRecognizer.CONTEXT_ONLY_SCORE]
    # An IIN-shaped number under a BIN label is not called a BIN...
    assert found(recognizer, "БИН: 900101300123") == []
    assert found(recognizer, "номер 170540005617") == []
    # ...and a BIN-shaped one under an IIN label is.
    assert found(recognizer, "ИИН: 170540005617") == ["170540005617"]


def test_iin_recognizer_leaves_valid_bins_alone() -> None:
    iin = KzIinRecognizer("ru", today=lambda: dt.date(2026, 12, 21))
    assert found(iin, "БИН/ИИН: 170540005616") == []
    # A sole entrepreneur's BIN is their IIN: still an IIN.
    assert found(iin, "БИН: 900101300126") == ["900101300126"]
    # A broken IIN under the combined label is still a candidate, also under a BIN
    # label alone (a sole entrepreneur's BIN is their IIN)...
    assert found(iin, "ИИН/БИН: 900101300123") == ["900101300123"]
    assert found(iin, "БИН: 900101300123") == ["900101300123"]
    # ...and a broken BIN is not an IIN: each number gets one type, by its shape.
    assert found(iin, "ИИН/БИН: 170540005617") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("50440123454", "50440123454"),  # 050440123454 stored as a number
        (" 50440123454 ", "50440123454"),
    ],
)
def test_a_cell_that_lost_its_leading_zero(
    recognizer: KzBinRecognizer, text: str, expected: str
) -> None:
    assert is_valid_bin("0" + expected)
    assert found(recognizer, text) == [expected]
    assert results(recognizer, text)[0].score == pytest.approx(KzBinRecognizer.LOST_ZERO_SCORE)


def test_eleven_digits_inside_text_are_not_padded(recognizer: KzBinRecognizer) -> None:
    assert found(recognizer, "заказ 50440123454") == []
    assert found(recognizer, "87015557788") == []  # a phone number


def test_iin_cell_that_lost_its_leading_zero() -> None:
    iin = KzIinRecognizer("ru", today=lambda: dt.date(2026, 12, 21))
    assert found(iin, "10221503368") == ["10221503368"]  # 010221503368, born 2001
