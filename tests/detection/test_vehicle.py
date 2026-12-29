"""Numbers of vehicles: plates, VINs and body numbers, registration certificates
(ADR 0038). All numbers are invented."""

from __future__ import annotations

import itertools
import random
import time

import pytest

from engine.recognizers.common.phone import PhoneRecognizer
from engine.recognizers.common.vehicle import (
    VehicleCertificateRecognizer,
    VehiclePlateRecognizer,
    VinRecognizer,
    code_keys,
    vehicle_key,
    vin_check_digit_valid,
)
from engine.recognizers.kazakh.id_documents import KzPassportRecognizer
from engine.recognizers.russian.passport import RuPassportRecognizer
from tests.detection.helpers import found, results

CHECKED_VIN = "1M8GDM9AXKP042788"  # the published example of the check digit algorithm
VIN = "XTA210990Y2765499"  # no check digit, as in Russia and Kazakhstan


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Kazakhstan, a person's vehicle: the shape is enough.
        ("Автомобиль 123 ABC 02 передан", ["123 ABC 02"]),
        ("Стоянка: 123ABC02, 456DEF16", ["123ABC02", "456DEF16"]),
        ("123 АВС 02", ["123 АВС 02"]),  # Cyrillic letters of the same look
        ("123ABC 02", ["123ABC 02"]),
        ("123 ABC|02", ["123 ABC|02"]),
        ("тягач 123ABC02/456DEF02", ["123ABC02", "456DEF02"]),
        ("№123ABC02.", ["123ABC02"]),
        # Written together it is a plate even if its letters are a unit.
        ("123DAY02", ["123DAY02"]),
        ("123 DAY02", ["123 DAY02"]),
        ("автомобиль 123\nABC 02 стоит", ["123\nABC 02"]),  # over the end of a line
        ("123\n\nABC 02", []),
        # An organization's: two letters, with a label or a vehicle on the line.
        ("Госномер: 123 AB 02", ["123 AB 02"]),
        ("гос. номер 123ab02", ["123ab02"]),
        ("Гос.номер № 123-AB-02", ["123-AB-02"]),
        ("г/н 123 AB 02", ["123 AB 02"]),
        ("ГРНЗ 123 AB 02", ["123 AB 02"]),
        ("г.р.н. 123 AB 02", ["123 AB 02"]),
        ("государственный регистрационный номерной знак 123 AB 02", ["123 AB 02"]),
        ("гос. рег. знак 123 AB 02", ["123 AB 02"]),
        ("Номер автомобиля Toyota Camry: 123 AB 02", ["123 AB 02"]),
        ("Toyota Hilux, 2019 года выпуска, белый, 123 AB 02", ["123 AB 02"]),
        ("автомашина КамАЗ 5320 гос. номер\n123 AB 02", ["123 AB 02"]),
        ("Көліктің мемлекеттік нөмірі: 123 AB 02", ["123 AB 02"]),
        ("Memlekettık nömırı: 123 AB 02", ["123 AB 02"]),
        ("License plate: 123 AB 02", ["123 AB 02"]),
        ("License plate: [VEHICLE_PLATE_001], 124 AB 02", []),
        # Before 2012.
        ("госномер A 123 BCD", ["A 123 BCD"]),
        ("а/м Audi 100, A123BCD", ["A123BCD"]),
        ("автомобиль A 123 BC", ["A 123 BC"]),
        # Russia.
        ("А123ВС77", ["А123ВС77"]),
        ("а/м А 123 ВС 777", ["А 123 ВС 777"]),
        ("A123BC 102", ["A123BC 102"]),
        ("Госномер а123вс 77", ["а123вс 77"]),
        # Any other code after a plate label: a trailer, a motorcycle, another country.
        ("Госномер: 12 ABC 02", ["12 ABC 02"]),
        ("Госномер: 12 ABC 02 2015 г.в.", ["12 ABC 02"]),
        ("госномер 01KG123ABC", []),  # ten characters: not known here
        ("госномер AB 1234 77", ["AB 1234 77"]),
    ],
)
def test_plates(text: str, expected: list[str]) -> None:
    assert found(VehiclePlateRecognizer("ru"), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Сумма 100 USD 15 и 250 EUR 10",
        "Вес 150 KG 10 мест",  # and no vehicle
        "Грузовик проехал с 100 KM",
        "грузовик везёт 150 KG 10 раз",
        "Лампа 100 LED 12",
        "Рейс KC 123 ALA 15:30",
        "123 ABC 21",  # no such region
        "123 ABC 00",
        "1234 ABC 02",
        "123 abc 02",  # small letters and no label
        "123 AB 02",  # two letters and no label
        "A 123 BCD",
        "XR-123ABC02-77",
        "550e8400-123ABC02",
        "Договор № 123-ТОО-02",
        "Цена 100 ABC 12.50",
        "Госномер: Toyota Camry, 2015",
        "Госномер: отсутствует",
        "машинально 123 AB 02",
        "автор 123 AB 02",
        "ГОСТ 12345-02",
        "[VEHICLE_PLATE_001] 123 AB 02",  # the type's name is no vehicle
        "Госномер: ██████████ 123 AB 02",  # the label's plate is gone
    ],
)
def test_not_plates(text: str) -> None:
    assert found(VehiclePlateRecognizer("ru"), text) == []


