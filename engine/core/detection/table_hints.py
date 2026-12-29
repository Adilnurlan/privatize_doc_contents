"""Column-header hints for tables (contextual detection, layer 3).

A table cell has no sentence around it, so NER often misses a bare "Иванов Иван" and an
IIN with a typo gets no "ИИН" label next to it. The column header supplies that context:
in a column titled "ФИО", every value is a candidate person name; in a column titled
"ИИН", every value with enough digits is a candidate IIN, valid checksum or not; the same
for BINs, IBANs ("ИИК"), card numbers, dates of birth ("Дата рождения": a date or a
year), addresses ("Адрес", "Мекенжайы": a street level, not a city alone; a "Улица"
column: the street's name), organizations ("Организация", "Компания", "Ұйым",
"Employer": the organizations a rule finds in the cell, else the cell) and, when asked
for, BICs. A "ИИН/БИН" column types each
value by its shape.

Hints are candidates for review (method ``context``, score 0.6), never silent decisions.
A table is a sheet, a DOCX table, a table drawn on a PDF page or the whole CSV file; a
cell is all its paragraphs. A PDF table without titles that begins a page, right after a
table of as many columns that ended the page before, goes on under its titles.
Keywords are a small fixed list, compared after normalization (case, "ё", punctuation,
spaces); a title matches when it *is* a keyword, so "Наименование товара" or "Name of
product" do not make a column personal. A format hint in brackets and whose it is do
not count: "Дата рождения (дд.мм.гггг)" and "Дата рождения сотрудника" are "дата
рождения".

Forms put the label to the left of its value: a row "Дата рождения | 13.03.1998" of an
анкета, or "Ответственный: | Сидоров А." above a table. A keyword is a form label when
it ends with a colon before a value, or when its column holds keywords of two types or
more, each before a plausible value (a column of labels); its value is the next
non-empty cell to its right, so a label merged over two columns still reaches it. A
column of one repeated keyword ("Клиент", "Сотрудник" as a contact type) is data.

The header row is, among the first rows, the one with the most titles: keywords that
are not form labels, with nothing above them but other titles, captions (a row of one
cell, "Список сотрудников") and form rows. A keyword under a non-keyword title ("Тип" |
"Клиент") is a value. Below the header, every cell of a titled column is a candidate,
except the title repeated (a header row repeated on every page) and form labels.

A date-of-birth hint covers the dates in its cell ("13.03.1998" of "13.03.1998, г.
Алматы" under "Дата и место рождения") or the year ("1998" of "1998 г."), or the whole
cell when nothing but a time or punctuation is next to its one date.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import regex

from engine.core.detection.entity_types import (
    ADDRESS,
    BIC,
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
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import BlockKind, DocumentIR, Language, TextBlock
from engine.recognizers.common.address import find_addresses
from engine.recognizers.common.date_of_birth import NOUN_LABELS, PLURAL_LABELS
from engine.recognizers.common.dates import find_dates, find_month_years
from engine.recognizers.common.organization import find_organizations
from engine.recognizers.common.vehicle import (
    VEHICLE_TYPES,
    find_far_from_labels,
    is_certificate_like,
    is_plate_like,
    is_vin_like,
)
from engine.recognizers.kazakh.bin import is_bin_shaped
from engine.recognizers.kazakh.iban import compact_iban
from engine.recognizers.kazakh.id_documents import (
    find_far_id_numbers,
    find_id_numbers,
    has_id_card_shape,
    is_document_title,
    is_id_card_title,
    names_id_card,
    names_other_number,
)

__all__ = [
    "HEADER_KEYWORDS",
    "HINT_SCORE",
    "author_hints",
    "column_hints",
    "id_card_hints",
    "normalize_header",
    "vehicle_hints",
]

HINT_SCORE = 0.6
RECOGNIZER = "column-hint"
# How many of a table's first rows are searched for the header row.
HEADER_SEARCH_ROWS = 10

HEADER_KEYWORDS: dict[str, frozenset[str]] = {
    PERSON: frozenset(
        {
            # ru
            "фио",
            "фамилия имя отчество",
            "фамилия",
            "имя",
            "отчество",
            "фамилия и имя",
            "фио сотрудника",
            "фио клиента",
            "сотрудник",
            "клиент",
            "работник",
            "ответственный",
            "руководитель",
            "контактное лицо",
            "подписант",
            # kk
            "аты-жөні",
            "аты жөні",
            "тегі",
            "аты",
            "әкесінің аты",
            "қызметкер",
            "жауапты тұлға",
            # en
            "name",
            "full name",
            "first name",
            "last name",
            "surname",
            "given name",
            "employee",
            "employee name",
            "customer name",
            "client name",
            "contact person",
        }
    ),
    KZ_IIN: frozenset({"иин", "жсн", "iin", "иин сотрудника", "иин клиента"}),
    KZ_ID_CARD: frozenset(
        {
            "удостоверение личности",
            "номер удостоверения",
            "номер удостоверения личности",
            "№ удостоверения личности",
            "уд личности",
            "жеке куәлік",
            "жеке куәлік нөмірі",
            "id card",
            "id card number",
        }
    ),
    KZ_PASSPORT: frozenset({"паспорт рк", "номер паспорта рк", "төлқұжат", "төлқұжат нөмірі"}),
    RU_PASSPORT: frozenset(
        {
            "паспорт",
            "паспорт рф",
            "серия и номер паспорта",
            "паспорт серия номер",
            "серия номер паспорта",
            "номер паспорта",
            "паспортные данные",
            "passport",
            "passport number",
        }
    ),
    RU_INN: frozenset({"инн", "inn", "инн сотрудника", "инн контрагента", "инн организации"}),
    RU_SNILS: frozenset({"снилс", "snils", "страховой номер"}),
    RU_OGRN: frozenset({"огрн", "огрнип", "огрн/огрнип", "ogrn"}),
    RU_BANK_ACCOUNT: frozenset({"лицевой счет", "текущий счет"}),
    VEHICLE_PLATE: frozenset(
        {
            "госномер",
            "гос номер",
            "гос номер авто",
            "гос номер автомобиля",
            "гос номер тс",
            "госномер автомобиля",
            "госномер авто",
            "госномер тс",
            "госзнак",
            "гос знак",
            "гос рег номер",
            "гос рег знак",
            "государственный номер",
            "государственный регистрационный номер",
            "государственный регистрационный знак",
            "государственный регистрационный номерной знак",
            "регистрационный номер тс",
            "регистрационный номер автомобиля",
            "регистрационный знак",
            "номерной знак",
            "номер автомобиля",
            "номер машины",
            "номер авто",
            "номер тс",
            "номер а/м",
            "номер транспортного средства",
            "грнз",
            "грз",
            "г/н",
            "мемлекеттік нөмірі",
            "мемлекеттік нөмір",
            "мемлекеттік тіркеу нөмірі",
            "мемлекеттік нөмірлік белгісі",
            "көлік нөмірі",
            "көліктің нөмірі",
            "автокөлік нөмірі",
            "plate",
            "plate number",
            "license plate",
            "licence plate",
            "number plate",
            "registration plate",
            "vehicle number",
            "car number",
            "vehicle registration number",
        }
    ),
    VIN: frozenset(
        {
            "vin",
            "vin код",
            "vin-код",
            "vin номер",
            "vin code",
            "vin number",
            "вин",
            "вин код",
            "вин-код",
            "номер кузова",
            "номер кузова vin",
            "vin/номер кузова",
            "vin номер кузова",
            "кузов",
            "кузов №",
            "номер шасси",
            "шасси",
            "номер рамы",
            "идентификационный номер тс",
            "идентификационный номер vin",
            "шанақ нөмірі",
            "көліктің сәйкестендіру нөмірі",
            "chassis number",
            "vehicle identification number",
        }
    ),
    VEHICLE_CERTIFICATE: frozenset(
        {
            "техпаспорт",
            "тех паспорт",
            "номер техпаспорта",
            "номер тех паспорта",
            "серия и номер техпаспорта",
            "технический паспорт",
            "сртс",
            "номер сртс",
            "стс",
            "номер стс",
            "серия и номер стс",
            "птс",
            "номер птс",
            "серия и номер птс",
            "паспорт тс",
            "паспорт транспортного средства",
            "свидетельство о регистрации тс",
            "свидетельство о регистрации транспортного средства",
            "техпаспорт нөмірі",
            "техникалық паспорт",
            "көлік құралын тіркеу туралы куәлік",
            "vehicle registration certificate",
            "registration certificate number",
        }
    ),
    EMAIL_ADDRESS: frozenset(
        {
            "email",
            "e-mail",
            "эл почта",
            "электронная почта",
            "почта",
            "e-mail адрес",
            "электрондық пошта",
            "эл пошта",
            "email address",
            "mail",
        }
    ),
    PHONE_NUMBER: frozenset(
        {
            "телефон",
            "тел",
            "моб телефон",
            "мобильный телефон",
            "мобильный",
            "контактный телефон",
            "номер телефона",
            "ұялы телефон",
            "телефон нөмірі",
            "phone",
            "phone number",
            "mobile",
            "mobile phone",
            "tel",
            "telephone",
        }
    ),
    IP_ADDRESS: frozenset({"ip", "ip адрес", "ip-адрес", "ip address", "ip-address"}),
    KZ_BIN: frozenset(
        {"бин", "bin", "бсн", "бин компании", "бин организации", "бин контрагента", "ұйым бсн"}
    ),
    # And the account headers of either kind of account (ACCOUNT_HEADERS).
    KZ_IBAN: frozenset({"иик", "iban", "жск", "иик/iban", "шот", "шот нөмірі", "банк шоты"}),
    PAYMENT_CARD: frozenset(
        {
            "карта",
            "номер карты",
            "банковская карта",
            "карта нөмірі",
            "card",
            "card number",
            "card no",
            "pan",
        }
    ),
    BIC: frozenset({"бик", "бик банка", "bic", "swift", "swift код", "swift code", "бск"}),
    DATE_OF_BIRTH: frozenset(
        {
            # The recognizer's labels ("Дата и место рождения", "Туылған күні"), and:
            *NOUN_LABELS,
            *PLURAL_LABELS,
            "born",
            "г.р",  # a column of birth years
            "г/р",
        }
    ),
    ADDRESS: frozenset(
        {
            # ru
            "адрес",
            "адрес проживания",
            "адрес регистрации",
            "адрес места жительства",
            "домашний адрес",
            "почтовый адрес",
            "юридический адрес",
            "фактический адрес",
            "адрес места регистрации",
            "адрес места проживания",
            "адрес прописки",
            "адрес доставки",
            "прописка",
            "место жительства",
            "место проживания",
            "место регистрации",
            "место нахождения",
            "местонахождение",
            "местожительство",
            # kk
            "мекенжай",
            "мекенжайы",
            "мекен-жай",
            "мекен-жайы",
            "мекен жайы",
            "адресі",
            "пошталық мекенжайы",
            "тұрғылықты жері",
            "тіркелген жері",
            "тұратын мекенжайы",
            "тұрғылықты мекенжайы",
            "тіркелген мекенжайы",
            "заңды мекенжайы",
            "нақты мекенжайы",
            # en
            "address",
            "home address",
            "residential address",
            "registered address",
            "mailing address",
            "postal address",
            "street address",
            "registered office",
            "billing address",
            "shipping address",
            "residence",
        }
    ),
    ORGANIZATION: frozenset(
        {
            # ru
            "организация",
            "наименование организации",
            "название организации",
            "компания",
            "название компании",
            "наименование компании",
            "контрагент",
            "наименование контрагента",
            "работодатель",
            "место работы",
            "юридическое лицо",
            "наименование юридического лица",
            # kk
            "ұйым",
            "ұйым атауы",
            "ұйымның атауы",
            "компания атауы",
            "жұмыс орны",
            "жұмыс беруші",
            "заңды тұлға",
            "контрагент атауы",
            # en
            "company",
            "company name",
            "organization",
            "organisation",
            "organization name",
            "employer",
            "counterparty",
            "legal entity",
        }
    ),
}

# A column of both kinds of 12-digit identifiers ("ИИН/БИН" of counterparties): each
# value is typed by its 5th digit, a day (0..3) in an IIN, a BIN type (4..6) in a BIN.
IIN_OR_BIN = "KZ_IIN|KZ_BIN"
MIXED_ID_HEADERS = frozenset(
    {"иин/бин", "бин/иин", "иин бин", "бин иин", "iin/bin", "bin/iin", "жсн/бсн", "бсн/жсн"}
)

# A column of bank accounts ("Счёт", "Account"): a Kazakh IBAN or a Russian 20-digit
# account, typed by its shape.
ACCOUNT_COLUMN = "KZ_IBAN|RU_BANK_ACCOUNT"
ACCOUNT_HEADERS = frozenset(
    {
        "р/с",
        "р/сч",
        "расчетный счет",
        "номер счета",
        "банковский счет",
        "счет",
        "счет получателя",
        "account",
        "account number",
        "bank account",
    }
)

# A column of street names ("Улица" | "Абая", next to "Дом" | "10"): each value is an
# address hint, a name without its house, as under an address label.
STREET_COLUMN = "ADDRESS|street"
STREET_HEADERS = frozenset(
    {"улица", "ул", "көше", "көше атауы", "название улицы", "street", "street name"}
)

# "Номер документа": an ID card's in a list of people, a bill's in one of payments. Only a
# number of an ID card's shape is one.
DOCUMENT_COLUMN = "KZ_ID_CARD|document"

_SEPARATORS = regex.compile(r"[\s._:;,()\[\]/\\*№#]+")


def normalize_header(text: str) -> str:
    """ "Ф.И.О.:" -> "фио", "E-mail " -> "e-mail", "Моб. телефон" -> "моб телефон"."""
    text = text.casefold().replace("ё", "е")
    words = [w for w in _SEPARATORS.split(text) if w]
    joined = " ".join(words)
    # Abbreviations written letter by letter with dots: "ф и о" -> "фио".
    if all(len(w) == 1 for w in words):
        joined = "".join(words)
    return joined


_NORMALIZED_KEYWORDS = {
    entity_type: frozenset(normalize_header(k) for k in keywords)
    for entity_type, keywords in HEADER_KEYWORDS.items()
}
_NORMALIZED_MIXED = frozenset(normalize_header(k) for k in MIXED_ID_HEADERS)
_NORMALIZED_ACCOUNT = frozenset(normalize_header(k) for k in ACCOUNT_HEADERS)
_NORMALIZED_STREET = frozenset(normalize_header(k) for k in STREET_HEADERS)


_ALL_TYPES = frozenset(HEADER_KEYWORDS)
# "Дата рождения (дд.мм.гггг)", "ФИО (полностью)": the title without its hint.
_BRACKETED_HINT = regex.compile(r"\s*\([^()]*\)\s*:?\s*$")
# "Дата рождения сотрудника", "Телефон клиента": a title and whose it is.
_OWNER = regex.compile(
    r"\s+(?:сотрудника|работника|клиента|заявителя|ребенка|ребёнка|пациента|студента|"
    r"абонента|заемщика|заёмщика|владельца|гражданина|участника|кандидата|супруга|супруги)"
    r"\s*:?\s*$",
    regex.IGNORECASE,
)


def _keyword_type(header: str, wanted: frozenset[str]) -> str | None:
    if KZ_ID_CARD in wanted:
        if is_id_card_title(header):
            return KZ_ID_CARD
        if is_document_title(header):
            return DOCUMENT_COLUMN
    for variant in _header_variants(header):
        found = _match_keyword(normalize_header(variant), wanted)
        if found is not None:
            return found
    return None


def _header_variants(header: str) -> list[str]:
    variants = [header]
    bare = _BRACKETED_HINT.sub("", header)
    if bare != header and bare.strip():
        variants.append(bare)
    for text in list(variants):
        owner_less = _OWNER.sub("", text)
        if owner_less != text and owner_less.strip():
            variants.append(owner_less)
    return variants


def _match_keyword(normalized: str, wanted: frozenset[str]) -> str | None:
    if normalized in _NORMALIZED_MIXED and wanted & {KZ_IIN, KZ_BIN}:
        return IIN_OR_BIN
    if normalized in _NORMALIZED_ACCOUNT and wanted & {KZ_IBAN, RU_BANK_ACCOUNT}:
        return ACCOUNT_COLUMN
    if normalized in _NORMALIZED_STREET and wanted & {ADDRESS, KZ_ID_CARD}:
        return STREET_COLUMN
    for entity_type, keywords in _NORMALIZED_KEYWORDS.items():
        if entity_type in wanted and normalized in keywords:
            return entity_type
    return None


def _cell_type(column_type: str, text: str, wanted: frozenset[str]) -> str | None:
    if column_type == ACCOUNT_COLUMN:
        chosen = KZ_IBAN if _IBAN_LIKE.fullmatch(compact_iban(text)) else RU_BANK_ACCOUNT
        return chosen if chosen in wanted else None
    if column_type == STREET_COLUMN:
        # "УЛ" is also short for an ID card: no street is nine digits.
        chosen = KZ_ID_CARD if _id_card_spans(text) else column_type
        return chosen if _EMITTED.get(chosen, chosen) in wanted else None
    if column_type != IIN_OR_BIN:
        return column_type
    digits = "".join(_DIGITS.findall(text))
    chosen = KZ_BIN if is_bin_shaped(digits) else KZ_IIN
    return chosen if chosen in wanted else None


_DIGITS = regex.compile(r"\d")
_LETTERS = regex.compile(r"\p{L}")
# Shapes only: the recognizers check the values; a hint is for a value they reject.
_IBAN_LIKE = regex.compile(r"KZ[0-9A-Z]{14,22}")
_CARD_CHARS = regex.compile(r"[\d*xX•∗]")
_BIC_LIKE = regex.compile(r"(?i)[a-z]{4}[a-z]{2}[0-9a-z]{2}(?:[0-9a-z]{3})?")
_RU_BIK = regex.compile(r"04\d{7}")


def _digit_count(text: str) -> int:
    return len(_DIGITS.findall(text))


_LOST_ZERO = regex.compile(r"\s*([1-9]\d{7})\s*")


def _id_card_spans(text: str) -> list[tuple[int, int]]:
    """The numbers in a cell of ID cards: "012345678 от 12.03.2019, МВД РК". A spreadsheet
    number has lost its leading zero."""
    lost_zero = _LOST_ZERO.fullmatch(text)
    return [lost_zero.span(1)] if lost_zero else find_id_numbers(text)


# A birth year as lists write it: "1998", "1998 г.", "1997г.", "1985 года", "1990 ж.".
_YEAR = regex.compile(r"((?:19|20)\d\d)\s*(?:(?:г|гг|ж)\.?|года?|год|жыл\p{L}*)?\.?", regex.I)

# Is a cell's text plausible for the type at all? Keeps "-", "н/д" and totals out.
_PLAUSIBLE: dict[str, Callable[[str], bool]] = {
    PERSON: lambda t: len(_LETTERS.findall(t)) >= 2,
    KZ_IIN: lambda t: len(_DIGITS.findall(t)) >= 6,
    EMAIL_ADDRESS: lambda t: "@" in t,
    PHONE_NUMBER: lambda t: len(_DIGITS.findall(t)) >= 6,
    IP_ADDRESS: lambda t: bool(_DIGITS.search(t)) and ("." in t or ":" in t),
    KZ_BIN: lambda t: len(_DIGITS.findall(t)) >= 6,
    KZ_IBAN: lambda t: _IBAN_LIKE.fullmatch(compact_iban(t)) is not None,
    PAYMENT_CARD: lambda t: len(_DIGITS.findall(t)) >= 4 and len(_CARD_CHARS.findall(t)) >= 12,
    BIC: lambda t: any(p.fullmatch(t.strip()) is not None for p in (_BIC_LIKE, _RU_BIK)),
    KZ_ID_CARD: lambda t: bool(_id_card_spans(t)),
    DOCUMENT_COLUMN: has_id_card_shape,
    KZ_PASSPORT: lambda t: _digit_count(t) in (8, 9),
    RU_PASSPORT: lambda t: _digit_count(t) in (9, 10),
    RU_INN: lambda t: _digit_count(t) in (10, 12),
    RU_SNILS: lambda t: _digit_count(t) == 11,
    RU_OGRN: lambda t: _digit_count(t) in (13, 15),
    RU_BANK_ACCOUNT: lambda t: _digit_count(t) == 20,
    VEHICLE_PLATE: is_plate_like,
    VIN: is_vin_like,
    VEHICLE_CERTIFICATE: is_certificate_like,
    DATE_OF_BIRTH: lambda t: (
        bool(find_dates(t) or find_month_years(t)) or _YEAR.fullmatch(t.strip()) is not None
    ),
    # A street level: an address the recognizer reads as one under its header, not a
    # city alone ("г. Алматы") or a city and its postcode.
    ADDRESS: lambda t: bool(find_addresses(t, labelled=True)),
    STREET_COLUMN: lambda t: len(_LETTERS.findall(t)) >= 2,
    ORGANIZATION: lambda t: len(_LETTERS.findall(t)) >= 2,
}
# A cell that says there is no value: "н/д", "нет", "n/a", "жоқ".
_NO_VALUE = regex.compile(
    r"[\s\p{P}]*(?:н/?д|нет(?:\s+данных)?|отсутствует|не\s+указан[аоы]?|жоқ|n/?a|none|nil|"
    r"null|unknown|not\s+available)[\s\p{P}]*",
    regex.IGNORECASE,
)


def _plausible(entity_type: str, text: str) -> bool:
    return _NO_VALUE.fullmatch(text) is None and _PLAUSIBLE[entity_type](text)


# What a hint of a pseudo-type is detected as.
_EMITTED = {STREET_COLUMN: ADDRESS, DOCUMENT_COLUMN: KZ_ID_CARD}
_NO_LETTERS = regex.compile(r"[^\p{L}]*")


def _hint_spans(entity_type: str, text: str) -> list[tuple[int, int]]:
    """Where a hint goes in a cell: the cell, for dates of birth the dates in it, for
    addresses the addresses."""
    start = len(text) - len(text.lstrip())
    end = len(text.rstrip())
    if entity_type in (KZ_ID_CARD, DOCUMENT_COLUMN):
        return _id_card_spans(text)
    if entity_type == ADDRESS:
        # The address, not a phone or a note in the same cell.
        return [(a.start, a.end) for a in find_addresses(text, labelled=True)] or [(start, end)]
    if entity_type == ORGANIZATION:
        # "ТОО «Альфа», бухгалтер" under "Место работы": the organization.
        return [(o.start, o.end) for o in find_organizations(text)] or [(start, end)]
    if entity_type != DATE_OF_BIRTH:
        return [(start, end)]
    dates = find_dates(text)
    spans = [(d.start, d.end) for d in dates] or [
        (m.start, m.end) for m in find_month_years(text, dates)
    ]
    if not spans:
        year = _YEAR.fullmatch(text, start, end)
        return [year.span(1)] if year else [(start, end)]  # "1998 г." -> "1998"
    if len(spans) == 1:
        rest = text[: spans[0][0]] + text[spans[0][1] :]
        if _NO_LETTERS.fullmatch(rest.replace("T", " ")):
            return [(start, end)]  # "1998-03-13 08:30:00", "13.03.1998;"
    return spans


@dataclass
class _Cell:
    """A table cell: its blocks (a DOCX cell has one per paragraph) and their text."""

    row: int
    column: int
    blocks: list[TextBlock]
    text: str = ""
    keyword: str | None = None  # the type its text is a title of, any type
    label: bool = False  # a form label: its value is to its right


def _table_cells(blocks: list[TextBlock]) -> dict[int, list[_Cell]]:
    """Rows of cells, in column order, of one table's blocks."""
    by_place: dict[tuple[int, int], _Cell] = {}
    for block in blocks:
        place = (block.origin.row or 0, block.origin.column or 0)
        cell = by_place.get(place)
        if cell is None:
            cell = by_place[place] = _Cell(place[0], place[1], [])
        cell.blocks.append(block)
    rows: dict[int, list[_Cell]] = {}
    for cell in by_place.values():
        cell.text = " ".join(b.text.strip() for b in cell.blocks if b.text.strip())
        cell.keyword = _keyword_type(cell.text, _ALL_TYPES) if cell.text else None
        rows.setdefault(cell.row, []).append(cell)
    for cells in rows.values():
        cells.sort(key=lambda c: c.column)
    return dict(sorted(rows.items()))


