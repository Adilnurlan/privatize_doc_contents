"""Street-level addresses (ADDRESS). Every address here is invented."""

import time

import pytest

from engine.core.detection.models import DetectionMethod
from engine.core.verification.residual import default_scanners, verify_output
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.address import AddressRecognizer, address_key, find_addresses
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> AddressRecognizer:
    return AddressRecognizer("ru")


def spans(text: str, labelled: bool | None = None) -> list[str]:
    return [text[a.start : a.end] for a in find_addresses(text, labelled)]


@pytest.mark.parametrize(
    ("text", "address"),
    [
        # ru: the whole chain, from the postcode to the flat
        (
            "Адрес: 050000, г. Алматы, ул. Абая, д. 10, кв. 5.",
            "050000, г. Алматы, ул. Абая, д. 10, кв. 5",
        ),
        (
            "проживающий по адресу: г. Алматы, мкр. Самал-2, д. 58, кв. 12",
            "г. Алматы, мкр. Самал-2, д. 58, кв. 12",
        ),
        (
            "Юридический адрес: РК, г. Астана, пр. Мангилик Ел, 55/20, офис 301",
            "РК, г. Астана, пр. Мангилик Ел, 55/20, офис 301",
        ),
        ("ул. Жибек жолы, 50", "ул. Жибек жолы, 50"),
        ("пр. Н. Назарбаева 240", "пр. Н. Назарбаева 240"),
        ("ул. 8 Марта, 12", "ул. 8 Марта, 12"),
        ("ул. Казыбек би, 12, кв. 3", "ул. Казыбек би, 12, кв. 3"),
        ("Офис: г. Алматы, пр. аль-Фараби, 7, оф. 305", "г. Алматы, пр. аль-Фараби, 7, оф. 305"),
        ("ЖК «Хайвил», блок 5, кв. 12", "ЖК «Хайвил», блок 5, кв. 12"),
        ("а/я 123, 050000, г. Алматы", "а/я 123, 050000, г. Алматы"),
        ("СНТ «Ромашка», уч. 45", "СНТ «Ромашка», уч. 45"),
        ("Гараж: ГК «Автомобилист», ряд 3, бокс 15", "ГК «Автомобилист», ряд 3, бокс 15"),
        # the type after the name
        (
            "г. Санкт-Петербург, Невский пр., д. 28, кв. 5",
            "г. Санкт-Петербург, Невский пр., д. 28, кв. 5",
        ),
        ("Офис: Кутузовский проспект, 12, офис 305", "Кутузовский проспект, 12, офис 305"),
        ("1-я Тверская-Ямская ул., д. 23", "1-я Тверская-Ямская ул., д. 23"),
        ("Склад: Кульджинский тракт, 106", "Кульджинский тракт, 106"),
        ("6-я линия В.О., д. 15, кв. 7", "6-я линия В.О., д. 15, кв. 7"),
        # oblique cases and the house before its street
        ("Квартира находится в доме № 12 по ул. Сатпаева.", "доме № 12 по ул. Сатпаева"),
        (
            "Истец проживает на улице Сатпаева в доме 22, квартира 5.",
            "улице Сатпаева в доме 22, квартира 5",
        ),
        # a form's fields
        ("Улица: Сатпаева, дом: 22, кв.: 5", "Сатпаева, дом: 22, кв.: 5"),
        ("Көше: Сәтбаев, үй: 22, пәтер: 5", "Сәтбаев, үй: 22, пәтер: 5"),
        # registry extracts in upper case
        (
            "125009, ГОРОД МОСКВА, УЛ. ТВЕРСКАЯ, Д. 7, СТР. 1, ПОМЕЩ. 1/1",
            "125009, ГОРОД МОСКВА, УЛ. ТВЕРСКАЯ, Д. 7, СТР. 1, ПОМЕЩ. 1/1",
        ),
        (
            "Московская область, Одинцовский р-н, д. Ивановка, ул. Центральная, д. 5",
            "Московская область, Одинцовский р-н, д. Ивановка, ул. Центральная, д. 5",
        ),
        ("пр-кт Мира, вл. 3, стр. 2", "пр-кт Мира, вл. 3, стр. 2"),
        ("ул. Садовая, д. 10, лит. А, пом. 1-Н", "ул. Садовая, д. 10, лит. А, пом. 1-Н"),
        # kk
        (
            "Мекенжайы: Алматы қ., Абай даңғылы, 150-үй, 5-пәтер.",
            "Алматы қ., Абай даңғылы, 150-үй, 5-пәтер",
        ),
        (
            "Алматы қаласы, Бостандық ауданы, Әл-Фараби даңғылы, 77/8",
            "Алматы қаласы, Бостандық ауданы, Әл-Фараби даңғылы, 77/8",
        ),
        ("Сәтбаев көшесі 22", "Сәтбаев көшесі 22"),
        ("4 мкр., 12 үй, 34 пәтер", "4 мкр., 12 үй, 34 пәтер"),
        ("с. Ақсай, уч. 15", "с. Ақсай, уч. 15"),
        ("Ол Төле би көшесіндегі 15-үйде тұрады.", "Төле би көшесіндегі 15-үйде"),
        ("Мекенжайы: «Хайвил» ТҮК, С блогы, 101-пәтер", "«Хайвил» ТҮК, С блогы, 101-пәтер"),
        ("Береке ауылы, Абай атындағы көше, 12-үй", "Береке ауылы, Абай атындағы көше, 12-үй"),
        (
            "Қарағанды қ., Бұқар жырау даңғылы, 45-үй, 9-пәтер",
            "Қарағанды қ., Бұқар жырау даңғылы, 45-үй, 9-пәтер",
        ),
        ("Ақсай-4 ш.а., 12/3 үй, 45 пәт.", "Ақсай-4 ш.а., 12/3 үй, 45 пәт."),
        # Kazpost's building code names one building
        ("Адрес: Z05X1Y2, кв. 12", "Z05X1Y2, кв. 12"),
        (
            "A15K3P7, г. Алматы, ул. Жандосова, 140",
            "A15K3P7, г. Алматы, ул. Жандосова, 140",
        ),
        # en
        (
            "Registered office: 221B Baker Street, London NW1 6XE, United Kingdom",
            "221B Baker Street, London NW1 6XE, United Kingdom",
        ),
        ("Address: Almaty, Abay ave. 150, office 5", "Almaty, Abay ave. 150, office 5"),
        (
            "1600 Pennsylvania Avenue NW, Washington, DC 20500",
            "1600 Pennsylvania Avenue NW, Washington, DC 20500",
        ),
        ("10 Downing Street", "10 Downing Street"),
        ("Flat 3, 12 Baker Street, London NW1 6XE", "Flat 3, 12 Baker Street, London NW1 6XE"),
        ("Tole bi Street 101, office 305, Almaty", "Tole bi Street 101, office 305, Almaty"),
        ("Abay Ave., bld. 10, apt. 5, Almaty", "Abay Ave., bld. 10, apt. 5, Almaty"),
        (
            "Address: ul. Satpayeva, d. 22, kv. 5, 050000, g. Almaty, Kazakhstan",
            "ul. Satpayeva, d. 22, kv. 5, 050000, g. Almaty, Kazakhstan",
        ),
        (
            "Mailing address: 77 King Street West, Suite 2100, Toronto, ON  M5K 1A1",
            "77 King Street West, Suite 2100, Toronto, ON  M5K 1A1",
        ),
        (
            "1234 N. Lincoln Ave, Unit #3, Chicago, IL 60614",
            "1234 N. Lincoln Ave, Unit #3, Chicago, IL 60614",
        ),
        ("7 Harbor Loop, Cupertino, CA 95014", "7 Harbor Loop, Cupertino, CA 95014"),
        ("27 Acacia Avenue\nLeeds\nLS1 4AP", "27 Acacia Avenue\nLeeds\nLS1 4AP"),
        # European partners
        ("Hauptstrasse 5, 10115 Berlin, Germany", "Hauptstrasse 5, 10115 Berlin, Germany"),
        ("Friedrichstr. 123, 10117 Berlin", "Friedrichstr. 123, 10117 Berlin"),
        ("Via Roma 10, 00184 Roma, Italy", "Via Roma 10, 00184 Roma, Italy"),
        ("12 rue de Rivoli, 75001 Paris, France", "12 rue de Rivoli, 75001 Paris, France"),
        # no space after a marker's dot, a line wrapped inside the address
        ("Адрес:г.Алматы,ул.Абая,д.10,кв.5", "г.Алматы,ул.Абая,д.10,кв.5"),
        (
            "проживающий по адресу: г. Алматы, ул.\nАбая, д. 10, кв. 5",
            "г. Алматы, ул.\nАбая, д. 10, кв. 5",
        ),
        ("г. Алматы, ул. Кабанбай\nбатыра, д. 86", "г. Алматы, ул. Кабанбай\nбатыра, д. 86"),
        ("ул. абая, д. 10, кв. 5", "ул. абая, д. 10, кв. 5"),  # typed in lower case
        # house letters, plots, entrances, rooms of no flat
        ("ул. Абая, д. 12 «А», кв. 3", "ул. Абая, д. 12 «А», кв. 3"),
        ("ул. Абая, уч. 15/3", "ул. Абая, уч. 15/3"),
        ("ул. Абая, 10, 2 подъезд, 5 этаж", "ул. Абая, 10, 2 подъезд, 5 этаж"),
        ("г. Нур-Султан, ул. Кенесары, 40, ВП-5", "г. Нур-Султан, ул. Кенесары, 40, ВП-5"),
        ("ул. Абая, д. 7, стр. 1", "ул. Абая, д. 7, стр. 1"),
        ("Алматинская обл., с/о Ельтай, уч. 123", "Алматинская обл., с/о Ельтай, уч. 123"),
        (
            "г. Санкт-Петербург, наб. реки Фонтанки, д. 90",
            "г. Санкт-Петербург, наб. реки Фонтанки, д. 90",
        ),
        ("Почтовый адрес: 109012, Москва, Красная пл., д. 3", "109012, Москва, Красная пл., д. 3"),
        # a bracket the address opened is its own
        ("пр. Абая, 150 (уг. ул. Байзакова)", "пр. Абая, 150 (уг. ул. Байзакова)"),
        (
            "Абай даңғылы мен Байзақов көшесінің қиылысы, 150-үй",
            "Абай даңғылы мен Байзақов көшесінің қиылысы, 150-үй",
        ),
        # the word before a street's name is no part of it
        ("Кеңсеміз Абай даңғылы, 10-үйде орналасқан.", "Абай даңғылы, 10-үйде"),
        ("Отделение Достык ул., 5", "Достык ул., 5"),
        # the town of a ZIP code, not "Ave NW Washington"
        (
            "2000 Pennsylvania Ave NW Washington DC 20006",
            "2000 Pennsylvania Ave NW Washington DC 20006",
        ),
        (
            "Flat 12, Block C, 5 Marine Parade, Brighton BN2 1TL",
            "Flat 12, Block C, 5 Marine Parade, Brighton BN2 1TL",
        ),
    ],
)
def test_street_level_addresses(text: str, address: str) -> None:
    assert spans(text) == [address]


