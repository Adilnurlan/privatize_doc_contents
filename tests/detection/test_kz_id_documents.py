"""Kazakhstan ID card and passport numbers, and IINs written in groups (Phase 4, step 5).
All numbers are invented."""

from __future__ import annotations

import datetime as dt

import pytest

from engine.recognizers.kazakh.bin import KzBinRecognizer
from engine.recognizers.kazakh.id_documents import (
    KzIdCardRecognizer,
    KzPassportRecognizer,
    find_far_id_numbers,
    is_document_title,
    is_id_card_title,
)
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
    "text",
    [
        # Short forms of the label.
        "Удостоверение № {n}", "удостоверением личности №{n}", "УДОСТОВЕРЕНИЕ ЛИЧНОСТИ № {n}",
        "уд.личности № {n}", "уд. личн. № {n}", "уд.личн. {n}", "уд. лич. {n}", "уд. л. {n}",
        "удост. личности № {n}", "удост. личн. № {n}", "уд-ние № {n}", "уд-е личности № {n}",
        "у/л № {n}", "у.л. № {n}", "УЛ № {n}", "УЛ: {n}", "УДЛ № {n}", "УЛ РК {n}", "Уд. № {n}",
        "Документ, удостоверяющий личность: {n}", "документ удостоверяющий личность № {n}",
        "Номер документа: {n}", "Документ № {n}", "№ документа {n}, выдан 12.03.2019",
        # Whose it is, and words written short or cut at the end of a line.
        "удост-ие личности гражданина РК № {n}", "Удост–ие личности гр-на РК №{n}",
        "удост-ие личности гражданина Республики Казахстан № {n}", "удост-ие № {n}",
        "удост-ие личности гражданина РК {n}", "удостоверение личности гр. РК № {n}",
        "удост-ие личности гражданина РК от 12.03.2019 № {n}", "уд.личн.гр.РК № {n}",
        "уд-ие личн. гражд-на РК № {n}", "уд/личности гражданина РК № {n}",
        "УЛ гр-на РК № {n}", "УЛ гражданина РК № {n}", "ҚР азаматының жеке куәлігі № {n}",
        "жеке куәлік ҚР азаматының № {n}", "удостовере-\nние личности гражданина РК № {n}",
        "удосто-\nверение личности № {n}", "удост-ие\nличности гражданина РК\n№ {n}",
        # Kazakh, also with the letters of another keyboard.
        "жеке куәлігінің нөмірі {n}", "Жеке куәлiк № {n}", "Жеке куəлік № {n}", "жеке куалик {n}",
        "Jeke kualik № {n}", "Jeke kyalik № {n}", "zheke kualigi {n}",
        "жеке бас куәлігі № {n}", "Жеке басын куәландыратын құжат № {n}", "құжат нөмірі {n}",
        "ID: {n}", "ID No. {n}", "Identity document No. {n}", "Document number: {n}",
        "National ID {n}", "personal ID {n}", "Identity card number {n}",
        # The date and the ministry between the label and the number.
        "удостоверение личности от 12.03.2019 № {n}",
        "удостоверение личности выдано МВД РК 12 марта 2019 г. № {n}",
        "удостоверение личности, выданное Министерством внутренних дел\nРК от 12.03.2019 за № {n}",
        "удостоверение личности, выданное УВД г. Актобе 12.03.2019, № {n}",
        # The number written with the sign or the next word.
        "Удостоверение личности N{n}", "Удостоверение личности No{n}",
        "Удостоверение личности № {n}МВД",
    ],
)  # fmt: skip
def test_id_card_labels(text: str) -> None:
    assert found(KzIdCardRecognizer("ru"), text.format(n="012345678")) == ["012345678"]


def test_whose_card_it_is_takes_no_distance() -> None:
    label = "удост-ие личности гражданина Республики Казахстан"
    for sign in ("", "№ ", "номер "):  # not by the zero first
        assert found(KzIdCardRecognizer("ru"), f"{label} {sign}512345678") == ["512345678"]


@pytest.mark.parametrize(
    "number",
    [
        "012 345 678", "0123 45678", "01 2345678", "012-345-678", "0 1 2 3 4 5 6 7 8",
        "012\u00a0345\u00a0678", "012 345\n678", "0123\n45678",
    ],
)  # fmt: skip
def test_id_card_in_groups(number: str) -> None:
    text = f"Удостоверение личности № {number} 12.03.2019"
    assert found(KzIdCardRecognizer("ru"), text) == [number]


@pytest.mark.parametrize(
    "text",
    [
        # Another number after the label, or another label before the number.
        "Удостоверение личности: копия. Договор № 012345678",
        "удостоверение личности от 12.03.2019, доверенность № 123456789",
        "удостоверение личности № 12, стр. 3, № 012345678",
        "удостоверение - договор № 012345678",
        "удостоверение личности.\n\nСписок № 012345678",
        "Предъявите удостоверение личности. Тел. 701 234 567",
        "Удостоверение личности требуется при получении 100 000 000 тенге",
        "Удостоверение личности № 012 345 678 90",
        # A short label is a street, a bill or any number, too.
        "ул. Абая, 012345678", "УЛ 123456789", "Номер документа 000000123", "ID: 123456789",
        "Документ подписан, заказ 012345678",
    ],
)  # fmt: skip
def test_not_an_id_card(text: str) -> None:
    assert found(KzIdCardRecognizer("ru"), text) == []


def test_an_output_is_read_strictly() -> None:
    strict = KzIdCardRecognizer("ru", structured_only=True)
    assert found(strict, "Удостоверение личности № 012345678") == ["012345678"]
    for text in (
        "Удостоверение личности\n012345678",  # the title of one column, the next row's order
        "Удостоверение личности;012345678",
        "УЛ № 012345678",
        "Удостоверение личности № 012 345 678",
        "удостоверение личности от 12.03.2019 № 012345678",
    ):
        assert found(strict, text) == []


def test_id_cards_far_from_the_label() -> None:
    def far(*texts: str) -> list[str]:
        return [texts[n][start:end] for n, start, end in find_far_id_numbers(texts)]

    number = "№ 012345678 от 12.03.2019"
    assert far(number) == []
    for named in ("жеке куәлік", "уд. личн.", "МВД РК", "ҚР ІІМ", "Кем и когда выдан"):
        assert far(named, number) == ["012345678"], named
    assert far("Удостоверение личности", "034 567 812", "0345 67812") == [
        "034 567 812",
        "0345 67812",
    ]
    for other in (
        "123456789", "000000123", "0123456789", "0.012345678", "012345678.5", "0 10 20 30 40",
        "заказ 012345678", "БИК 044525225", "сч. № 012345678", "код: 012345678", "394 919 680",
    ):  # fmt: skip
        assert far("Удостоверение личности", other) == [], other


def test_titles_of_id_cards() -> None:
    for title in (
        "Удостоверение личности", "№ уд. личности", "Уд.личн.", "Номер удостоверения личности",
        "Уд. личности (номер, дата выдачи, кем выдано)", "№ удостоверения, кем и когда выдано",
        "Документ, удостоверяющий личность", "Паспорт / удостоверение личности",
        "Жеке куәлік №, берілген күні", "ID card number, date of issue", "У/Л",
    ):  # fmt: skip
        assert is_id_card_title(title), title
    for title in (
        "Копия удостоверения личности приложена", "Удостоверение личности № 012345678", "Город",
        "Улица", "Номер договора", "",
    ):  # fmt: skip
        assert not is_id_card_title(title), title
    assert is_document_title("Номер документа:")
    assert is_document_title("№ документа")
    assert not is_document_title("Номер документа об оплате")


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
