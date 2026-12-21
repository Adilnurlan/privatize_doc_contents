import datetime as dt

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.kazakh.iin import (
    KzIinRecognizer,
    iin_birth_date,
    iin_check_digit,
    is_valid_iin,
)
from tests.detection.helpers import found, results

TODAY = dt.date(2026, 12, 21)

# Hand-verified vectors (all synthetic):
#   900101300126: 9*1+1*4+1*6+3*7+1*10+2*11 = 72, 72 mod 11 = 6
#   850715400004: weights 1..11 give 109 mod 11 = 10, so weights 3..11,1,2: 169 mod 11 = 4
#   85071540003?: both weightings give 10, so no check digit exists (never issued)
VALID = ["900101300126", "850715400004", "030625600305", "751231400103"]


@pytest.fixture
def recognizer() -> KzIinRecognizer:
    return KzIinRecognizer("ru", today=lambda: TODAY)


def test_check_digit_vectors() -> None:
    assert iin_check_digit("90010130012") == 6
    assert iin_check_digit("85071540000") == 4
    assert iin_check_digit("85071540003") is None


@pytest.mark.parametrize("value", VALID)
def test_valid_vectors(value: str) -> None:
    assert is_valid_iin(value, TODAY)


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("900101300123", "wrong check digit"),
        ("901301300120", "month 13"),
        ("900230300121", "30 February"),
        ("900101700124", "century digit 7"),
        ("900101000127", "century digit 0"),
        ("990240001237", "BIN: day 40"),
        ("990228500808", "checksum ok, but born in 2099"),
        ("85071540003" + "0", "never issued"),
        ("9001013001", "too short"),
        ("９００１０１３００１２６", "full-width digits"),
    ],
)
def test_invalid_values(value: str, why: str) -> None:
    assert not is_valid_iin(value, TODAY), why


def test_birth_date_and_century() -> None:
    assert iin_birth_date("900101300126") == dt.date(1990, 1, 1)
    assert iin_birth_date("030625600305") == dt.date(2003, 6, 25)


@pytest.mark.parametrize(
    "text",
    [
        "ИИН: 900101300126",
        "ИИН900101300126",
        "ЖСН 900101300126 берілді",
        "IIN 900101300126.",
        "номер (900101300126)",
        "900101300126",
    ],
)
def test_finds_valid_iin_in_context(recognizer: KzIinRecognizer, text: str) -> None:
    assert found(recognizer, text) == ["900101300126"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1900101300126", []),  # 13 digits
        ("90010130012", []),  # 11 digits
        ("KZ900101300126", []),  # glued to Latin letters (IBAN-like)
        ("900101300126A", []),
        ("order 900101300123", []),  # checksum fails and no IIN label
        # The label belongs to the first number only.
        ("ИИН: 900101300126, заказ 900101300123", ["900101300126"]),
    ],
)
def test_rejects_non_iin_numbers(
    recognizer: KzIinRecognizer, text: str, expected: list[str]
) -> None:
    assert found(recognizer, text) == expected


def test_scores_and_methods(recognizer: KzIinRecognizer) -> None:
    text = "ИИН 900101300126\nбез метки 850715400004\nИИН 900101300123"
    by_value = {text[r.start : r.end]: r for r in results(recognizer, text)}
    labelled, bare, typo = (
        by_value["900101300126"],
        by_value["850715400004"],
        by_value["900101300123"],
    )
    assert labelled.score == pytest.approx(1.0)
    assert bare.score == pytest.approx(KzIinRecognizer.VALID_SCORE)
    assert typo.score == pytest.approx(KzIinRecognizer.CONTEXT_ONLY_SCORE)
    assert labelled.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN_VALIDATED
    assert typo.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN


def test_explanations_never_contain_the_value(recognizer: KzIinRecognizer) -> None:
    for result in results(recognizer, "ИИН 900101300126 и ИИН 900101300123"):
        assert "9001013" not in str(result.analysis_explanation.textual_explanation)


@given(st.text(alphabet="0123456789", min_size=11, max_size=11))
def test_check_digit_makes_checksum_hold(prefix: str) -> None:
    check = iin_check_digit(prefix)
    if check is None:
        assert all(not is_valid_iin(prefix + str(d), TODAY) for d in range(10))
        return
    candidate = prefix + str(check)
    wrong = prefix + str((check + 1) % 10)
    assert not is_valid_iin(wrong, TODAY)
    # Valid only if the date part is valid too.
    birth = iin_birth_date(candidate)
    assert is_valid_iin(candidate, TODAY) == (birth is not None and birth <= TODAY)