@pytest.mark.parametrize(
    ("text", "address"),
    [
        ("Адрес: Алматы, Абая 10-5", "Алматы, Абая 10-5"),
        ("Компания расположена по адресу: ул. Абая", "ул. Абая"),
        ("Адрес участка: Карасайский р-н, СТ «Алатау»", "Карасайский р-н, СТ «Алатау»"),
        ("Адрес: Актау, 14-5-12", "Актау, 14-5-12"),
        ("Почтовый индекс: Z05 X1Y2", "Z05 X1Y2"),
        ("Индекс: Х12Т4М8", "Х12Т4М8"),  # Cyrillic letters that look like Latin
        ("Сәтбаев 22 мекенжайында тұратын", "Сәтбаев 22"),
        ("Address: Abay 150", "Abay 150"),
        ("Адрес объекта: г. Алматы, Абая 150", "г. Алматы, Абая 150"),
        ("Адрес (улица, дом, кв.): Абая 10-5", "Абая 10-5"),
        ("Прописка: г. Алматы, Абая 10-5", "г. Алматы, Абая 10-5"),
        ("Тұрғылықты жері: Алматы қ., Абай 10-5", "Алматы қ., Абай 10-5"),
    ],
)
def test_after_a_label_less_is_enough(text: str, address: str) -> None:
    assert spans(text) == [address]
    assert spans("Примечание. " + address) == []  # without the label it is no address


