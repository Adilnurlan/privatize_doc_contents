"""Russian identifiers (Phase 4, step 5): ИНН, СНИЛС, ОГРН / ОГРНИП, passport, bank
account, and the БИК and correspondent account reported as a BIC.

All values are invented; their check digits are computed:

* ИНН 1234567894: 1*2+2*4+3*10+4*3+5*5+6*9+7*4+8*6+9*8 = 279, 279 mod 11 = 4.
* СНИЛС 123-456-789 64: 1*9+2*8+...+9*1 = 165, over 101, 165 mod 101 = 64;
  100-200-300 30: the sum 30 is the check number.
* ОГРН 1024501234560: 102450123456 mod 11 = 10, mod 10 = 0.
* Account 40817810312345678901 under the БИК 044512345: the key 3 makes the weighted
  sum of "345" and the account end in 0.
"""

from __future__ import annotations

import datetime as dt

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.bic import BicRecognizer, normalize_bic
from engine.recognizers.common.phone import PhoneRecognizer
from engine.recognizers.kazakh.iin import KzIinRecognizer
from engine.recognizers.russian.bank_account import RuBankAccountRecognizer
from engine.recognizers.russian.identifiers import (
    account_key_valid,
    is_valid_inn,
    is_valid_ogrn,
    is_valid_snils,
    snils_check,
)
from engine.recognizers.russian.inn import RuInnRecognizer
from engine.recognizers.russian.ogrn import RuOgrnRecognizer
from engine.recognizers.russian.passport import RuPassportRecognizer
from engine.recognizers.russian.snils import RuSnilsRecognizer
from tests.detection.helpers import found, results

TODAY = dt.date(2026, 12, 21)
INN_10 = "1234567894"
INN_12 = "123456789047"
OGRN = "1024501234560"
OGRNIP = "319501234567895"
BIK = "044512345"
ACCOUNT = "40817810312345678901"
CORRESPONDENT = "30101810500000000345"
# A valid IIN (tests/detection/test_iin.py) whose digits are not a valid ИНН.
IIN = "900101300126"


# --- ИНН -------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [INN_10, "4501234568", "7712345671", INN_12, "450123456780"])
def test_valid_inn(value: str) -> None:
    assert is_valid_inn(value)


@pytest.mark.parametrize(
    "value",
    [
        "1234567895",
        "123456789048",
        "123456789057",
        "0012345678",
        "12345678901",
        "１２３４５６７８９４",
    ],
)
def test_invalid_inn(value: str) -> None:
    assert not is_valid_inn(value)


@pytest.fixture
def inn() -> RuInnRecognizer:
    return RuInnRecognizer("ru")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"ИНН {INN_10}", [INN_10]),
        (f"ИНН/КПП {INN_10}/450101001", [INN_10]),
        (f"INN: {INN_12}", [INN_12]),
        (f"Идентификационный номер налогоплательщика: {INN_12}", [INN_12]),
        # Ten digits without the label: a phone number or a sum as often as a ИНН.
        (f"номер {INN_10}", []),
        # Twelve, both check digits right: no label needed.
        (f"номер {INN_12}", [INN_12]),
        (f"заказ {INN_12[:-1]}8", []),
    ],
)
def test_inn_in_text(inn: RuInnRecognizer, text: str, expected: list[str]) -> None:
    assert found(inn, text) == expected


def test_inn_with_wrong_check_digits_under_the_label_gets_a_low_score(
    inn: RuInnRecognizer,
) -> None:
    (result,) = results(inn, "ИНН 1234567895")
    assert result.score == pytest.approx(RuInnRecognizer.CONTEXT_ONLY_SCORE)
    assert result.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN


def test_twelve_digits_go_to_the_closer_label() -> None:
    """A valid IIN under "ИНН" is a ИНН (with a low score, its check digits being wrong
    for one), and under "ИИН" an IIN; without a label a valid IIN stays an IIN."""
    russian, kazakh = RuInnRecognizer("ru"), KzIinRecognizer("ru", today=lambda: TODAY)
    assert found(russian, f"ИНН {IIN}") == [IIN]
    assert found(kazakh, f"ИНН {IIN}") == []
    assert found(russian, f"ИИН {IIN}") == []
    assert found(kazakh, f"ИИН {IIN}") == [IIN]
    assert found(russian, IIN) == []
    assert found(kazakh, IIN) == [IIN]
    assert found(russian, f"Идентификационный номер налогоплательщика (ИНН): {IIN}") == [IIN]


# --- СНИЛС -----------------------------------------------------------------------------


def test_snils_check_number() -> None:
    assert snils_check("123456789") == 64
    assert snils_check("100200300") == 30
    assert is_valid_snils("12345678964")
    assert not is_valid_snils("12345678965")
    # Up to 001-001-998 there is no check number.
    assert not is_valid_snils("00100199800")


@given(st.text(alphabet="0123456789", min_size=9, max_size=9))
def test_snils_check_number_is_two_digits(head: str) -> None:
    assert 0 <= snils_check(head) <= 99


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("СНИЛС 123-456-789 64", ["123-456-789 64"]),
        ("123-456-789 64", ["123-456-789 64"]),  # its own shape: no label needed
        ("123 456 789 64", ["123 456 789 64"]),
        ("СНИЛС: 12345678964", ["12345678964"]),
        ("номер 12345678964", []),  # 11 bare digits: also a phone number
        ("123-456-789 65", []),
        ("СНИЛС 123-456-789 65", ["123-456-789 65"]),  # a typo under the label
        ("СНИЛС 001-001-998 00", ["001-001-998 00"]),  # an old number, no check number
        ("1-123-456-789 64", []),  # part of a longer run
    ],
)
def test_snils_in_text(text: str, expected: list[str]) -> None:
    assert found(RuSnilsRecognizer("ru"), text) == expected


# --- ОГРН / ОГРНИП ---------------------------------------------------------------------


@pytest.mark.parametrize("value", [OGRN, "1197712345676", "5214500000017", OGRNIP])
def test_valid_ogrn(value: str) -> None:
    assert is_valid_ogrn(value, TODAY)


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("1024501234561", "check digit"),
        ("2024501234569", "record kind 2 is not an ОГРН"),
        ("1014501234560", "year 2001, before the register"),
        ("1294501234565", "year 2029, in the future"),
        ("119501234567891", "an ОГРНИП starts with 3"),
        ("319501234567896", "check digit"),
    ],
)
def test_invalid_ogrn(value: str, why: str) -> None:
    assert not is_valid_ogrn(value, TODAY), why


def test_ogrn_in_text() -> None:
    recognizer = RuOgrnRecognizer("ru", today=lambda: TODAY)
    text = f"ОГРН {OGRN}, ОГРНИП {OGRNIP}, номер 1024501234561, ОГРН 1024501234561"
    by_value = [(text[r.start : r.end], r.score) for r in results(recognizer, text)]
    assert by_value == [
        (OGRN, pytest.approx(RuOgrnRecognizer.VALID_SCORE + RuOgrnRecognizer.CONTEXT_BOOST)),
        (OGRNIP, pytest.approx(RuOgrnRecognizer.VALID_SCORE + RuOgrnRecognizer.CONTEXT_BOOST)),
        ("1024501234561", pytest.approx(RuOgrnRecognizer.CONTEXT_ONLY_SCORE)),
    ]


# --- Passport --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Паспорт: 4506 123456", ["4506 123456"]),
        ("паспорт 45 06 123456, выдан", ["45 06 123456"]),
        ("Паспорт серия 45 06 № 123456", ["45 06 № 123456"]),
        ("серия 4506 номер 123456", ["4506 номер 123456"]),
        ("серии 4506, № 123456", ["4506, № 123456"]),
        ("Паспорт гражданина Российской Федерации: 4506123456", ["4506123456"]),
        ("Загранпаспорт: 75 1234567", ["75 1234567"]),
        ("Passport: 4506 123456", ["4506 123456"]),
        # No label: ten digits are a phone number as often.
        ("тел. 4506 123456", []),
        ("4506 123456", []),
        # The label belongs to the first number.
        ("Паспорт: 4506 123456, договор 4507 654321", ["4506 123456"]),
    ],
)
def test_passport_in_text(text: str, expected: list[str]) -> None:
    assert found(RuPassportRecognizer("ru"), text) == expected


