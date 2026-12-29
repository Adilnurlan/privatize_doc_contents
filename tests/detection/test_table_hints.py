import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.table_hints import column_hints, normalize_header
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.document_ir.text_builder import build_text_document
from engine.parsers.base import SourceFile
from engine.parsers.delimited import CsvParser


def csv(text: str) -> DocumentIR:
    return CsvParser().parse(SourceFile("a.csv", text.encode())).document


def hints(
    text: str, types: tuple[str, ...] = ("PERSON", "KZ_IIN", "EMAIL_ADDRESS")
) -> list[DetectedEntity]:
    return column_hints(csv(text), types, lambda block: Language.RU)


@pytest.mark.parametrize(
    ("header", "normalized"),
    [
        ("Ф.И.О.", "фио"),
        ("ФИО:", "фио"),
        (" E-mail ", "e-mail"),
        ("Моб. телефон", "моб телефон"),
        ("Аты-жөні", "аты-жөні"),
        ("Отчёство", "отчество"),
    ],
)
def test_header_normalization(header: str, normalized: str) -> None:
    assert normalize_header(header) == normalized


def test_values_under_known_headers_become_candidates() -> None:
    found = hints("Ф.И.О.;ИИН;Сумма;E-mail\nСапарова Айгерим;951212387790;150000;a@b.kz\n-;н/д;;\n")
    assert sorted((h.entity_type, h.original_text, h.block_id) for h in found) == [
        ("EMAIL_ADDRESS", "a@b.kz", "r2c4"),
        ("KZ_IIN", "951212387790", "r2c2"),  # bad checksum: still a candidate
        ("PERSON", "Сапарова Айгерим", "r2c1"),
    ]
    assert {h.detection_method for h in found} == {DetectionMethod.CONTEXT}
    assert {h.score for h in found} == {0.6}


def test_headers_must_match_exactly() -> None:
    assert hints("Наименование товара;Name of product\nСтол;Chair\n") == []


def test_only_selected_types_are_hinted() -> None:
    assert hints("ФИО;ИИН\nИванов;900101300126\n", types=("KZ_IIN",))[0].entity_type == "KZ_IIN"
    assert len(hints("ФИО;ИИН\nИванов;900101300126\n", types=("KZ_IIN",))) == 1


def test_header_row_itself_is_not_a_candidate() -> None:
    assert [h.block_id for h in hints("ФИО\nИванов\n")] == ["r2c1"]


def test_analyzer_uses_hints_and_can_switch_them_off() -> None:
    text = "ФИО;Город\nКим;Алматы\n"
    on = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    off = Analyzer(
        EngineSettings(ner_languages=frozenset(), column_hints=False), kazakh_ner_factory=None
    )
    # "Ким" alone is invisible to every recognizer; the header makes it a candidate.
    assert [e.original_text for e in on.analyze(csv(text)).entities] == ["Ким"]
    assert off.analyze(csv(text)).entities == []


