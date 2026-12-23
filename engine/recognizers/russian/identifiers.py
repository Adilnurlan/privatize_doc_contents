"""Russian identifiers: check digits, shapes and labels (Phase 4, step 5).

* **ИНН** (taxpayer number). 10 digits for an organization: the 10th digit is the sum of
  the first nine times 2, 4, 10, 3, 5, 9, 4, 6, 8, modulo 11, modulo 10. 12 digits for a
  person or a sole entrepreneur: the 11th digit is the first ten times 7, 2, 4, 10, 3, 5,
  9, 4, 6, 8; the 12th the first eleven times 3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8; each
  modulo 11, modulo 10.
* **СНИЛС** (pension insurance number), ``XXX-XXX-XXX YY``: the first nine digits times
  9..1; a sum under 100 is the check number, 100 and 101 give 00, a larger sum is taken
  modulo 101 first (100 again gives 00). Numbers up to 001-001-998 have no check number.
* **ОГРН** (state registration number of an organization), 13 digits: the first twelve as
  a number modulo 11, modulo 10. **ОГРНИП** (of a sole entrepreneur), 15 digits: the
  first fourteen modulo 13, modulo 10. The first digit is the kind of record (1 or 5 for
  an ОГРН, 3 for an ОГРНИП), the next two the year it was made (2002 on).
* **БИК** (bank code), 9 digits: ``04`` (Russia), region, subdivision, bank.
* **Bank account**, 20 digits: the 9th digit is a key. Under a bank's БИК the last three
  digits of the БИК and the 20 digits, times 7, 1, 3 repeated, keep the last digit of
  each product; their sum ends in 0. A correspondent account (``30101…``) is the bank's
  own at the central bank, checked with ``0`` and the 5th and 6th digits of the БИК.
* **Passport**: a series of four digits (region and year of issue) and a number of six;
  no check digit. A passport for travel abroad: two and seven.

The algorithms are the published ones (Federal Tax Service, Pension Fund, Central Bank
regulation 385-P for the account key); the test values are computed, not copied.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Final

import regex

from engine.recognizers.base import context_pattern

__all__ = [
    "ACCOUNT_LABELS",
    "BIK_LABELS",
    "CORRESPONDENT_LABELS",
    "INN_LABELS",
    "OGRN_LABELS",
    "PASSPORT_LABELS",
    "SNILS_LABELS",
    "account_key_valid",
    "find_accounts",
    "find_biks",
    "is_correspondent",
    "is_ru_bik",
    "is_valid_inn",
    "is_valid_ogrn",
    "is_valid_snils",
    "snils_check",
]

_INN_10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN_11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN_12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)

INN_LABELS: Final = ("инн", "inn", "налогоплательщика", "taxpayer identification")
SNILS_LABELS: Final = (
    "снилс",
    "страховой номер",
    "страхового номера",
    "страховое свидетельство",
    "snils",
)
OGRN_LABELS: Final = (
    "огрн",
    "огрнип",
    "ogrn",
    "ogrnip",
    "основной государственный регистрационный",
    "государственный регистрационный номер",
)
PASSPORT_LABELS: Final = (
    "паспорт",
    "паспорт гражданина российской федерации",
    "паспорт гражданина рф",
    "паспорт рф",
    "passport",
    "серия",
    "серии",
    "серию",
    "загранпаспорт",
    "заграничный паспорт",
)
ACCOUNT_LABELS: Final = (
    "р/с",
    "р/сч",
    "р/счет",
    "р/счёт",
    "расчетный счет",
    "расчётный счёт",
    "расчетного счета",
    "расчётного счёта",
    "лицевой счет",
    "лицевой счёт",
    "текущий счет",
    "текущий счёт",
    "номер счета",
    "номер счёта",
    "счет получателя",
    "счёт получателя",
    "счет №",
    "счёт №",
    "счет",
    "счёт",
    "сч.",
    "account",
)
CORRESPONDENT_LABELS: Final = (
    "к/с",
    "к/сч",
    "кор. счет",
    "кор. счёт",
    "корр. счет",
    "корр. счёт",
    "корреспондентский",
    "корсчет",
    "корсчёт",
    "correspondent account",
)
BIK_LABELS: Final = ("бик", "bik", "bic")

_DIGITS = regex.compile(r"\d")


def _weighted(digits: str, weights: Iterable[int]) -> int:
    return sum(int(d) * w for d, w in zip(digits, weights, strict=False))


def _ascii_digits(value: str, *lengths: int) -> bool:
    return len(value) in lengths and value.isascii() and value.isdigit()


def is_valid_inn(value: str) -> bool:
    """A 10- or 12-digit ИНН with correct check digits. ``00`` is no region."""
    if not _ascii_digits(value, 10, 12) or value.startswith("00"):
        return False
    if len(value) == 10:
        return _weighted(value, _INN_10) % 11 % 10 == int(value[9])
    return _weighted(value, _INN_11) % 11 % 10 == int(value[10]) and _weighted(
        value, _INN_12
    ) % 11 % 10 == int(value[11])


# The smallest number with a check number (001-001-999).
_SNILS_CHECKED_FROM = 1001999


def snils_check(first_nine: str) -> int:
    total = _weighted(first_nine, range(9, 0, -1))
    if total > 101:
        total %= 101
    return 0 if total in (100, 101) else total


def is_valid_snils(value: str) -> bool:
    """11 digits with the right check number. Numbers without one are not "valid": only
    a label makes them a СНИЛС."""
    if not _ascii_digits(value, 11) or int(value[:9]) < _SNILS_CHECKED_FROM:
        return False
    return snils_check(value[:9]) == int(value[9:])


def is_valid_ogrn(value: str, today: dt.date | None = None) -> bool:
    """A 13-digit ОГРН (record kind 1 or 5) or a 15-digit ОГРНИП (3), with its year and
    check digit."""
    if not _ascii_digits(value, 13, 15):
        return False
    kind = value[0]
    if (len(value) == 13 and kind not in "15") or (len(value) == 15 and kind != "3"):
        return False
    year = 2000 + int(value[1:3])
    if not 2002 <= year <= (today or dt.date.today()).year:
        return False
    if len(value) == 13:
        return int(value[:12]) % 11 % 10 == int(value[12])
    return int(value[:14]) % 13 % 10 == int(value[14])


def is_ru_bik(value: str) -> bool:
    return _ascii_digits(value, 9) and value.startswith("04")


def is_correspondent(account: str) -> bool:
    """A bank's correspondent account at the central bank (balance account 30101)."""
    return account.startswith("30101")