def _right_of(row: list[_Cell], cell: _Cell) -> _Cell | None:
    """The next non-empty cell to the right: a merged label spans the columns between."""
    return next((c for c in row if c.column > cell.column and c.text), None)


def _plausible_value(entity_type: str, text: str) -> bool:
    chosen = _cell_type(entity_type, text, _ALL_TYPES)
    return chosen is not None and _plausible(chosen, text)


def _mark_labels(rows: dict[int, list[_Cell]]) -> None:
    """Find the form labels: keywords whose value is to their right.

    A keyword ending with a colon before a value is one ("Ответственный:" | name). So is
    every keyword of a column of labels: one with keywords of two types or more, each
    with a plausible value to its right ("ФИО" | name, "Дата рождения" | date). A column
    of one repeated keyword ("Клиент", "Сотрудник" as a type of contact) is data.
    """
    confirmed: dict[int, set[str]] = {}
    for row in rows.values():
        for cell in row:
            if cell.keyword is None:
                continue
            value = _right_of(row, cell)
            if value is None or value.keyword is not None:
                continue
            if cell.text.rstrip().endswith(":"):
                cell.label = True
            if _plausible_value(cell.keyword, value.text):
                confirmed.setdefault(cell.column, set()).add(cell.keyword)
    label_columns = {column for column, types in confirmed.items() if len(types) >= 2}
    for row in rows.values():
        for cell in row:
            if cell.keyword is not None and cell.column in label_columns:
                cell.label = True


