"""The document generator (``engine.evaluation.generator``): its gold must be right.

A wrong gold span turns a correct detection into a miss and an extra, so the values are
checked the way the recognizers check them, and the grammar against known forms.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import itertools
from collections import Counter

import phonenumbers
import pytest
import regex

from engine.core.detection.entity_types import (
    DATE_OF_BIRTH,
    EMAIL_ADDRESS,
    IP_ADDRESS,
    KZ_BIN,
    KZ_IBAN,
    KZ_ID_CARD,
    KZ_IIN,
    KZ_PASSPORT,
    ORGANIZATION,
    PAYMENT_CARD,
    PERSON,
    PHONE_NUMBER,
    RU_BANK_ACCOUNT,
    RU_INN,
    RU_OGRN,
    RU_PASSPORT,
    RU_SNILS,
    VEHICLE_CERTIFICATE,
    VEHICLE_PLATE,
    VIN,
)
from engine.evaluation.corpus import Sample
from engine.evaluation.generator import (
    _POOLS,
    KINDS,
    LANGS,
    Person,
    _sentence_dots,
    generate,
    kk_case,
    pool,
    ru_case,
)
from engine.recognizers.common.payment_card import card_digits, luhn_valid
from engine.recognizers.kazakh.bin import is_valid_bin
from engine.recognizers.kazakh.iban import is_valid_kz_iban
from engine.recognizers.kazakh.iin import is_valid_iin
from engine.recognizers.russian.identifiers import (
    account_key_valid,
    is_valid_inn,
    is_valid_ogrn,
    is_valid_snils,
)

DEV = generate("dev", count=6)
HELD_OUT = generate("held-out", count=6)
ALL = DEV + HELD_OUT


def _values(samples: list[Sample], entity_type: str) -> list[str]:
    return [s.text[a:b] for s in samples for a, b, t in s.gold if t == entity_type]


def test_the_same_arguments_give_the_same_samples() -> None:
    assert generate("dev", count=6) == DEV
    assert generate("dev", count=6, seed=1) != DEV


def test_every_language_and_kind_is_generated() -> None:
    groups = Counter((s.lang, s.kind) for s in DEV)
    assert set(groups) == {(lang, kind) for lang in LANGS for kind in KINDS}
    assert set(groups.values()) == {6}
    assert len({s.id for s in ALL}) == len(ALL)


def test_the_splits_draw_from_disjoint_halves_of_every_pool() -> None:
    for name in _POOLS:
        dev, held_out = set(pool(name, "dev")), set(pool(name, "held-out"))
        assert dev, name
        assert held_out, name
        assert not dev & held_out, name


def test_held_out_names_never_appear_in_dev() -> None:
    def words(samples: list[Sample]) -> set[str]:
        return {
            word.lower()
            for value in _values(samples, PERSON)
            for word in regex.findall(r"\p{L}{3,}", value)
        }

    assert not words(generate("dev", count=20)) & words(generate("held-out", count=20))


def test_gold_spans_are_clean_and_do_not_overlap() -> None:
    for sample in ALL:
        spans = sorted(sample.gold)
        for (_, end, _), (start, _, _) in itertools.pairwise(spans):
            assert end <= start, sample.id
        for start, end, entity_type in spans:
            value = sample.text[start:end]
            assert value, (sample.id, entity_type)
            assert value == value.strip(), (sample.id, entity_type)
            assert "\n" not in value, (sample.id, entity_type)


def test_every_occurrence_of_a_gold_value_is_gold() -> None:
    """The corpus convention: an annotated string is marked wherever it occurs."""
    for sample in ALL:
        for start, end, _ in sample.gold:
            value = sample.text[start:end]
            for match in regex.finditer(rf"(?<!\w){regex.escape(value)}(?!\w)", sample.text):
                assert any(a <= match.start() and match.end() <= b for a, b, _ in sample.gold), (
                    sample.id,
                    value,
                )


def _digits(value: str) -> str:
    return regex.sub(r"\D", "", value)


def test_identifiers_are_valid() -> None:
    today = dt.date(2026, 12, 1)
    assert all(is_valid_iin(_digits(v), today) for v in _values(ALL, KZ_IIN))
    assert all(is_valid_bin(v) for v in _values(ALL, KZ_BIN))
    assert all(is_valid_kz_iban(v) for v in _values(ALL, KZ_IBAN))
    assert all(luhn_valid(card_digits(v)) for v in _values(ALL, PAYMENT_CARD))
    assert all(is_valid_inn(v) for v in _values(ALL, RU_INN))
    assert all(is_valid_snils(_digits(v)) for v in _values(ALL, RU_SNILS))
    assert all(is_valid_ogrn(v, today) for v in _values(ALL, RU_OGRN))
    assert all(regex.fullmatch(r"0\d{8}", v) for v in _values(ALL, KZ_ID_CARD))
    assert all(regex.fullmatch(r"N ?\d{8}", v) for v in _values(ALL, KZ_PASSPORT))
    assert all(len(_digits(v)) == 10 for v in _values(ALL, RU_PASSPORT))
    assert all(regex.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", v) for v in _values(ALL, VIN))
    kinds = (KZ_IIN, KZ_BIN, KZ_IBAN, PAYMENT_CARD, RU_INN, RU_SNILS, RU_OGRN, KZ_ID_CARD,
             KZ_PASSPORT, RU_PASSPORT, RU_BANK_ACCOUNT, VEHICLE_PLATE, VIN,
             VEHICLE_CERTIFICATE)  # fmt: skip
    for kind in kinds:
        assert _values(ALL, kind), kind


def test_a_russian_account_has_the_key_of_its_bank() -> None:
    checked = 0
    for sample in ALL:
        biks = regex.findall(r"БИК(?: / BIC)?:? (04\d{7})", sample.text)
        for value in _values([sample], RU_BANK_ACCOUNT):
            assert len(biks) == 1, sample.id
            assert account_key_valid(_digits(value), biks[0]), sample.id
            checked += 1
    assert checked


def test_an_iin_encodes_its_holders_birth_date() -> None:
    for sample in ALL:
        births = {sample.text[a:b] for a, b, t in sample.gold if t == DATE_OF_BIRTH}
        iins = [_digits(sample.text[a:b]) for a, b, t in sample.gold if t == KZ_IIN]
        numeric = [b for b in births if regex.fullmatch(r"\d\d\.\d\d\.\d{4}", b)]
        if len(iins) == 1 and len(numeric) == 1:
            iin, birth = iins[0], numeric[0]
            assert birth[:6] == f"{iin[4:6]}.{iin[2:4]}.", sample.id
            assert birth[-2:] == iin[:2], sample.id


def test_phone_numbers_are_allocated_numbers() -> None:
    regions = {"8": "KZ", "0": "GB", "(": "US"}
    for value in _values(ALL, PHONE_NUMBER):
        region = None if value.startswith("+") else regions[value[0]]
        number = phonenumbers.parse(value, region)
        assert phonenumbers.is_valid_number(number), value


def test_contact_values_are_invented() -> None:
    for value in _values(ALL, EMAIL_ADDRESS):
        assert value.split("@")[1].endswith(("example.kz", "example.com", "example.org"))
    for value in _values(ALL, IP_ADDRESS):
        address = ipaddress.ip_address(value)
        documentation = any(
            address in ipaddress.ip_network(n)
            for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
        )
        assert documentation or address.is_private, value


def test_dates_of_birth_exclude_the_year_word() -> None:
    for value in _values(ALL, DATE_OF_BIRTH):
        assert not value.endswith(("г.", "г", "года")), value


@pytest.mark.parametrize(
    ("words", "female", "case", "expected"),
    [
        (("Сапаров", "Ержан", "Болатович"), False, "gen", "Сапарова Ержана Болатовича"),
        (("Петров", "Марина", "Сергеевич"), True, "acc", "Петрову Марину Сергеевну"),
        (("Петров", "Марина", "Сергеевич"), True, "gen", "Петровой Марины Сергеевны"),
        (("Иванов", "Дмитрий", "Игоревич"), False, "ins", "Ивановым Дмитрием Игоревичем"),
        (("Покровский", "Алексей", "Юрьевич"), False, "dat", "Покровскому Алексею Юрьевичу"),
        (("Покровский", "Ольга", "Павлович"), True, "ins", "Покровской Ольгой Павловной"),
        (("Смирнов", "Наталья", "Олегович"), True, "dat", "Смирновой Наталье Олеговне"),
        (("Смирнов", "Мария", "Олегович"), True, "gen", "Смирновой Марии Олеговны"),
        (("Шевченко", "Игорь", "Петрович"), False, "gen", "Шевченко Игоря Петровича"),
        (("Ким", "Айгерим", "Маратович"), True, "dat", "Ким Айгерим Маратовне"),
        (("Ким", "Артём", "Маратович"), False, "dat", "Киму Артёму Маратовичу"),
    ],
)
def test_russian_declension(
    words: tuple[str, str, str], female: bool, case: str, expected: str
) -> None:
    assert ru_case(*words, female, case) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("word", "case", "expected"),
    [
        ("Сәрсенбаев", "gen", "Сәрсенбаевтың"),
        ("Сәрсенбаев", "dat", "Сәрсенбаевқа"),
        ("Асқар", "dat", "Асқарға"),
        ("Асқар", "gen", "Асқардың"),
        ("Серік", "dat", "Серікке"),
        ("Серік", "gen", "Серіктің"),
        ("Динара", "gen", "Динараның"),
        ("Динара", "dat", "Динараға"),
        ("Айгерім", "gen", "Айгерімнің"),
        ("Әсем", "dat", "Әсемге"),
        ("Ержан", "gen", "Ержанның"),
        ("Әлиев", "dat", "Әлиевке"),
    ],
)
def test_kazakh_case_endings(word: str, case: str, expected: str) -> None:
    assert kk_case(word, case) == expected  # type: ignore[arg-type]


def test_a_kazakh_person_in_both_scripts() -> None:
    person = Person(
        "Сарсенбаев", "Айгерим", "Нурланович", True, dt.date(1990, 1, 1), True,
        "Сәрсенбаев", "Айгерім", "Нұрлан",
    )  # fmt: skip
    assert person.ru() == "Сарсенбаева Айгерим Нурлановна"
    assert person.ru("dat") == "Сарсенбаевой Айгерим Нурлановне"
    assert person.kk() == "Сәрсенбаева Айгерім Нұрланқызы"
    assert person.kk_ns("gen") == "Айгерім Сәрсенбаеваның"
    assert person.kk_initials() == "Сәрсенбаева А.Н."
    assert person.latin() == "Aygerim Sarsenbaeva"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Worked at Brightpath Media Inc.\nNext line", "Brightpath Media Inc"),
        ("Worked at Brightpath Media Inc.", "Brightpath Media Inc"),
        ("Signed by Brightpath Media Inc. The rest follows.", "Brightpath Media Inc"),
        # Inside a sentence the dot is the form's.
        ("Brightpath Media Inc. as the Supplier", "Brightpath Media Inc."),
        # A form with dots inside keeps its last dot.
        ("Worked at Brightpath Media L.L.C.", "Brightpath Media L.L.C."),
    ],
)
def test_an_organization_loses_the_dot_that_ends_a_sentence(text: str, kept: str) -> None:
    value = kept if kept.endswith(".") else kept + "."
    start = text.index(value)
    gold = [(start, start + len(value), ORGANIZATION), (0, 6, PERSON)]
    spans = _sentence_dots(text, gold)
    assert text[spans[0][0] : spans[0][1]] == kept
    assert spans[1] == (0, 6, PERSON)  # other types are left as they are