def test_a_column_header_is_a_label() -> None:
    assert spans("Сәтбаев 22") == []
    assert spans("Сәтбаев 22", labelled=True) == ["Сәтбаев 22"]
    assert spans("г. Алматы", labelled=True) == []  # a city alone stays


@pytest.mark.parametrize(
    "text",
    [
        "Адрес: г. Алматы",
        "г. Алматы, 15 марта 2025 г.",
        "Республика Казахстан, Алматинская область",
        "050000, г. Алматы",
        "согласно п. 3.1 договора",
        "в соответствии со ст. 15 ГК РК",
        "за 1 кв. 2025 г.",
        "за 3 кв. 2024",
        "Площадь 120 кв.м",
        "Площадь Объекта 54 кв. м",
        "ремонт ул. Абая, 2024 г.",
        "ул. Абая 10 лет",
        "Supreme Court ruled 5 to 4",
        "Article 5 Supreme Court",
        "Dr. House and St. Petersburg",
        "In 2023 Wall Street rallied",
        "see Section 5 Park Lane project",
        "Wall Street 2024 outlook",
        "E-mail address: Abay 150",
        "адрес электронной почты: Абая 150",
        "электрондық пошта мекенжайы: Абай 150",
        "IP-адрес: 10.0.0.5",
        "Абая 150",  # a name and a number, no label
        "д. 5, кв. 7",  # a house and a flat, no street
        "5 қабатты үй",
        "Тапсырыс 2 үй үшін",
        "Иванов Ш. А. подписал",
        "Чемпионат 2024 года",
        "Артикул A12B3C4",  # the shape of a building code, alone
        "Order 10115 Berlin",
        "Unit price 5",
        "Room for 5 people",
        # a word that is also a label is one only before a colon
        "Письмо направлено в адрес ТОО Альфа 2",
        "We will address Issue 42 tomorrow",
        # areas, routes, orders, groups of companies, prospectuses, hotlines
        "Общая площадь 54",
        "Торговая площадь 500, складская 200",
        "Площадь Помещения 54 (пятьдесят четыре) кв. м",
        "Трасса Формулы 1 в Баку",
        "Гоголь Н.В. Невский проспект, стр. 45",  # a page
        "согласно пр. Минфина № 5",
        "ГК «Альфа», офис 5",
        "Проспект Выпуска 3",
        "г. Алматы, Дом 2",
        "Горячая линия 1414",
        # counts and measures after a street
        "Сәтбаев көшесі 2 жыл бұрын",
        "Алматы қаласында 500 үй салынды",
        "Oxford Street 5 stores",
        "Площадь Республики 10 тысяч человек",
        "ул. Абая 8 701 555 12 34",  # a phone after the street
        "15 GB Google Drive",
        "Annual Report 2023 Silk Road Fund",
        "Lesson 4 Great Silk Road",
        "Отчёт за 2024, кв. 3",
        "II кв. 2025",
        "Абая 150, комн. 5",  # a name and a number before a room: no street
        "Артикул: Z05X1Y2, кв. 12",
    ],
)
def test_not_addresses(text: str) -> None:
    assert spans(text) == []