def test_a_plate_with_a_label_scores_higher() -> None:
    recognizer = VehiclePlateRecognizer("ru")
    labelled = results(recognizer, "Госномер 123 ABC 02")[0].score
    near = results(recognizer, "Toyota, 123 AB 02")[0].score
    bare = results(recognizer, "123 ABC 02")[0].score
    assert labelled > near > bare


def test_check_digit() -> None:
    assert vin_check_digit_valid(CHECKED_VIN)
    assert vin_check_digit_valid("1" * 17)  # the regulation's test number
    for position in (0, 5, 8, 16):
        digit = "2" if CHECKED_VIN[position] != "2" else "3"
        wrong = CHECKED_VIN[:position] + digit + CHECKED_VIN[position + 1 :]
        assert not vin_check_digit_valid(wrong)
    assert not vin_check_digit_valid(CHECKED_VIN[:-1])
    assert not vin_check_digit_valid(VIN)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"VIN: {VIN}", [VIN]),
        (f"VIN-код {VIN}", [VIN]),
        (f"винкод {VIN}", [VIN]),
        (f"Идентификационный номер (VIN) {VIN}", [VIN]),
        (f"Идентификационный номер ТС: {VIN}", [VIN]),
        (f"VIN {VIN.lower()}", [VIN.lower()]),
        ("VIN: XTA 210990 Y2765499", ["XTA 210990 Y2765499"]),
        ("VIN: X T A 2 1 0 9 9 0 Y 2 7 6 5 4 9 9", ["X T A 2 1 0 9 9 0 Y 2 7 6 5 4 9 9"]),
        ("VIN: ХТА210990У2765499", ["ХТА210990У2765499"]),  # Cyrillic
        ("VIN: XTA21O99OY27654O9", ["XTA21O99OY27654O9"]),  # O for 0
        ("Vehicle identification number\n" + VIN, [VIN]),
        ("Көліктің сәйкестендіру нөмірі: " + VIN, [VIN]),
        # Without a label.
        (f"Сведения: {CHECKED_VIN}", [CHECKED_VIN]),
        (f"Сведения: {VIN}", [VIN]),
        # Body and chassis numbers.
        ("Номер кузова: JZX100-0012345", ["JZX100-0012345"]),
        ("кузов № ACV30-1234567, цвет белый", ["ACV30-1234567"]),
        ("Кузов (рама) № 1234567", ["1234567"]),
        ("Шасси № 4320E0123456", ["4320E0123456"]),
        ("Шанақ нөмірі: JZX100-0012345", ["JZX100-0012345"]),
    ],
)
def test_vins(text: str, expected: list[str]) -> None:
    assert found(VinRecognizer("ru"), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Заказ TRX20250115001234",  # 17 characters: letters only at the start
        "12345678901234567",
        "Сведения: xta210990y2765499",  # small letters and no label
        f"{VIN}5",
        f"A-{VIN}",
        "IBAN KZ89998KZT0000012345",
        "VIN: отсутствует",
        "Кузов: седан, 2015 г.в.",
        "Объём кузова 1234567",
        "Кузов 1234567",  # digits alone need "№" or "номер"
        "JZX100-0012345",
        "AAAAAAAAAAAAAAAAA",
        "[VIN_001] 1234567",
    ],
)
def test_not_vins(text: str) -> None:
    assert found(VinRecognizer("ru"), text) == []