def _header(rows: dict[int, list[_Cell]], wanted: frozenset[str]) -> tuple[int, dict[int, str]]:
    """The header row and the types of its columns.

    A title is a keyword that is not a form label, in a column that is not a column of
    labels, with nothing above it but other titles, captions (a row of one cell) and form
    rows: a keyword under a title such as "Тип" is a value of that column. Of the first
    rows, the one with the most titles is the header.
    """
    label_columns = {c.column for row in rows.values() for c in row if c.label}
    above: dict[int, bool] = {}  # column -> a data cell is above
    best_row, best_titles = 0, list[_Cell]()
    for number, row in list(rows.items())[:HEADER_SEARCH_ROWS]:
        titles = [
            c
            for c in row
            if c.keyword is not None
            and not c.label
            and c.column not in label_columns
            and not above.get(c.column, False)
        ]
        if len(titles) > len(best_titles):
            best_row, best_titles = number, titles
        filled = [c for c in row if c.text]
        if len(filled) >= 2 and not any(c.label for c in row):
            for cell in filled:
                if cell.keyword is None:
                    above[cell.column] = True
    types: dict[int, str] = {}
    for cell in best_titles:
        entity_type = _keyword_type(cell.text, wanted)
        if entity_type is not None:
            types[cell.column] = entity_type
    return best_row, types