def test_a_passport_is_not_a_phone() -> None:
    phone = PhoneRecognizer("ru")
    assert found(phone, "Паспорт: 4506 123456") == []
    assert found(phone, "ИНН 4956123456") == []
    # A number with "+" is a phone wherever it is.
    assert found(phone, "Паспорт: +7 916 123-45-67") == ["+7 916 123-45-67"]
    assert found(phone, "тел. 8 916 123 45 67") == ["8 916 123 45 67"]


# --- Bank accounts ---------------------------------------------------------------------


def test_account_key() -> None:
    assert account_key_valid(ACCOUNT, BIK)
    assert not account_key_valid("40817810412345678901", BIK)
    assert not account_key_valid(ACCOUNT, "044512346")
    assert account_key_valid(CORRESPONDENT, BIK)
    assert not account_key_valid(ACCOUNT, "123456789")  # not a Russian БИК


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"р/с {ACCOUNT}, БИК {BIK}", [ACCOUNT]),
        (f"{ACCOUNT} в банке с БИК {BIK}", [ACCOUNT]),  # the key: no label needed
        ("р/с 40817 810 3 1234 5678901, БИК 044512345", ["40817 810 3 1234 5678901"]),
        (f"р/с {ACCOUNT}", [ACCOUNT]),  # label, no БИК to check the key with
        (f"номер {ACCOUNT}", []),
        (f"номер 40817810412345678901, БИК {BIK}", []),  # the key disagrees
        (f"к/с {CORRESPONDENT}, БИК {BIK}", []),  # the bank's, a BIC
        # Twenty zeros pass the key with this БИК; a balance account never starts with 0.
        (f"{'0' * 20}, БИК {BIK}", []),
    ],
)
def test_account_in_text(text: str, expected: list[str]) -> None:
    assert found(RuBankAccountRecognizer("ru"), text) == expected


def test_account_scores() -> None:
    recognizer = RuBankAccountRecognizer("ru")
    (keyed,) = results(recognizer, f"{ACCOUNT}, БИК {BIK}")
    (labelled,) = results(recognizer, f"р/с {ACCOUNT}")
    assert keyed.score == pytest.approx(RuBankAccountRecognizer.KEYED_SCORE)
    assert keyed.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN_VALIDATED
    assert labelled.score == pytest.approx(RuBankAccountRecognizer.LABEL_ONLY_SCORE)


def test_bik_and_correspondent_account_are_bics() -> None:
    bic = BicRecognizer("ru")
    assert found(bic, f"БИК {BIK}, к/с {CORRESPONDENT}") == [BIK, CORRESPONDENT]
    assert sorted(found(bic, f"{CORRESPONDENT}, БИК {BIK}")) == [BIK, CORRESPONDENT]
    assert found(bic, f"номер {BIK}") == []  # nine digits are also an ID card number
    assert found(bic, f"к/с {CORRESPONDENT}") == [CORRESPONDENT]
    assert normalize_bic("3010 1810 5000 0000 0345") == CORRESPONDENT
    assert normalize_bic("caspkzkaxxx") == "CASPKZKA"


def test_explanations_never_contain_the_value() -> None:
    text = f"ИНН {INN_12}, СНИЛС 123-456-789 64, ОГРН {OGRN}, паспорт 4506 123456, р/с {ACCOUNT}"
    recognizers = [
        RuInnRecognizer("ru"),
        RuSnilsRecognizer("ru"),
        RuOgrnRecognizer("ru", today=lambda: TODAY),
        RuPassportRecognizer("ru"),
        RuBankAccountRecognizer("ru"),
    ]
    for recognizer in recognizers:
        for result in results(recognizer, text):
            explanation = str(result.analysis_explanation.textual_explanation)
            assert not any(c.isdigit() for c in explanation), explanation