def test_a_right_check_digit_validates() -> None:
    method = [
        r.recognition_metadata["detection_method"]
        for text in (f"VIN {CHECKED_VIN}", f"VIN {VIN}")
        for r in results(VinRecognizer("ru"), text)
    ]
    assert method == ["pattern_validated", "pattern"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Техпаспорт AB12345678", ["AB12345678"]),
        ("техпаспорт серия AB № 12345678 от 12.05.2020", ["AB № 12345678"]),
        ("Технический паспорт № AB 12345678", ["AB 12345678"]),
        ("Техпаспорт от 12.05.2020 г. № AB12345678", ["AB12345678"]),
        ("СРТС: AB12345678", ["AB12345678"]),
        ("техпаспорт серия\nAB №\n12345678", ["AB №\n12345678"]),
        ("Свидетельство о регистрации ТС АВ № 12345678", ["АВ № 12345678"]),
        ("Свидетельство о регистрации транспортного средства: 99 12 345678", ["99 12 345678"]),
        ("свидетельство о государственной регистрации ТС 9912 345678", ["9912 345678"]),
        ("ПТС 78 УВ 123456", ["78 УВ 123456"]),
        ("Паспорт транспортного средства 78УВ 123456", ["78УВ 123456"]),
        ("ЭПТС 164301012345678", ["164301012345678"]),
        ("техпаспорт № 12345678", ["12345678"]),
        ("Көлік құралын тіркеу туралы куәлік: AB12345678", ["AB12345678"]),
        ("Kölık qūralyn tırkeu turaly kuälık: AB12345678", ["AB12345678"]),
        ("Vehicle registration certificate No. AB12345678", ["AB12345678"]),
        # Not without a label.
        ("Накладная AB12345678", []),
        ("99 12 345678", []),
        ("Техпаспорт получен, оплачено 12345678 тенге", []),
        ("[VEHICLE_CERTIFICATE_001] AB12345678", []),
        ("Техпаспорт: 12.05.2020", []),
    ],
)
def test_certificates(text: str, expected: list[str]) -> None:
    assert found(VehicleCertificateRecognizer("ru"), text) == expected


def test_a_vehicles_document_is_no_passport_and_no_phone() -> None:
    assert found(KzPassportRecognizer("ru"), "Техпаспорт N12345678") == []
    assert found(KzPassportRecognizer("ru"), "Паспорт N12345678") == ["N12345678"]
    assert found(RuPassportRecognizer("ru"), "Тех. паспорт 9912 345678") == []
    assert found(RuPassportRecognizer("ru"), "Паспорт ТС 9912 345678") == []
    assert found(RuPassportRecognizer("ru"), "Паспорт 9912 345678") == ["9912 345678"]
    assert found(PhoneRecognizer("ru"), "СТС: 99 12 345678") == []
    assert found(PhoneRecognizer("ru"), "СТС 9912 345678, +7 701 123 45 67") == ["+7 701 123 45 67"]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("123 ABC 02", "123авс02"),  # Latin, Cyrillic
        ("123-ABC-02", "123ABC|02"),
        ("AB № 12345678", "AB12345678"),
        ("AB N 12345678", "ab 12345678"),
        ("серия AB номер 12345678", "AB12345678"),
        ("XTA 210990 Y2765499", "ХТА21О99ОУ2765499"),
        ("JN1 N16 12345", "JN1N1612345"),
        ("123 ABC 02", "123\u00a0ABC\u00a002"),
    ],
)
def test_spellings_of_a_number_share_a_key(a: str, b: str) -> None:
    assert vehicle_key(a) == vehicle_key(b)