def test_repeated_cells_are_analyzed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    calls = 0
    original = analyzer.engine.analyze

    def counting(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(analyzer.engine, "analyze", counting)
    rows = "".join(f"Алматы;+7 701 123 45 6{i % 2}\n" for i in range(50))
    result = analyzer.analyze(csv("Город;Телефон\n" + rows))
    assert calls == 5  # two headers, one city, two distinct phone numbers
    assert len([e for e in result.entities if e.entity_type == "PHONE_NUMBER"]) == 50


def test_header_row_can_be_below_a_caption() -> None:
    found = hints("Список сотрудников;\nФИО;Отдел\nОмаров Тимур;IT\n")
    assert [(h.original_text, h.block_id) for h in found] == [("Омаров Тимур", "r3c1")]


def test_header_is_searched_only_in_the_first_rows() -> None:
    rows = "".join(f"строка {i};\n" for i in range(12))
    assert hints(rows + "ФИО;\nОмаров Тимур;\n") == []


def test_author_blocks_become_person_candidates() -> None:
    from engine.core.detection.table_hints import author_hints
    from engine.core.document_ir.models import BlockKind, TextBlock

    document = DocumentIR(
        source_sha256="0" * 64,
        blocks=(
            TextBlock(id="core#creator", kind=BlockKind.AUTHOR, text=" Ivan Ivanov "),
            TextBlock(id="x", kind=BlockKind.AUTHOR, text="-"),
            TextBlock(id="p", text="Ivan Ivanov"),
        ),
    )
    found = author_hints(document, ["PERSON"], lambda block: Language.EN)
    assert [(h.block_id, h.original_text, h.start) for h in found] == [
        ("core#creator", "Ivan Ivanov", 1)
    ]
    assert author_hints(document, ["EMAIL_ADDRESS"], lambda block: Language.EN) == []


BANK_TYPES = ("KZ_IIN", "KZ_BIN", "KZ_IBAN", "PAYMENT_CARD")


def test_bank_columns_become_candidates() -> None:
    found = hints(
        "ИИК;БИН;Номер карты;БИК\n"
        "KZ89998KZT0000012346;170540005617;4111 1111 1111 1112;PRMRKZKA\n"
        "-;н/д;;\n",
        types=BANK_TYPES,
    )
    # Broken checksums are candidates; BIC is not asked for; "-" is not plausible.
    assert sorted((h.entity_type, h.block_id) for h in found) == [
        ("KZ_BIN", "r2c2"),
        ("KZ_IBAN", "r2c1"),
        ("PAYMENT_CARD", "r2c3"),
    ]


def test_bic_column_when_asked_for() -> None:
    found = hints("БИК банка\nPRMRKZKA\nAO Bank\n", types=("BIC",))
    assert [(h.entity_type, h.original_text) for h in found] == [("BIC", "PRMRKZKA")]


@pytest.mark.parametrize("header", ["ИИН/БИН", "БИН/ИИН", "ЖСН/БСН", "IIN/BIN"])
def test_mixed_identifier_column_is_typed_per_value(header: str) -> None:
    found = hints(f"{header}\n900101300123\n170540005617\n", types=BANK_TYPES)
    assert sorted((h.block_id, h.entity_type) for h in found) == [
        ("r2c1", "KZ_IIN"),
        ("r3c1", "KZ_BIN"),
    ]
    only_iins = hints(f"{header}\n900101300123\n170540005617\n", types=("KZ_IIN",))
    assert [(h.block_id, h.entity_type) for h in only_iins] == [("r2c1", "KZ_IIN")]


def test_no_keyword_belongs_to_two_types() -> None:
    from engine.core.detection.table_hints import (
        _NORMALIZED_ACCOUNT,
        _NORMALIZED_KEYWORDS,
        _NORMALIZED_MIXED,
    )

    seen: dict[str, str] = {}
    for entity_type, keywords in _NORMALIZED_KEYWORDS.items():
        for keyword in keywords:
            assert keyword not in seen, (keyword, seen.get(keyword), entity_type)
            assert keyword not in _NORMALIZED_MIXED, keyword
            assert keyword not in _NORMALIZED_ACCOUNT, keyword
            seen[keyword] = entity_type


RUSSIAN_TYPES = ("RU_INN", "RU_SNILS", "RU_OGRN", "RU_PASSPORT", "RU_BANK_ACCOUNT", "KZ_ID_CARD")


def test_identity_document_and_russian_columns() -> None:
    found = hints(
        "ИНН;СНИЛС;ОГРН;Серия и номер паспорта;Номер удостоверения;Р/с\n"
        "123456789048;123-456-789 65;1024501234561;4506 123456;012345678;40817810412345678901\n"
        "-;н/д;;;;\n",
        types=RUSSIAN_TYPES,
    )
    # Values the recognizers reject (wrong check digits, no label) are candidates.
    assert sorted((h.entity_type, h.block_id) for h in found) == [
        ("KZ_ID_CARD", "r2c5"),
        ("RU_BANK_ACCOUNT", "r2c6"),
        ("RU_INN", "r2c1"),
        ("RU_OGRN", "r2c3"),
        ("RU_PASSPORT", "r2c4"),
        ("RU_SNILS", "r2c2"),
    ]


ID_COLUMNS = ("KZ_ID_CARD", "ADDRESS", "PERSON", "KZ_IIN")


@pytest.mark.parametrize(
    ("title", "cell", "expected"),
    [
        ("Уд. личности (№, дата, кем выдано)", "034567812 от 12.03.2019, МВД РК", "034567812"),
        ("№ удостоверения, кем и когда выдано", "МВД РК, 12.03.2019, № 034567812", "034567812"),
        ("Удостоверение личности", "034 567 812", "034 567 812"),
        ("Удостоверение личности", "134567812", "134567812"),
        ("Жеке куәлік №", "034567812", "034567812"),
        # A spreadsheet number that lost its leading zero.
        ("Удостоверение личности", "34567812", "34567812"),
        ("УЛ", "34567812", "34567812"),  # no street
        ("Номер документа", "034567812", "034567812"),
        # A bill's, of 1C; nothing; a date only.
        ("Номер документа", "000000812", None),
        ("Номер документа", "34567812", None),
        ("Удостоверение личности", "нет", None),
        ("Удостоверение личности", "12.03.2019", None),
    ],
)
def test_id_card_columns(title: str, cell: str, expected: str | None) -> None:
    found = hints(f"Город\t{title}\nАлматы\t{cell}\n", types=ID_COLUMNS)
    values = [(h.entity_type, h.original_text) for h in found if h.block_id == "r2c2"]
    assert values == ([("KZ_ID_CARD", expected)] if expected else [])


def test_a_lost_zero_under_the_number_of_a_document() -> None:
    rows = "ФИО;Номер документа\nОмаров Тимур;34567812\n"
    assert [h.original_text for h in hints(rows, types=("KZ_ID_CARD",))] == []
    found = hints(rows + "Копия уд. личности;000000812\n", types=("KZ_ID_CARD",))
    assert [h.original_text for h in found] == ["34567812"]


def test_a_street_column_is_still_one() -> None:
    found = hints("Ул.;Дом\nАбая;10\n", types=ID_COLUMNS)
    assert [(h.entity_type, h.original_text) for h in found] == [("ADDRESS", "Абая")]


def test_id_cards_of_a_form() -> None:
    found = hints(
        "ФИО;Омаров Тимур\nУд. личности;034567812, МВД РК\nИИН;900101300123\n", types=ID_COLUMNS
    )
    assert ("KZ_ID_CARD", "034567812") in [(h.entity_type, h.original_text) for h in found]


def test_id_cards_anywhere_in_a_document_that_names_one() -> None:
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)

    def cards(text: str) -> list[str]:
        entities = analyzer.analyze(csv(text)).entities
        return [e.original_text for e in entities if e.entity_type == "KZ_ID_CARD"]

    rows = "Приложение;Код;Счет;Запись\n1;012345678;023456789;034567812\nБИК;044525225;;\n"
    assert cards(rows) == []
    # Not under or after the titles of other numbers.
    assert cards(rows + "Копия удостоверения личности;;;\n") == ["034567812"]
    form = "Выдано МВД РК;\nБИК;044525225\nЗапись;034567812\n"
    assert cards(form) == ["034567812"]