_KEY_WEIGHTS = ((7, 1, 3) * 8)[:23]  # the 3 digits from the БИК and the 20


def account_key_valid(account: str, bik: str) -> bool:
    """Whether the account's key (its 9th digit) agrees with the bank's БИК."""
    if not _ascii_digits(account, 20) or not is_ru_bik(bik):
        return False
    prefix = "0" + bik[4:6] if is_correspondent(account) else bik[6:9]
    digits = prefix + account
    return sum(int(d) * w % 10 for d, w in zip(digits, _KEY_WEIGHTS, strict=True)) % 10 == 0


# A БИК: 9 digits starting "04", not glued to other digits or letters.
_BIK = regex.compile(r"(?<![0-9A-Za-z])04[0-9]{7}(?![0-9A-Za-z])")
# An account: 20 digits, written together or in the groups banks print (5-3-1-4-7,
# 4-4-4-4-4), with spaces; not part of a longer run of digit groups.
_ACCOUNT = regex.compile(
    r"(?<![0-9A-Za-z])(?<![0-9][ \u00a0])"
    r"(?:[1-9][0-9]{19}"
    r"|[1-9][0-9]{4}[ \u00a0][0-9]{3}[ \u00a0][0-9][ \u00a0][0-9]{4}[ \u00a0][0-9]{7}"
    r"|[1-9][0-9]{3}(?:[ \u00a0][0-9]{4}){4})"
    r"(?![0-9A-Za-z])(?![ \u00a0][0-9])"
)


def find_biks(text: str) -> list[str]:
    """Every БИК-shaped number of the text: what an account's key is checked with."""
    return [m.group() for m in _BIK.finditer(text)]


def find_accounts(text: str) -> list[tuple[int, int, str]]:
    """Spans of 20-digit accounts and their digits. The first five digits are a balance
    account, whose first digit is never 0: twenty zeros (a DOCX font table holds them)
    are no account."""
    return [
        (m.start(), m.end(), "".join(_DIGITS.findall(m.group()))) for m in _ACCOUNT.finditer(text)
    ]


# Compiled once, shared by the recognizers and the phone recognizer's exclusions.
INN_LABEL_RE = context_pattern(INN_LABELS)
SNILS_LABEL_RE = context_pattern(SNILS_LABELS)
OGRN_LABEL_RE = context_pattern(OGRN_LABELS)
PASSPORT_LABEL_RE = context_pattern(PASSPORT_LABELS)
ACCOUNT_LABEL_RE = context_pattern(ACCOUNT_LABELS)
CORRESPONDENT_LABEL_RE = context_pattern(CORRESPONDENT_LABELS)
BIK_LABEL_RE = context_pattern(BIK_LABELS)