@dataclass(frozen=True)
class _PageEnd:
    """The last table of a PDF page: what the next page's first one may go on."""

    page: int
    columns: int
    types: dict[int, str]


def _width(rows: dict[int, list[_Cell]]) -> int:
    return max((c.column for row in rows.values() for c in row), default=0)


def column_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate entity for every plausible cell under a recognized header, and for
    every value of a form label."""
    wanted = frozenset(entity_types)
    tables: dict[tuple[str | None, str | None], list[TextBlock]] = {}
    for block in document.blocks:
        if block.kind is BlockKind.TABLE_CELL and block.origin.row and block.origin.column:
            tables.setdefault((block.origin.sheet, block.origin.table), []).append(block)

    hints: list[DetectedEntity] = []
    hinted: set[tuple[str, int, int]] = set()
    names_card = any(names_id_card(block.text) for block in document.blocks)

    def add(cell: _Cell, label_type: str) -> None:
        for block in cell.blocks:
            entity_type = _cell_type(label_type, block.text, wanted)
            if entity_type == DOCUMENT_COLUMN and names_card and _LOST_ZERO.fullmatch(block.text):
                entity_type = KZ_ID_CARD
            if entity_type is None or not _plausible(entity_type, block.text):
                continue
            for start, end in _hint_spans(entity_type, block.text):
                if (block.id, start, end) in hinted:
                    continue
                hinted.add((block.id, start, end))
                hints.append(
                    DetectedEntity(
                        entity_type=_EMITTED.get(entity_type, entity_type),
                        original_text=block.text[start:end],
                        block_id=block.id,
                        start=start,
                        end=end,
                        score=HINT_SCORE,
                        language=language_of(block),
                        location=document.location(block.id, start),
                        detection_method=DetectionMethod.CONTEXT,
                        recognizer=RECOGNIZER,
                    )
                )

    before: _PageEnd | None = None
    for blocks in tables.values():
        rows = _table_cells(blocks)
        _mark_labels(rows)
        header_row, column_types = _header(rows, wanted)
        page = blocks[0].origin.page
        if page is None:
            before = None
        else:
            labelled = any(c.label for row in rows.values() for c in row)
            if (
                before is not None
                and before.page == page - 1
                and before.columns == _width(rows)
                and not header_row
                and not labelled
            ):
                column_types = before.types
            before = _PageEnd(page, _width(rows), column_types)
        for number, row in rows.items():
            for cell in row:
                # Under a title, except the title repeated and form labels.
                column_type = column_types.get(cell.column)
                if (
                    column_type is not None
                    and number > header_row
                    and not cell.label
                    and cell.keyword != column_type
                ):
                    add(cell, column_type)
                # The value of a form label: "Дата рождения" | "13.03.1998".
                if cell.label:
                    label_type = _keyword_type(cell.text, wanted)
                    value = _right_of(row, cell)
                    if label_type is not None and value is not None and value.keyword is None:
                        add(value, label_type)
    return hints


def author_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate person for every author block (document, comment, revision author).

    Authors are removed on export anyway; the candidate makes their copies elsewhere
    visible to review and to propagation - Excel starts a comment with "Author name:".
    """
    if PERSON not in frozenset(entity_types):
        return []
    hints = []
    for block in document.blocks:
        if block.kind is not BlockKind.AUTHOR or not _plausible(PERSON, block.text):
            continue
        start = len(block.text) - len(block.text.lstrip())
        end = len(block.text.rstrip())
        hints.append(
            DetectedEntity(
                entity_type=PERSON,
                original_text=block.text[start:end],
                block_id=block.id,
                start=start,
                end=end,
                score=HINT_SCORE,
                language=language_of(block),
                location=document.location(block.id, start),
                detection_method=DetectionMethod.CONTEXT,
                recognizer="author",
            )
        )
    return hints