VEHICLE_COLUMNS = ("VEHICLE_PLATE", "VIN", "VEHICLE_CERTIFICATE", "KZ_IIN")


def test_vehicle_columns() -> None:
    found = hints(
        "Марка;Гос. номер;VIN-код;Техпаспорт\n"
        "Toyota Camry;12 ABC 02;JZX100-0012345;AB 12345678\n"
        "Lada;01KG123ABC;XTA210990Y2765499;99 12 345678\n"
        "Kia;-;нет данных;получен\n"
        "Audi;Toyota Camry 2015;седан;2015\n",
        types=VEHICLE_COLUMNS,
    )
    # Also plates of other countries and body numbers; a word or a year is none.
    assert sorted((h.entity_type, h.block_id) for h in found) == [
        ("VEHICLE_CERTIFICATE", "r2c4"),
        ("VEHICLE_CERTIFICATE", "r3c4"),
        ("VEHICLE_PLATE", "r2c2"),
        ("VEHICLE_PLATE", "r3c2"),
        ("VIN", "r2c3"),
        ("VIN", "r3c3"),
    ]


def test_vehicles_in_a_table_without_lines() -> None:
    """Read as one paragraph: the titles are far from the values."""
    cells = [
        *("№", "Марка", "Госномер", "Кузов №", "Техпаспорт", "Вес"),
        *("1", "Lada Granta", "064NX09", "ACV30-1234567", "CC28179657", "весит 150 KG 10"),
        *("2", "Kia Rio", "402 KM 12", "JZX100-0012345", "78 УВ 345678", "весит 160 KG 10"),
        *("Накладная TK04827165", "партия 482 TH 02"),
    ]
    table = "\n".join(cells)
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)

    def values(text: str) -> list[tuple[str, str]]:
        entities = analyzer.analyze(build_text_document(text)).entities
        return [(e.entity_type, e.original_text) for e in entities]

    found = [
        ("VEHICLE_PLATE", "064NX09"),
        ("VIN", "ACV30-1234567"),
        ("VEHICLE_CERTIFICATE", "CC28179657"),
        ("VEHICLE_PLATE", "402 KM 12"),
        ("VIN", "JZX100-0012345"),
        ("VEHICLE_CERTIFICATE", "78 УВ 345678"),
    ]
    assert values(table) == found
    # The title may be in another paragraph; without one the same codes are nothing.
    title, rows = table.split("\n1\n")
    assert values(f"{title}\n\n1\n{rows}") == found
    assert values(rows) == []