def test_different_numbers_have_different_keys() -> None:
    plates = ["123 ABC 02", "124 ABC 02", "123 ABD 02", "123 ABC 01", "123 QBC 02", "123 OBC 02"]
    assert len({vehicle_key(p) for p in plates}) == len(plates)


def test_short_numbers_are_not_looked_for_in_other_spellings() -> None:
    values = ["123 ABC 02", "99 12 345678", "12345678", "A 1", "Toyota"]
    assert code_keys(values) == {"123ABC02", "9912345678"}


@pytest.mark.parametrize(
    "recognizer",
    [VehiclePlateRecognizer("ru"), VinRecognizer("ru"), VehicleCertificateRecognizer("ru")],
)
@pytest.mark.parametrize("piece", ["1 ", "A1", "A 1-", "123 ABC 02 ", "гос", "AB12345678 "])
def test_long_text_takes_linear_time(recognizer, piece: str) -> None:  # type: ignore[no-untyped-def]
    text = piece * (200_000 // len(piece))
    started = time.perf_counter()
    found(recognizer, text)
    assert time.perf_counter() - started < 5


def test_the_numbers_inside_a_word_file_are_no_plates() -> None:
    """Random hexadecimal numbers, as in the XML of every DOCX, must not stop an export."""
    scanner = VehiclePlateRecognizer("ru", structured_only=True)
    rng = random.Random(1)  # noqa: S311
    ids = [f"{rng.randrange(16**8):08X}" for _ in range(20_000)]
    xml = "".join(f'<w:p w14:paraId="{i}" w:rsidR="{j}">' for i, j in itertools.pairwise(ids))
    assert found(VehiclePlateRecognizer("ru"), xml) != []
    assert found(scanner, xml) == []
    assert found(scanner, '<w:tmpl w:val="C310EC42"/>') == []
    # Letters a hexadecimal number does not have, spaces or a label: a plate.
    assert found(scanner, "482KBN02, 123 ABC 02") == ["482KBN02", "123 ABC 02"]
    assert found(scanner, "Госномер 123ABC02") == ["123ABC02"]


def test_an_output_is_read_without_what_the_words_around_say() -> None:
    plates = VehiclePlateRecognizer("ru", structured_only=True)
    assert found(plates, "Toyota, 123 AB 02") == []
    assert found(plates, "Госномер: 12 ABC 02") == []
    assert found(plates, "Госномер: 123 AB 02") == ["123 AB 02"]
    vins = VinRecognizer("ru", structured_only=True)
    assert found(vins, "Номер кузова JZX100-0012345") == []
    assert found(vins, f"Номер кузова {VIN}") == [VIN]
    certificates = VehicleCertificateRecognizer("ru", structured_only=True)
    assert found(certificates, "Техпаспорт от 12.05.2020 № AB12345678") == []
    assert found(certificates, "Техпаспорт № AB12345678") == ["AB12345678"]
    # The lines of an output may be the cells of a table.
    assert found(plates, "123\nABC\n02") == []
    assert found(plates, "Госномер\n123\nABC\n02") == []
    assert found(vins, "VIN XTA 210990\nY2765499") == []
    assert found(certificates, "Техпаспорт AB\n12345678") == []