def vehicle_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate for every number of the shape of a vehicle's in a document that names
    such numbers somewhere ("Госномер"). A table of a PDF without lines is read as one
    paragraph, with the titles far from the values."""
    texts = [block.text for block in document.blocks]
    return [
        _far_hint(document, entity_type, place, language_of, "vehicle-hint")
        for entity_type in sorted(VEHICLE_TYPES & frozenset(entity_types))
        for place in find_far_from_labels(texts, entity_type)
    ]


def id_card_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate for every number of the shape of an ID card's in a document that names
    one, or the ministry that issues them, somewhere; but not under or after the title of
    another number ("БИК", "№ заказа")."""
    if KZ_ID_CARD not in frozenset(entity_types):
        return []
    places = find_far_id_numbers([block.text for block in document.blocks])
    if not places:
        return []
    others = _titles_of_others(document)
    return [
        _far_hint(document, KZ_ID_CARD, place, language_of, "id-card-hint")
        for place in places
        if names_id_card(document.blocks[place[0]].text)
        or not others & _title_places(document.blocks[place[0]])
    ]


_Place = tuple[str | None, str | None, int, int]


def _titles_of_others(document: DocumentIR) -> set[_Place]:
    """The cells of tables that are the titles of numbers other than ID cards'."""
    return {
        (block.origin.sheet, block.origin.table, block.origin.row, block.origin.column)
        for block in document.blocks
        if block.kind is BlockKind.TABLE_CELL
        and block.origin.row
        and block.origin.column
        and names_other_number(block.text)
    }


def _title_places(block: TextBlock) -> set[_Place]:
    """Where the title of a cell may be: over it, in the first rows, or left of it."""
    row, column = block.origin.row, block.origin.column
    if block.kind is not BlockKind.TABLE_CELL or not row or not column:
        return set()
    sheet, table = block.origin.sheet, block.origin.table
    above = {(sheet, table, r, column) for r in range(1, min(row, HEADER_SEARCH_ROWS + 1))}
    return above | {(sheet, table, row, column - 1)}


def _far_hint(
    document: DocumentIR,
    entity_type: str,
    place: tuple[int, int, int],
    language_of: Callable[[TextBlock], Language],
    recognizer: str,
) -> DetectedEntity:
    number, start, end = place
    block = document.blocks[number]
    return DetectedEntity(
        entity_type=entity_type,
        original_text=block.text[start:end],
        block_id=block.id,
        start=start,
        end=end,
        score=HINT_SCORE,
        language=language_of(block),
        location=document.location(block.id, start),
        detection_method=DetectionMethod.CONTEXT,
        recognizer=recognizer,
    )