@pytest.mark.parametrize("header", ["Счёт", "Р/с", "Номер счета", "Account number"])
def test_an_account_column_is_typed_per_value(header: str) -> None:
    text = f"{header}\nKZ89998KZT0000012346\n40817810412345678901\n12345\n"
    found = hints(text, types=("KZ_IBAN", "RU_BANK_ACCOUNT"))
    assert sorted((h.block_id, h.entity_type) for h in found) == [
        ("r2c1", "KZ_IBAN"),
        ("r3c1", "RU_BANK_ACCOUNT"),
    ]
    only_ibans = hints(text, types=("KZ_IBAN",))
    assert [(h.block_id, h.entity_type) for h in only_ibans] == [("r2c1", "KZ_IBAN")]


def test_date_of_birth_column_takes_dates_and_years() -> None:
    found = hints(
        "ФИО;Дата рождения;Дата приёма\n"
        "Ким Виталий;07.02.1983;01.09.2015\n"
        "Ли Анна;1985;01.09.2016\n"
        "Пак Олег;-;н/д\n"
        "Цой Инна;не указана;\n",
        types=("DATE_OF_BIRTH",),
    )
    assert [(h.block_id, h.original_text) for h in found] == [
        ("r2c2", "07.02.1983"),
        ("r3c2", "1985"),
    ]


def test_a_form_labels_each_value_from_the_cell_on_its_left() -> None:
    found = hints(
        "ФИО;Иванова Анна Сергеевна\n"
        "Дата рождения;13.03.1998\n"
        "Телефон;+7 701 555 12 34\n"
        "Адрес;г. Алматы\n",
        types=("PERSON", "DATE_OF_BIRTH", "PHONE_NUMBER"),
    )
    assert sorted((h.block_id, h.entity_type, h.original_text) for h in found) == [
        ("r1c2", "PERSON", "Иванова Анна Сергеевна"),
        ("r2c2", "DATE_OF_BIRTH", "13.03.1998"),
        ("r3c2", "PHONE_NUMBER", "+7 701 555 12 34"),
    ]