@pytest.mark.parametrize(
    ("text", "addresses"),
    [
        ("ул. Абая 10, ул. Сатпаева 5", ["ул. Абая 10", "ул. Сатпаева 5"]),
        ("Филиалы: ул. Абая 10; ул. Сатпаева 5", ["ул. Абая 10", "ул. Сатпаева 5"]),
        ("ул. Абая, 10, уг. ул. Сатпаева", ["ул. Абая, 10, уг. ул. Сатпаева"]),
        (
            "Иванову И.И.\nул. Абая, д. 10, кв. 5\nг. Алматы, 050000",
            ["ул. Абая, д. 10, кв. 5\nг. Алматы, 050000"],
        ),
        (
            "ТОО «Альфа», г. Алматы, ул. Абая, 10, тел. 8 701 123 45 67",
            ["г. Алматы, ул. Абая, 10"],
        ),
        ("Иванов А. Б., ул. Абая, 10", ["ул. Абая, 10"]),
        ("ул. Абая, 10\n\nг. Алматы", ["ул. Абая, 10"]),  # a blank line ends the chain
    ],
)
def test_chains(text: str, addresses: list[str]) -> None:
    assert spans(text) == addresses


def test_a_name_and_a_number_before_a_street_stay_out() -> None:
    text = "Bill to: Sarah Collins, 742 Evergreen Terrace, Springfield, IL 62704, USA"
    assert spans(text) == ["742 Evergreen Terrace, Springfield, IL 62704, USA"]
    assert spans("Абая 10, кв. 5") == ["Абая 10, кв. 5"]  # with a flat it is a street


def test_a_year_with_a_flat_is_a_house() -> None:
    assert spans("ул. Абая, 2010, кв. 5") == ["ул. Абая, 2010, кв. 5"]
    assert spans("ул. Абая, 2010") == []


