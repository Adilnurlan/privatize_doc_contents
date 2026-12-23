"""Kazakhstan ID card and passport numbers, and IINs written in groups (Phase 4, step 5).
All numbers are invented."""

from __future__ import annotations

import datetime as dt

import pytest

from engine.recognizers.kazakh.bin import KzBinRecognizer
from engine.recognizers.kazakh.id_documents import KzIdCardRecognizer, KzPassportRecognizer
from engine.recognizers.kazakh.iin import KzIinRecognizer
from tests.detection.helpers import found, results

TODAY = dt.date(2026, 12, 21)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Удостоверение личности № 012345678 выдано МВД РК", ["012345678"]),
        ("удостоверения личности 012345678", ["012345678"]),
        ("Удостоверение личности гражданина РК № 012345678", ["012345678"]),
        ("уд. личности 012345678", ["012345678"]),
        ("Жеке куәлік № 012345678, берген ҚР ІІМ", ["012345678"]),
        ("Jeke kuälık № 012345678", ["012345678"]),  # Kazakh Latin, 2021
        ("Jeke kýálik № 012345678", ["012345678"]),  # 2018
        ("ID card No.: 012345678", ["012345678"]),
        # Nine digits without the label: an order, a БИК, a sum.
        ("заказ 012345678", []),
        ("Удостоверение личности № 0123456789", []),  # ten digits
        # The label belongs to the first number.
        ("Удостоверение № 012345678, приказ 087654321", ["012345678"]),
    ],
)
def test_id_card(text: str, expected: list[str]) -> None:
    assert found(KzIdCardRecognizer("ru"), text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Паспорт: N12345678", ["N12345678"]),
        ("N12345678", ["N12345678"]),
        ("Passport No.: N 12345678", ["N 12345678"]),
        ("Төлқұжат: N12345678", ["N12345678"]),
        ("Tölqūjat: N 12345678", ["N 12345678"]),
        # "N" for "number" in a Russian text.
        ("Договор N 12345678", []),
        ("Договор N12345678 от 01.02.2025", []),
        ("Номер заказа N12345678", []),
        ("Invoice N12345678", []),
        ("Паспорт N12345678, договор N87654321", ["N12345678"]),
        ("N1234567", []),  # seven digits
        ("N123456789", []),  # nine
        ("SN12345678", []),
        ("N12345678-A", []),
    ],
)
def test_passport(text: str, expected: list[str]) -> None:
    assert found(KzPassportRecognizer("ru"), text) == expected


def test_passport_scores() -> None:
    recognizer = KzPassportRecognizer("ru")
    (bare,) = results(recognizer, "N12345678")
    (labelled,) = results(recognizer, "Паспорт: N12345678")
    assert bare.score == pytest.approx(KzPassportRecognizer.SCORE)
    assert labelled.score == pytest.approx(
        KzPassportRecognizer.SCORE + KzPassportRecognizer.CONTEXT_BOOST
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ИИН: 900101 300126", ["900101 300126"]),
        ("ЖСН 9001 0130 0126", ["9001 0130 0126"]),
        ("ИИН 900101\u00a0300126", ["900101\u00a0300126"]),
        ("900101 300126", ["900101 300126"]),  # the check digit: no label needed
        # Groups of a longer run: a card, a table of numbers.
        ("4400 9001 0130 0126", []),
        ("9001 0130 0126 4400", []),
        ("12 900101 300126", []),
        ("900101 300123", []),  # wrong check digit, no label
    ],
)
def test_iin_in_groups(text: str, expected: list[str]) -> None:
    assert found(KzIinRecognizer("ru", today=lambda: TODAY), text) == expected


def test_bin_in_groups() -> None:
    # 170540005616: a valid BIN (tests/detection/test_bin.py).
    recognizer = KzBinRecognizer("ru")
    assert found(recognizer, "БИН 170540 005616") == ["170540 005616"]
    assert found(recognizer, "БСН 1705 4000 5616") == ["1705 4000 5616"]