def test_a_single_label_needs_a_colon() -> None:
    types = ("DATE_OF_BIRTH",)
    assert [h.original_text for h in hints("Дата рождения:;13.03.1998\n", types=types)] == [
        "13.03.1998"
    ]
    # One keyword in a row of data is a value, not a label: "Клиент" as a category.
    assert hints("Тип;Описание\nКлиент;Новый договор\n", types=("PERSON",)) == []


def test_a_header_may_have_a_format_hint() -> None:
    found = hints(
        "ФИО;Дата рождения (дд.мм.гггг)\nКим Виталий;07.02.1983\n", types=("DATE_OF_BIRTH",)
    )
    assert [h.original_text for h in found] == ["07.02.1983"]


@pytest.mark.parametrize(
    "header",
    [
        "Дата и место рождения",
        "День рождения",
        "Туылған күні",
        "Date and place of birth",
        "Д/р",
        "Г.р.",
        "Год рожд.",
        "Дата рождения сотрудника",
        "Число, месяц, год рождения",
        "Туған күні, айы, жылы",
        "Туған күні мен жері",
    ],
)
def test_birth_headers_are_the_recognizer_labels(header: str) -> None:
    found = hints(f"ФИО;{header}\nКим Виталий;07.02.1983\n", types=("DATE_OF_BIRTH",))
    assert [h.original_text for h in found] == ["07.02.1983"]


def test_a_birth_hint_covers_the_date_in_its_cell() -> None:
    found = hints(
        "ФИО;Дата и место рождения\n"
        'Ким Виталий;"07.02.1983, г. Алматы"\n'
        "Ли Анна;1985-04-02 08:30:00\n"
        "Пак Олег;март 1990\n",
        types=("DATE_OF_BIRTH",),
    )
    assert [h.original_text for h in found] == ["07.02.1983", "1985-04-02 08:30:00", "март 1990"]


def test_a_column_of_labels_is_not_a_data_column() -> None:
    # The first row of a form looks like a header ("ФИО" over a column), but the column
    # under it holds labels, and they are not names.
    found = hints(
        "ФИО;Иванова Анна\nДата рождения;13.03.1998\nИИН;980313450123\nДолжность;бухгалтер\n",
        types=("PERSON", "DATE_OF_BIRTH", "KZ_IIN"),
    )
    assert {h.block_id for h in found} == {"r1c2", "r2c2", "r3c2"}


def test_a_repeated_header_row_keeps_the_column() -> None:
    found = hints("ФИО;Сумма\nКим Виталий;100\nФИО;Сумма\nЛи Анна;200\nПак Олег;300\n")
    assert [h.original_text for h in found] == ["Ким Виталий", "Ли Анна", "Пак Олег"]


def test_a_form_whose_other_labels_are_unknown() -> None:
    # Only "ФИО" and "Дата рождения" are keywords; the other labels are not names.
    found = hints(
        "ФИО;Иванов Иван Иванович\nДолжность;Менеджер\nОтдел;Продажи\nСтаж;5 лет\n"
        "Дата рождения;13.03.1998\n",
        types=("PERSON", "DATE_OF_BIRTH"),
    )
    assert sorted((h.block_id, h.entity_type) for h in found) == [
        ("r1c2", "PERSON"),
        ("r5c2", "DATE_OF_BIRTH"),
    ]


def test_a_form_line_above_the_table_is_not_its_header() -> None:
    found = hints(
        "Ведомость;;;\nОтветственный:;Сидоров А.А.;;\n;;;\n"
        "№;ФИО;Город;Дата рождения\n1;Иванов Иван;Алматы;13.03.1998\n",
        types=("PERSON", "DATE_OF_BIRTH"),
    )
    values = {(h.entity_type, h.original_text) for h in found}
    assert {("PERSON", "Иванов Иван"), ("DATE_OF_BIRTH", "13.03.1998")} <= values
    assert ("PERSON", "Город") not in values