def test_scores_and_methods(recognizer: AddressRecognizer) -> None:
    (street,) = results(recognizer, "Офис на ул. Абая, 10.")
    (labelled,) = results(recognizer, "Адрес: Сатпаева 5")
    (boosted,) = results(recognizer, "Адрес: ул. Абая, 10")
    assert boosted.score > street.score  # the label confirms a street level
    assert (street.score, street.recognition_metadata[DETECTION_METHOD_KEY]) == (
        0.85,
        DetectionMethod.PATTERN_VALIDATED.value,
    )
    assert (labelled.score, labelled.recognition_metadata[DETECTION_METHOD_KEY]) == (
        0.6,
        DetectionMethod.PATTERN.value,
    )


def test_the_scanner_of_the_output_is_strict() -> None:
    scanner = AddressRecognizer("ru", structured_only=True, within_lines=True)
    assert found(scanner, "Адрес: Сатпаева 5") == []  # needs a label: not in the output
    assert found(scanner, "ул. Абая,\n10") == []  # two text nodes of the output
    assert found(scanner, "ул. Абая, 10") == ["ул. Абая, 10"]
    # two cells of a CSV row: a bare comma or a tab
    assert found(scanner, "Sesame Street,5") == []
    assert found(scanner, "ул. Абая\t10") == []
    # a chain across two lines is two: the street of one, the flat of the next
    assert found(scanner, "ул. Абая, 10\nкв. 5, г. Алматы") == ["ул. Абая, 10"]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("г. Алматы, ул. Абая, д. 10, кв. 5", "г. Алматы, улица Абая, 10, квартира 5"),
        ("050000, г. Алматы, ул. Абая, д. 10", "050000, город Алматы, Абая ул., 10"),
        ("ул. Абая, д. 10к2", "ул. Абая, д. 10, корп. 2"),
        ("ул. Абая, д. 10 А", "ул. Абая, д. 10а"),
        ("ул. Абая, 10 / 1", "ул. Абая, 10/1"),
        ("ул. Абая, д. 10, 3 этаж", "ул. Абая, д. 10, этаж 3"),
        ("12 Baker Street, #4", "12 Baker Street, Apt 4"),
        ("Hauptstraße 5", "Hauptstr. 5"),
        ("ул. Абая, д. 10, корп. 2", "УЛИЦА АБАЯ, ДОМ 10, КОРПУС 2"),
        ("Абай даңғылы, 150-үй, 5-пәтер", "Абай даңғылы 150 үй, 5 пәтер"),
        ("12 Baker Street, Flat 3", "12 Baker St, flat 3"),
        ("в доме 22 по улице Сатпаева", "д. 22, ул. Сатпаева"),
    ],
)
def test_one_address_one_key(first: str, second: str) -> None:
    assert address_key(first) == address_key(second)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("ул. Абая, д. 10, кв. 5", "ул. Абая, д. 10, кв. 6"),
        ("ул. Абая, д. 10", "пр. Абая, д. 10"),
        ("мкр. Самал-2, д. 5", "мкр. Самал-1, д. 5"),
        # one street and house in two cities; with its city and without: two values
        ("г. Алматы, ул. Абая, д. 10", "г. Астана, ул. Абая, д. 10"),
        ("ул. Абая, д. 10, кв. 5", "г. Алматы, ул. Абая, д. 10, кв. 5"),
        ("ул. Абая, д. 10", "ул. Абая, д. 10А"),
        ("ул. Абая, д. 10, блок D", "ул. Абая, д. 10, блок А"),
    ],
)
def test_two_addresses_two_keys(first: str, second: str) -> None:
    assert address_key(first) != address_key(second)


def test_a_residual_address_fails_verification() -> None:
    scanners = default_scanners(["ADDRESS"])
    left = verify_output("Адрес: ул. Абая, д. 10, кв. 5", [], [], scanners)
    assert left.unreviewed_by_type == {"ADDRESS": 1}
    assert verify_output("Адрес: [ADDRESS_001], г. Алматы", [], [], scanners).passed


def test_many_addresses_in_one_block_are_found_in_time() -> None:
    text = "; ".join(f"ул. Абая, д. {n}, кв. {n % 90 + 1}" for n in range(1, 3001))
    began = time.perf_counter()
    assert len(find_addresses(text)) == 3000
    assert time.perf_counter() - began < 10


@pytest.mark.parametrize(
    "text",
    [
        "A-T-G-C-" * 2000,  # a sequence, in one cell
        "-".join(["Абв"] * 4000),
        "-".join(["абв"] * 4000),
        "O'" * 4000,
        "; ".join(f"ул. Абая {n}" for n in range(1, 4001)),  # a list of streets
    ],
)
def test_long_runs_take_linear_time(text: str) -> None:
    began = time.perf_counter()
    find_addresses(text)
    assert time.perf_counter() - began < 5
