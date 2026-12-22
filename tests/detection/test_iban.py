import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.kazakh.iban import (
    KzIbanRecognizer,
    compact_iban,
    is_valid_iban,
    is_valid_kz_iban,
)
from tests.detection.helpers import found, results


def kz_iban(bban: str) -> str:
    number = "".join(str(int(c, 36)) for c in bban + "KZ00")
    return f"KZ{98 - int(number) % 97:02d}{bban}"


def grouped(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


# Check digits computed for invented accounts (mod 97 = 1), with invented bank codes.
VALID = ["KZ89998KZT0000012345", "KZ549990000000000077", "KZ88997B000000004321"]
# The example in the SWIFT IBAN registry.
REGISTRY_EXAMPLE = "KZ86125KZT5004100100"


@pytest.fixture
def recognizer() -> KzIbanRecognizer:
    return KzIbanRecognizer("ru")


@pytest.mark.parametrize("value", [*VALID, REGISTRY_EXAMPLE])
def test_valid_vectors(value: str) -> None:
    assert is_valid_kz_iban(value)
    assert is_valid_kz_iban(grouped(value))
    assert is_valid_kz_iban(value.lower())


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("KZ89998KZT0000012346", "wrong check digits"),
        ("KZ98998KZT0000012345", "check digits swapped"),
        ("KZ89998KZT000001234", "19 characters"),
        ("KZ89998KZT00000123456", "21 characters"),
        (kz_iban("99AKZT0000012345"), "bank code not digits (check digits right)"),
        ("DE89370400440532013000", "valid, but German"),
        ("KZ89998KZT00000123.5", "punctuation"),
    ],
)
def test_invalid_values(value: str, why: str) -> None:
    assert not is_valid_kz_iban(value), why


def test_generic_check_accepts_other_countries() -> None:
    assert is_valid_iban("DE89 3704 0044 0532 0130 00")  # the standard's own example
    assert not is_valid_iban("DE88 3704 0044 0532 0130 00")


@pytest.mark.parametrize(
    "text",
    [
        "ИИК KZ89998KZT0000012345",
        "ИИК: KZ89 998K ZT00 0001 2345.",
        "IBAN KZ89998KZT0000012345, KZT",
        "р/с KZ89998KZT0000012345",
        "ЖСК KZ89998KZT0000012345 берілді",
        "(KZ89998KZT0000012345)",
        "ИИКKZ89998KZT0000012345",  # Cyrillic letters may touch it
        "KZ89998KZT0000012345",  # no label: the checksum is enough
        "ИИК KZ89  998K ZT00 0001 2345",  # two spaces
        "ИИК KZ89\t998K\tZT00\t0001\t2345",
        "ИИК KZ89\u202f998K\u202fZT00\u202f0001\u202f2345",  # narrow no-break spaces
        "ИИК KZ89-998K-ZT00-0001-2345",
        "ИИК КZ89998KZT0000012345",  # Cyrillic К typed in the Russian layout
        "Счёт KZ89 998K \nZT00 0001 2345",  # a space before the line break
    ],
)
def test_finds_iban_in_context(recognizer: KzIbanRecognizer, text: str) -> None:
    assert [compact_iban(v) for v in found(recognizer, text)] == ["KZ89998KZT0000012345"]


def test_print_form_wrapped_over_a_line(recognizer: KzIbanRecognizer) -> None:
    text = "ИИК KZ89 998K ZT00\n0001 2345 в банке"
    assert found(recognizer, text) == ["KZ89 998K ZT00\n0001 2345"]


@pytest.mark.parametrize(
    "text",
    [
        "XKZ89998KZT0000012345",  # glued to a Latin letter
        "KZ89998KZT0000012345KZT",
        "KZ89998KZT00000123455",  # longer
        "код KZ89998KZT0000012346",  # checksum fails, no account label
        "KZ89 998K ZT00\n\n0001 2345",  # a blank line is not a wrap
        "KZ 1234 5678",
        "KZ89    998K    ZT00    0001    2345",  # wider gaps are layout, not one value
    ],
)
def test_rejects_non_ibans(recognizer: KzIbanRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_scores_and_methods(recognizer: KzIbanRecognizer) -> None:
    text = "ИИК KZ89998KZT0000012345\nбез метки KZ549990000000000077\nИИК KZ89998KZT0000012346"
    by_value = {text[r.start : r.end]: r for r in results(recognizer, text)}
    labelled = by_value["KZ89998KZT0000012345"]
    bare = by_value["KZ549990000000000077"]
    typo = by_value["KZ89998KZT0000012346"]
    assert labelled.score == pytest.approx(1.0)
    assert bare.score == pytest.approx(KzIbanRecognizer.VALID_SCORE)
    assert typo.score == pytest.approx(KzIbanRecognizer.CONTEXT_ONLY_SCORE)
    assert labelled.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN_VALIDATED
    assert typo.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN


def test_explanations_never_contain_the_value(recognizer: KzIbanRecognizer) -> None:
    for result in results(recognizer, "ИИК KZ89998KZT0000012345 и ИИК KZ89998KZT0000012346"):
        assert "998KZT" not in str(result.analysis_explanation.textual_explanation)


@given(
    st.text(alphabet="0123456789", min_size=3, max_size=3),
    st.text(alphabet="0123456789ABCDEFGHJKLMNPRSTUVWXYZ", min_size=13, max_size=13),
)
def test_computed_check_digits_validate_and_one_digit_change_breaks_them(
    bank: str, account: str
) -> None:
    iban = kz_iban(bank + account)
    assert is_valid_kz_iban(iban)
    # mod 97 catches every change of one digit for another (a letter for a digit changes
    # the length of the number and is not always caught).
    position = 4  # first digit of the bank code
    replacement = "1" if iban[position] != "1" else "2"
    assert not is_valid_kz_iban(iban[:position] + replacement + iban[position + 1 :])


def test_spellings_share_the_compact_form() -> None:
    spellings = ["KZ89 998K ZT00 0001 2345", "kz89-998k-zt00-0001-2345", "КZ89998KZT0000012345"]
    assert {compact_iban(v) for v in spellings} == {"KZ89998KZT0000012345"}


def test_find_kz_ibans_returns_only_valid_ones() -> None:
    from engine.recognizers.kazakh.iban import find_kz_ibans

    text = "KZ89 998K ZT00 0001 2345 и KZ89 998K ZT00 0001 2346"
    assert find_kz_ibans(text) == [(0, 24)]