def test_a_birth_year_may_have_a_year_word() -> None:
    found = hints(
        "ФИО;Год рождения;Город\nИванов Иван;1998 г.;Алматы\nПетров Петр;1997г.;Астана\n"
        "Сидоров Олег;1985 года;Шымкент\nКим Анна;1990 ж.;Алматы\n",
        types=("DATE_OF_BIRTH",),
    )
    assert [h.original_text for h in found] == ["1998", "1997", "1985", "1990"]


@pytest.mark.parametrize(
    ("text", "types"),
    [
        # Keywords as values of a category column, a glossary, an inventory, events.
        (
            "Тип;Статус;Город\nКлиент;Активен;Алматы\nСотрудник;Уволен;Астана\n"
            "Клиент;Новый;Шымкент\n",
            ("PERSON",),
        ),
        (
            "Термин;Определение\nКлиент;Физическое или юридическое лицо\n"
            "Сотрудник;Работник Исполнителя\n",
            ("PERSON",),
        ),
        (
            "Наименование;Инв. номер;Кол-во\nТелефон;INV-100234;1\nТелефон;INV-100235;1\n",
            ("PHONE_NUMBER",),
        ),
        (
            "Event;Date;Place\nBirthday;13.03.2024;Office\nBirthday;20.05.2024;Cafe\n",
            ("DATE_OF_BIRTH",),
        ),
    ],
)
def test_keywords_among_data_are_no_labels(text: str, types: tuple[str, ...]) -> None:
    assert hints(text, types=types) == []


def test_a_surname_equal_to_a_keyword_is_still_a_name() -> None:
    found = hints(
        "First name,Last name,Email\nTaylor,Swift,t.s@example.com\nWei,Pan,w.pan@example.com\n"
        "John,Card,j.c@example.com\n".replace(",", ";"),
        types=("PERSON",),
    )
    assert [h.original_text for h in found] == ["Taylor", "Swift", "Wei", "Pan", "John", "Card"]


def test_address_columns_become_candidates() -> None:
    found = hints(
        "Мекенжайы;Адрес регистрации;Город\n"
        "Сәтбаев 22;ул. Абая, д. 10, кв. 5;Алматы\n"
        "г. Алматы;-;\n",
        types=("ADDRESS",),
    )
    # A name and a number under an address header is an address; a city alone is not.
    assert sorted((h.original_text, h.block_id) for h in found) == [
        ("Сәтбаев 22", "r2c1"),
        ("ул. Абая, д. 10, кв. 5", "r2c2"),
    ]


def test_a_street_column_gives_its_names() -> None:
    found = hints(
        "Город;Улица;Дом;Прописка\nАлматы;Абая;10;г. Алматы, Абая 10-5\nАстана;-;5;\n",
        types=("ADDRESS",),
    )
    # A street's name without its house under "Улица"; the whole value under "Прописка".
    assert sorted((h.entity_type, h.original_text, h.block_id) for h in found) == [
        ("ADDRESS", "Абая", "r2c2"),
        ("ADDRESS", "г. Алматы, Абая 10-5", "r2c4"),
    ]
    assert hints("Город;Улица\nАлматы;Абая\n", types=("PERSON",)) == []


def test_organization_columns() -> None:
    found = hints(
        "Контрагент;Работодатель;Employer\nТОО «Альфа» (договор 5);Бета Сервис;Acme Ltd\n-;н/д;\n",
        types=("ORGANIZATION",),
    )
    # The organization inside the cell when a rule finds one; else the whole cell.
    assert sorted((h.original_text, h.block_id) for h in found) == [
        ("Acme Ltd", "r2c3"),
        ("Бета Сервис", "r2c2"),
        ("ТОО «Альфа»", "r2c1"),
    ]


@pytest.mark.parametrize("empty", ["н/д", "Н/Д", "нет", "нет данных", "-", "n/a", "N/A", "жоқ"])
def test_cells_without_a_value_are_no_candidates(empty: str) -> None:
    assert hints(f"ФИО;Компания\n{empty};{empty}\n", types=("PERSON", "ORGANIZATION")) == []
