"""Street-level addresses (ADDRESS), in Russian, Kazakh and English.

An address is personal data at street level: a street and a house (and a flat) point to
a home or an office, a city or a country alone does not, and is left (ADR 0012). The
recognizer reads an address as a chain of components, each found by its own marker:

* postcode (``050000``, a UK postcode, a US state and ZIP, ``10115`` before a German
  city), country, region, district, city or village (``г. Алматы``, ``Алматы қ.``, a
  known city name); Kazpost's building code (``A05C9Y3``) is street level: it names
  one building;
* street with its type: before the name (``ул. Абая``, ``пр-т Достык``, ``Via Roma``),
  after it in Kazakh, English and Russian (``Абай даңғылы``, ``Сәтбаев көшесіндегі``,
  ``Baker Street``, ``Abay ave.``, ``Невский пр.``, ``Friedrichstr.``); a
  microdistrict (``мкр. Самал-2``, ``4 мкр.``, ``Самал-2 шағын ауданы``); a
  residential complex, business centre, garden or garage cooperative (``ЖК «Хайвил»``,
  ``СНТ «Ромашка»``);
* house, building, flat, office, floor, plot, PO box, each with its marker (``д. 10``,
  ``доме № 12``, ``10-үй``, ``корп. 2``, ``кв. 5``, ``5-пәтер``, ``офис 301``,
  ``Apt 4B``, ``а/я 12``); a bare number right after a street or microdistrict is its
  house (``ул. Абая, 10``).

Components next to each other (spaces, a comma, a preposition as in "в доме 5 по ул.
Абая", at most one line break between them) form a chain. A chain is an address when
it has a street level:

* a street and its house: a number or a building after the street, a house marker
  anywhere in the chain, or an English or French house number before the street
  (``221B Baker Street``, ``12 rue de Rivoli``);
* a microdistrict, residential complex or village and a house, flat or plot;
* a building code with a street level part or a city (``Z05X1Y2, кв. 12``);
* a PO box with a postcode or a city;
* after an address label ("Адрес:", "проживающий по адресу", "Мекенжайы:", "Address:",
  or a Kazakh label after it: "… мекенжайында"), also a street without its house, a name
  and a number without a street type ("Адрес: Алматы, Абая 10-5"), or a building code
  alone after a postcode label ("Индекс: Z05X1Y2"), at a lower score.

The whole chain is the span: "050000, г. Алматы, ул. Абая, д. 10, кв. 5" is one value.
A second street starts a new address, unless a corner joins the two. A chain alone of
cities, regions, countries and postcodes is not an address.

Years, measures, counts and references are not house numbers: "ремонт ул. Абая, 2024
г.", "площадь Помещения 54 (пятьдесят четыре) кв. м", "Сәтбаев көшесі 2 жыл бұрын",
"Алматы қаласында 500 үй салынды", "In 2023 Wall Street", "Section 5 Park Lane".

Nothing here logs text.
"""

from __future__ import annotations

import enum
from bisect import bisect_left
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import ClassVar

import regex

from engine.core.detection.entity_types import ADDRESS
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    has_label_after,
    has_label_before,
    label_regex,
)

__all__ = [
    "ADDRESS_LABELS",
    "AddressRecognizer",
    "address_key",
    "find_addresses",
]


class Role(enum.Enum):
    POSTCODE = "postcode"
    BUILDING_CODE = "building-code"  # Kazpost's code of one building: "A05C9Y3"
    COUNTRY = "country"
    REGION = "region"
    DISTRICT = "district"
    LOCALITY = "locality"
    COMPLEX = "complex"
    STREET = "street"
    # A street whose type does not take a house number after it: "Supreme Court 5".
    NAMED_STREET = "named-street"
    HOUSE_STREET = "house-street"  # a house number with its street: "221B Baker Street"
    # With a type that is often no street ("5 Supreme Court"): only with a city,
    # postcode or flat next to it.
    WEAK_HOUSE_STREET = "weak-house-street"
    MICRODISTRICT = "microdistrict"
    HOUSE = "house"
    # "12 үй": a house right after its street or before its flat, else a count of
    # houses ("Алматы қаласында 500 үй салынды").
    SPACED_HOUSE = "spaced-house"
    NUMBER = "number"  # a bare number after a street or microdistrict: its house
    BUILDING = "building"
    # "стр. 1": a building (строение) after a house, a page (страница) after a street
    STRUCTURE = "structure"
    FLAT = "flat"  # a flat or an office: "кв. 5", "5-пәтер", "офис 301"
    UNIT = "unit"  # any other unit: a room, a suite, "Apt 4B", "#3"
    FLOOR = "floor"
    PLOT = "plot"
    PO_BOX = "po-box"
    BARE = "bare"  # a name and a number: an address only after a label ("Абая 10")
    CORNER = "corner"  # "уг.", "угол": joins two streets


# Roles of the street level, which an address must have.
STREET_LEVEL = frozenset(
    {
        Role.BUILDING_CODE,
        Role.STREET,
        Role.NAMED_STREET,
        Role.HOUSE_STREET,
        Role.WEAK_HOUSE_STREET,
        Role.MICRODISTRICT,
        Role.COMPLEX,
        Role.HOUSE,
        Role.SPACED_HOUSE,
        Role.NUMBER,
        Role.BUILDING,
        Role.STRUCTURE,
        Role.FLAT,
        Role.UNIT,
        Role.FLOOR,
        Role.PLOT,
        Role.PO_BOX,
        Role.BARE,
    }
)

# --- pieces --------------------------------------------------------------------------

_SP = r"[^\S\r\n]"  # a space on the same line
_BREAK = r"(?:\r\n|\r|\n)"
# Spaces with at most one line break: a PDF line may wrap inside an address.
_SPW = rf"{_SP}*(?:{_BREAK}{_SP}*)?"
_WRAP = rf"(?:{_SP}+|{_SP}*{_BREAK}{_SP}*)"  # at least one space or one line break
_B = r"(?<![\p{L}\d'’ʼ])"  # not inside a word or number
_E = r"(?![\p{L}\d])"
# Between two components of one address: spaces, a comma (or a dash), at most one line
# break; ``_GAP_WORDS`` also a preposition ("в доме 5 по ул. Абая"), a conjunction of
# two streets at a corner ("ул. Абая и ул. Байзакова", "пр. Абая/ул. Байзакова") and
# brackets ("ул. Розыбакиева (уг. ул. Тимирязева), 247").
_GAP_PATTERN = rf"{_SP}*\)?{_SP}*(?:[,–—]{_SP}*)?(?:{_BREAK}{_SP}*)?"
_GAP_WORDS_PATTERN = (
    rf"{_SP}*\)?{_SP}*(?:[,–—/(]{_SP}*)?(?:(?:по|в|во|на|и|мен|және){_SP}+)?\(?"
    rf"(?:{_BREAK}{_SP}*)?"
)
# In verification, within one line, a comma only before a space, no tab: a CSV row
# joins its cells with a bare comma or a tab ("Sesame Street,5").
_LINE_GAP = r"(?:[ \u00a0]*(?:[,–—][ \u00a0]+|[–—]|/)?[ \u00a0]*)"
_CONNECTED = regex.compile(rf"{_SP}*(?:/|\(|(?:и|мен|және){_SP})", regex.VERSION1)
# A house number: "10", "10А", "221B", "10к2", "10/2", "10-12", "77/8", "1-Н", "12 «А»".
_NUM = (
    r"(?<![\p{L}\d])(?<!\d[.,])\d{1,5}(?:\p{L}\d{0,3}(?![\p{L}\d]))?"
    rf"(?:{_SP}?[/\\-]{_SP}?\d{{1,5}}(?:\p{{L}}(?![\p{{L}}\d]))?|-\p{{Lu}}(?![\p{{L}}\d]))?"
    r"(?!\d)(?![.,]\d)"
    rf"(?:{_SP}?(?:«\p{{L}}»|\"\p{{L}}\"|“\p{{L}}”)|{_SP}\p{{Lu}}(?![\p{{L}}\d.]))?"
)
_NO = rf"(?:(?:№|N[oº]\.?(?={_SP}*\d)|#){_SP}*)?"
_YEAR = r"(?:19|20)\d\d(?![\p{L}\d/\\-])"
# "ул. Абая, 2024 г.", "кв. 2024 г.": a year, not a house or a flat.
_NOT_DATED_YEAR = rf"(?!{_YEAR}{_SP}*(?:г\.|гг\.|года?|году|жыл\p{{L}}*|ж\.)(?![\p{{L}}]))"
# A number before a measure is no house: "Площадь Объекта 54 кв. м", "54 (пятьдесят
# четыре) кв. м", "1 250 кв. м" (a thousands group), "8 701 123 45 67" (a phone).
_MEASURE = (
    r"%|(?i:кв\.?[^\S\r\n]*м(?:етр\p{L}*)?|м\.?[^\S\r\n]*кв\p{L}*|м2|м²|sq|га|гектар\p{L}*|"
    r"сот\p{L}*|шаршы|ш\.?[^\S\r\n]*м|тенге|теңге|тг|руб\p{L}*|долл\p{L}*|usd|kzt|eur|"
    r"г\.(?![^\S\r\n]*\p{Lu})|км|кг|kg|шт|мың|тыс\p{L}*|млн|млрд)(?![\p{L}])"
)
_NOT_MEASURE = (
    rf"(?!{_SP}*(?:\([^)\r\n]{{1,60}}\){_SP}*)?(?:{_MEASURE}))"
    rf"(?!{_SP}?\(?\d{{3}}(?!\d)\)?)"
)
# Words of a name: capitalised ("Абая", "Нур-Султан", "Самал-2", "O'Connor",
# "аль-Фараби"), or an ordinal ("1-я", "5th"); inside a name also the lower-case words of
# Kazakh and Russian street names ("Жибек жолы", "Қабанбай батыр", "Төле би", "50 лет
# Октября").
_MARKER_WORDS = (
    r"(?:д|дом|кв|корп|корпус|стр|оф|офис|г|город|обл|мкр|ул|улица|пр|проспект|пер|"
    r"переулок|микрорайон|квартира|уч|лит|пом|каб|жк|бц|тц|трц|снт|днт|гск|"
    r"house|apt|suite|ste|unit|flat|floor|room|office|block|bldg|of|street|avenue|road|"
    # labels and field names written before an address with a capital
    r"адрес|мекенжай|мекенжайы|address|проживающий|проживающая|зарегистрирован|"
    r"зарегистрированный|зарегистрированная|тұратын|тел|телефон|phone|tel|индекс|"
    r"прописка|residence)"
)
# Words that do not start a street's name: a sentence's first word ("Ол Төле би
# көшесіндегі…", "In Baker Street") and the parties and objects of contracts, written
# with a capital ("площадь Помещения 54", "Компания Абай даңғылы 10").
_STOP_WORDS = (
    r"(?:ол|он|она|оно|они|мы|вы|я|мен|сен|сіз|біз|олар|бұл|осы|сол|в|во|на|по|с|со|к|"
    r"ко|от|до|из|у|о|об|за|под|над|при|и|а|но|или|это|этот|эта|эти|the|a|an|in|at|on|"
    r"to|from|and|or|by|for|with|we|i|he|she|it|they|our|my|your|his|her|their|this|"
    r"that|see|top|mr|mrs|ms|miss|dr|prof|sir|"
    r"(?:арендатор|арендодател|заказчик|исполнител|покупател|продав[её]?ц|поставщик|"
    r"ист[её]?ц|ответчик|заем?щик|заёмщик|кредитор|работник|работодател|компани|банк|"
    r"клиент|сторон|объект|помещени|участк|организаци|серіктестік|выпуск|эмисси|"
    r"отделени|филиал|представительств|кеңсе|бөлімше|сатушы|алушы|беруші|орындаушы|"
    r"қызметкер)\p{L}{0,3}|"
    # Kazakh "our", "your": "Кеңсеміз Абай даңғылы, 10-үйде" (our office is at …)
    r"\p{L}{2,}(?:ымыз|іміз|мыз|міз|ыңыз|іңіз|ңыз|ңіз)|"
    r"customer|client|company|tenant|landlord|buyer|seller|supplier|contractor|"
    r"employee|employer|borrower|lender|party|bank)"
)
# Units of storage and speed are no street's name: "15 GB Google Drive".
_UNIT_TOKEN = r"(?:[KMGTP]B|USB|SSD|HDD|NVMe|GHz|MHz|mAh|Wh|kW)(?![\p{L}\d])"  # noqa: S105
_CAP = (
    rf"(?>(?!(?i:{_MARKER_WORDS}|{_STOP_WORDS})(?![\p{{L}}\d-]))(?!{_UNIT_TOKEN})"
    r"(?:(?:аль|ал|әл|эль|al|el|ibn|ибн)-)?"
    r"\p{Lu}[\p{L}\p{M}'’ʼ]*+(?:-(?:\p{L}[\p{L}\p{M}'’ʼ]*+|\d{1,3}\p{L}?)){0,4})"
    r"(?![\p{L}\d-])"
)
_ORDINAL = (
    r"(?>\d{1,3}(?:-?(?:я|й|ая|ий|ой|ый|го|ого|ему|ом|ем|им|ым|ое|ую|ых|м|е|ші|шы|інші|"
    r"ыншы)|st|nd|rd|th))(?![\p{L}\d])"
)
_CONNECTOR = (
    r"(?:батыр|батыра|би|бия|жырау|әулие|қажы|датқа|жолы|ата|ана|хан|хана|ханы|баба|"
    r"ақын|ақына|ибн|лет|года|съезда|де|ла|ван|фон|bi|batyr|khan|zhyrau|ata|ana|of|the|"
    r"upon)(?![\p{L}\d])"
)
# An initial before a surname: "пр. Н. Назарбаева", "ул. Ж.Баласагуна".
_INITIAL = rf"\p{{Lu}}\.(?={_SP}*\p{{Lu}})"
_TOKEN = rf"(?:{_CAP}|{_ORDINAL})"
_INITIALS = rf"(?>(?:{_INITIAL}{_SP}*){{0,2}})"


def _name(words: int, numbered: bool = False) -> str:
    """A name of up to ``words`` words; ``numbered``: it may start with a number, as
    after a Russian street type ("ул. 8 Марта", "ул. 50 лет Октября"). A lower-case word
    of the name may start the next line ("ул. Кабанбай" + line break + "батыра")."""
    number = rf"(?:\d{{1,3}}{_SP}+(?:лет{_SP}+)?(?=\p{{Lu}}))?" if numbered else ""
    return (
        rf"{_B}(?:(?:им\.|имени{_SP}|реки{_SP}|канала{_SP}){_SP}*)?{number}"
        rf"{_INITIALS}{_TOKEN}"
        rf"(?:{_SP}+{_TOKEN}|{_WRAP}{_CONNECTOR}){{0,{words - 1}}}"
    )


_NAME = _name(4, numbered=True)
_SHORT_NAME = _name(3)  # before a type that follows it: it must not take the sentence
# A name in lower case, after an unambiguous marker and before its house: "ул. абая, д.
# 10", as typed in a hurry.
_LOWER_NAME = rf"{_B}(?<!-)\p{{Ll}}[\p{{Ll}}-]{{2,30}}(?={_SP}*,?{_SP}*(?:д\.|дом|\d))"
_LOWER_KK_STREET = (
    rf"{_B}(?<!-)\p{{Ll}}[\p{{Ll}}-]{{2,30}}{_SP}+(?:даңғылы|көшесі)(?![\p{{L}}])"
    rf"(?={_SP}*,?{_SP}*\d)"
)
_MONTHS = (
    r"(?i:январ\p{L}*|феврал\p{L}*|март\p{L}*|апрел\p{L}*|ма[йяею]|июн\p{L}*|июл\p{L}*|"
    r"август\p{L}*|сентябр\p{L}*|октябр\p{L}*|ноябр\p{L}*|декабр\p{L}*|қаңтар\p{L}*|"
    r"ақпан\p{L}*|наурыз\p{L}*|сәуір\p{L}*|мамыр\p{L}*|маусым\p{L}*|шілде\p{L}*|"
    r"тамыз\p{L}*|қыркүйек\p{L}*|қазан\p{L}*|қараша\p{L}*|желтоқсан\p{L}*|january|"
    r"february|march|april|may|june|july|august|september|october|november|december|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|понедельник\p{L}*|"
    r"вторник\p{L}*|сред\p{L}*|четверг\p{L}*|пятниц\p{L}*|суббот\p{L}*|воскресен\p{L}*)"
    r"(?![\p{L}])"
)


def _words(*forms: str, lower: tuple[str, ...] = ()) -> str:
    """Marker words, whole: "ул." or "ул" before a space. ``forms`` in any case;
    ``lower`` as written, as an initial ("А. Иванов") is no marker. After a dot the
    next word may follow without a space ("ул.Абая")."""
    alternatives = []
    if forms:
        alternatives.append("(?i:" + "|".join(forms) + ")")
    alternatives.extend(lower)
    return "(?:" + "|".join(alternatives) + r")(?:(?<=\.)|(?![\p{L}]))"


def _kk(stem: str) -> str:
    """A Kazakh possessive type with its case endings: "көшесі", "көшесінде",
    "көшесіндегі", "көшесінің"; ``stem`` ends in the possessive vowel."""
    endings = "нде(?:гі)?|нің|не|н" if stem.endswith("і") else "нда(?:ғы)?|ның|на|н"
    return rf"{stem}(?:{endings})?"


# --- components ----------------------------------------------------------------------

_STREET_BEFORE = _words(
    r"улиц(?:а|е|у|ы|ей)",
    r"ул\.",
    rf"ул(?={_SP})",
    r"проспект(?:е|а|у|ом)?",
    r"просп\.",
    r"пр-кт\.?",
    r"пр-т\.?",
    r"пр\.",
    r"переул(?:ок|ке|ка|ку|ком)",
    r"пер\.",
    r"бульвар(?:е|а|у|ом)?",
    r"бульв\.",
    r"б-р\.?",
    r"шоссе",
    r"ш\.",
    r"набережн(?:ая|ой|ую)",
    r"наб\.",
    r"площад(?:ь|и)",
    r"пл\.",
    r"проезд(?:е|а|у|ом)?",
    r"пр-д\.?",
    r"тупик(?:е|а|у)?",
    r"туп\.",
    r"алле(?:я|е|и|ю|ей)",
    r"тракт(?:е|а|у)?",
    # transliterated, as in Kazakhstani and Russian addresses in Latin letters
    r"ul\.",
    rf"ul(?={_SP})",
    r"ulitsa",
    r"prosp\.",
    r"prospekt",
    r"pr-t\.?",
    r"per\.",
    r"pereulok",
)
# Markers that are never anything else, before a name in lower case.
_STREET_BEFORE_SURE = _words(
    r"улиц(?:а|е|у|ы|ей)", r"ул\.", r"проспект(?:е|а|у|ом)?", r"пр-кт\.?", r"пр-т\.?",
)  # fmt: skip
_MICRO_BEFORE_SURE = _words(r"мкр\.", r"микрорайон(?:е|а|у|ом)?")
# A form's field for the street: "Улица: Сатпаева", "Көше: Сәтбаев", "Street: Abay".
_STREET_FIELD = _words(r"улица", r"ул\.", r"көше", r"даңғыл", r"проспект", r"street", r"avenue")
# The Russian type after the name: "Невский пр.", "Кутузовский проспект", "Абая ул.";
# short forms only in lower case ("Иванов Ш. А." is a name and initials).
_STREET_AFTER_RU = _words(
    r"улиц(?:а|е|у|ы|ей)",
    r"проспект(?:е|а|у|ом)?",
    r"переул(?:ок|ке|ка|ку|ком)",
    r"бульвар(?:е|а|у|ом)?",
    r"шоссе",
    r"набережн(?:ая|ой|ую)",
    r"проезд(?:е|а|у|ом)?",
    r"тупик(?:е|а|у)?",
    r"алле(?:я|е|и|ю|ей)",
    r"тракт(?:е|а|у)?",
    r"просп\.",
    r"пр-кт\.?",
    r"пр-т\.?",
    r"бульв\.",
    r"б-р\.?",
    r"пр-д\.?",
    lower=(r"ул\.", r"пр\.", r"пер\.", r"ш\.", r"наб\.", r"пл\.", r"туп\."),
)
# St Petersburg's lines of Vasilyevsky Island, with their number: "6-я линия В.О.". A
# "линия" with a name is a hotline, a production or credit line ("Горячая линия 1414").
_LINE = rf"{_B}{_ORDINAL}{_SP}+(?i:лини(?:я|и|ю|ей))(?![\p{{L}}])(?:{_SP}+В\.{_SP}?О\.)?"
_STREET_AFTER_KK = _words(
    _kk("көшесі"),
    r"көш\.",
    _kk(rf"тұйық{_SP}+көшесі"),
    r"тұйығы",
    _kk("даңғылы"),
    r"даңғ\.",
    r"даң\.",
    _kk("алаңы"),
    _kk("бульвары"),
    r"жағалауы",
    r"өткелі",
    r"шоссесі",
    rf"тас{_SP}+жолы",
    r"көшесi",  # with a Latin "i", as typed on some keyboards
    r"данғылы",
    # "Абай атындағы көше": the street named after Abai
    rf"атындағы{_SP}+(?:көше(?:сі)?|даңғыл(?:ы)?|алаң(?:ы)?)",
    lower=(r"к-сі", r"к-і", r"д-лы", r"даң-лы"),
)
# German and Austrian streets, the type glued to the name: "Hauptstraße", "Friedrichstr.".
_STREET_GLUED = (
    r"(?<![\p{L}\d-])\p{Lu}\p{Ll}+(?:-\p{Lu}\p{Ll}+){0,3}"
    r"(?:straße|strasse|str\.|weg|platz|allee|gasse|damm|ufer)(?![\p{L}])"
)
# Romance types before the name, capitalised: "Via Roma 10", "Calle Mayor 5".
_STREET_ROMANCE = (
    r"(?<![\p{L}\d])(?:Via|Viale|Piazza|Piazzale|Corso|Largo|Calle|Avenida|Rua|Carrer|"
    r"Paseo|Rue|Boulevard)"
    rf"(?:{_SP}+(?:de|del|della|di|da|do|dos|das|la|le|des|du|dei)|{_SP}+(?:l|d)['’])*"
    rf"{_SP}*\p{{Lu}}[\p{{L}}'’-]*+(?:{_SP}+\p{{Lu}}[\p{{L}}'’-]*+){{0,2}}"
)
# English street types (USPS Publication 28 and British usage), and the forms written
# in Kazakhstan ("Abay ave.", "Dostyk str."). A Kazakhstani English address puts the
# house number after the street ("Abay ave. 150"); only these types take it there.
_EN_NUMBERED = (
    r"street",
    r"str\.?",
    r"st\.?",
    r"avenue",
    r"ave\.?",
    r"av\.",
    r"road",
    r"rd\.?",
    r"boulevard",
    r"blvd\.?",
    r"lane",
    r"ln\.?",
    r"highway",
    r"hwy\.?",
    r"prospekt",
    r"prospect",
    r"pr\.",
)
_EN_STRONG = (
    *_EN_NUMBERED,
    r"parkway",
    r"pkwy\.?",
    r"crescent",
    r"terrace",
    r"mews",
    r"embankment",
    r"pike",
    r"turnpike",
    r"expressway",
    r"expy\.?",
    r"freeway",
    r"fwy\.?",
    r"causeway",
)
# Types that are often something else: "Supreme Court", "Second Place", "No Way",
# "Google Drive", "Event Loop", "Audit Trail".
_EN_WEAK = (
    r"drive",
    r"loop",
    r"trail",
    r"trl\.?",
    r"court",
    r"ct\.?",
    r"place",
    r"pl\.?",
    r"square",
    r"sq\.?",
    r"way",
    r"circle",
    r"cir\.?",
    r"close",
    r"grove",
    r"row",
    r"gardens",
    r"alley",
    r"dr\.?",
    r"ter\.?",
    r"path",
    r"pass",
    r"point",
    r"ridge",
    r"heights",
    r"park",
    r"green",
    r"hill",
    r"walk",
    r"bend",
    r"crossing",
    r"landing",
    r"plaza",
    r"parade",
    r"esplanade",
)
_STREET_EN_NUMBERED = _words(*_EN_NUMBERED)
_STREET_EN_OTHER = _words(*_EN_STRONG[len(_EN_NUMBERED) :], *_EN_WEAK)
_STREET_EN_STRONG = _words(*_EN_STRONG)
_STREET_EN_WEAK = _words(*_EN_WEAK)
_DIRECTION = r"(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)"
_POST_DIRECTION = r"(?:NE|NW|SE|SW|N|S|E|W|North|South|East|West)(?![\p{L}\d])"
# French: the house number, then the type in lower case: "12 rue de Rivoli".
_FRENCH_TYPES = r"(?:rue|avenue|boulevard|bd|allée|chemin|impasse|quai)"

_MICRO_BEFORE = _words(
    r"микрорайон(?:е|а|у|ом)?",
    r"мкр-н\.?",
    r"мкр\.",
    rf"мкр(?={_SP}|\d)",
    r"м-н\.?",
    r"ш/а",
    r"ш\.а\.",
    rf"ықшам{_SP}+ауданы",
    r"кв-л\.?",
    r"ж/м",
    rf"жилой{_SP}+массив",
    rf"тұрғын{_SP}+алап",
    r"microdistrict",
    r"mkr\.?",
    r"md\.",
    r"mcr\.?",
    lower=(rf"ЖМ(?={_SP})",),
)
_MICRO_AFTER = _words(
    r"микрорайон(?:е|а)?",
    r"мкр-н\.?",
    r"мкр\.?",
    _kk(rf"шағын{_SP}+ауданы"),
    rf"шағын{_SP}+аудан",
    _kk("шағынауданы"),
    r"ш/а",
    r"ш\.а\.",
    r"ы/а",
    _kk(rf"ықшам{_SP}+ауданы"),
    r"microdistrict",
    r"mkr\.?",
    r"md\.",
)
_QUOTED = r"(?:«[^»\r\n]{1,40}»|\"[^\"\r\n]{1,40}\"|“[^”\r\n]{1,40}”|„[^“”\r\n]{1,40}[“”])"
_MICRO_NAME = rf"(?:{_SHORT_NAME}|{_QUOTED}|{_ORDINAL}|{_B}\d{{1,3}}\p{{L}}?(?![\p{{L}}\d]))"

_HOUSE_BEFORE = _words(
    r"үй",
    r"владени(?:е|и|я)",
    r"влд\.",
    r"вл\.",
    lower=(
        # "Дом" with a capital only as a form's field: "г. Алматы, Дом 2" is a name
        r"дом(?:е|а|у|ом)?",
        r"ДОМ(?:Е|А|У|ОМ)?",
        rf"Дом(?={_SP}*[:№])",
        r"д\.",
        rf"д(?={_SP}*\d)",
        rf"Д\.(?={_SP}*(?:№{_SP}*)?\d)",  # upper case, as in registry extracts
        r"h\.",
        rf"d\.(?={_SP}*\d)",
    ),
)
# English "house" before its number, not a year: "Open House 2024".
_HOUSE_EN = _words(r"house")
# Kazakh after its number: with a hyphen or an ending it is a house ("15-үй", "15-үйде");
# with a space only next to its street or flat ("12 үй, 34 пәтер").
_HOUSE_AFTER = _words(r"үй(?:де|дегі|і|інде|індегі)?", r"уй")
_BUILDING = _words(
    r"корпус(?:е|а)?",
    r"корп\.?",
    r"строени(?:е|и|я)",
    r"литера?",
    r"лит\.",
    r"блок(?:е|а)?",
    r"здани(?:е|и|я)",
    r"зд\.",
    r"сооружени(?:е|и|я)",
    r"соор\.",
    r"ғимарат",
    r"ряд",
    r"building",
    r"bldg\.?",
    r"bld\.",
    r"block",
    r"blk\.?",
    r"korp\.?",
    lower=(r"к\.", rf"К\.(?={_SP}*\d)", rf"k\.(?={_SP}*\d)"),
)
_STRUCTURE = _words(r"стр\.")
# Kazakh after its letter or number ("С блогы", "2 корпусы"); Russian after a number
# ("3 блок").
_BUILDING_AFTER_KK = _words(r"блогы", r"корпусы", r"ғимараты")
_BUILDING_AFTER_RU = _words(r"блок", r"корпус")
# A flat or an office: what makes "Абая 10, кв. 5" an address without a street type.
_FLAT_BEFORE = _words(
    r"квартир(?:а|е|ы|у|ой)",
    r"кв\.",
    rf"кв(?={_SP}*\d)",
    r"офис(?:е|а)?",
    r"оф\.",
    r"пәтер",
    r"кеңсе",
    r"kv\.?",
)
_UNIT_BEFORE = _words(
    r"помещени(?:е|и|я)",
    r"помещ\.",
    r"пом\.",
    r"комнат(?:а|е|ы|у)",
    r"комн\.",
    r"ком\.",
    r"кабинет(?:е)?",
    r"каб\.",
    r"бокс(?:е)?",
    r"н\.п\.",
    r"бөлме",
    r"apartment",
    r"apt\.?",
    r"suite",
    r"ste\.?",
    r"unit",
    r"flat",
    r"room",
    r"rm\.?",
    r"office",
    r"of\.",
)
_FLAT_AFTER = _words(
    r"пәтер(?:де|дегі|і|інде|індегі)?",
    r"пәт\.",
    r"патер",
    r"кеңсе(?:сі)?",
    lower=(r"п\.",),
)
_UNIT_AFTER = _words(r"бөлме(?:сі)?")
# "за 3 кв. 2024 г.", "II кв. 2025", "2024, кв. 3": a quarter of a year, not a flat.
_QUARTER = (
    rf"(?:(?<=(?:\d|(?<![\p{{L}}])[IVX]{{1,4}})(?:-?\p{{Ll}}{{1,3}})?{_SP}*)(?i:кв)\.?{_SP}*"
    rf"{_YEAR}|(?<={_YEAR},?{_SP}*)(?i:кв)\.?{_SP}*[1-4](?!\d))"
)
_FLOOR_BEFORE = _words(r"этаж(?:е)?", r"эт\.", r"подъезд(?:е)?", r"floor", r"fl\.")
_FLOOR_AFTER = _words(r"этаж(?:е)?", r"подъезд(?:е)?", r"қабат(?:ы|та|ында)?", r"кіреберіс")
_PLOT = _words(r"участ(?:ок|ке|ка)", r"уч\.", r"уч-к\.?", r"учаскесі", r"plot")
_PO_BOX = (
    r"(?:(?i:а/я|абонентский\s+ящик|а/ж|абоненттік\s+жәшік|p\.?\s?o\.?\s*box|pob|a/ya)"
    rf"(?![\p{{L}}]){_SP}*{_NO}\d{{1,6}}(?!\d))"
)
_CORNER = _words(r"уг\.", r"угол", r"угл\.", rf"corner{_SP}+of", r"бұрышы", r"қиылысы")

_LOCALITY_BEFORE = _words(
    r"город(?:е|а)?",
    r"гор\.",
    r"сел(?:о|е|а)",
    r"пос[её]л(?:ок|ке|ка)",
    r"пос\.",
    r"пгт\.?",
    r"аул(?:е|а)?",
    r"ауыл",
    r"деревн(?:я|е|и)",
    r"дер\.",
    r"станиц(?:а|е|ы)",
    r"ст-ца",
    r"кент",
    rf"city{_SP}+of",
    lower=(
        r"г\.",
        rf"г(?={_SP}+\p{{Lu}})",
        rf"Г\.(?={_SP}*\p{{Lu}}{{2,}}(?![\p{{Ll}}]))",  # registry extracts: "Г. АЛМАТЫ"
        r"с\.",
        r"п\.",
        r"а\.",
        rf"д\.(?={_SP}*\p{{Lu}}\p{{Ll}})",  # деревня: "д. Ивановка"
        r"g\.",
    ),
)
_LOCALITY_AFTER = _words(
    r"қаласы(?:нда|ның)?",
    r"ауылы(?:нда|ның)?",
    r"кенті",
    r"селосы",
    r"поселкесі",
    r"city",
    r"town",
    r"village",
    lower=(r"қ\.", r"а\.", r"ау\."),
)
# Cities a chain may name without a marker: the regional centres and the largest towns
# of Kazakhstan, in Russian, Kazakh and English spellings, and a few foreign capitals.
KNOWN_CITIES = (
    "Алматы",
    "Астана",
    "Нур-Султан",
    "Шымкент",
    "Караганда",
    "Қарағанды",
    "Актобе",
    "Ақтөбе",
    "Тараз",
    "Павлодар",
    "Усть-Каменогорск",
    "Өскемен",
    "Семей",
    "Атырау",
    "Костанай",
    "Қостанай",
    "Кызылорда",
    "Қызылорда",
    "Уральск",
    "Орал",
    "Петропавловск",
    "Петропавл",
    "Актау",
    "Ақтау",
    "Темиртау",
    "Теміртау",
    "Туркестан",
    "Түркістан",
    "Кокшетау",
    "Көкшетау",
    "Талдыкорган",
    "Талдықорған",
    "Экибастуз",
    "Екібастұз",
    "Рудный",
    "Жезказган",
    "Жезқазған",
    "Конаев",
    "Қонаев",
    "Жанаозен",
    "Жаңаөзен",
    "Балхаш",
    "Балқаш",
    "Москва",
    "Санкт-Петербург",
    "Бишкек",
    "Ташкент",
    "Almaty",
    "Astana",
    "Shymkent",
    "Karaganda",
    "Aktobe",
    "Taraz",
    "Pavlodar",
    "Ust-Kamenogorsk",
    "Oskemen",
    "Semey",
    "Atyrau",
    "Kostanay",
    "Kyzylorda",
    "Uralsk",
    "Oral",
    "Petropavlovsk",
    "Aktau",
    "Turkistan",
    "Kokshetau",
    "Taldykorgan",
    "Moscow",
    "London",
    "New York",
    "Berlin",
    "Paris",
    "Beijing",
    "Shanghai",
    "Dubai",
    "Istanbul",
)
_DISTRICT_AFTER = _words(
    r"р-н\.?",
    r"район(?:е|а)?",
    r"ауданы(?:нда|ның)?",
    r"ауд\.",
    r"district",
    r"с/о",
    r"с\.о\.",
    rf"сельск(?:ий|ого){_SP}+округ(?:а)?",
    rf"ауылдық{_SP}+округі?",
)
_DISTRICT_BEFORE = _words(
    r"р-н\.?",
    r"район(?:е|а)?",
    rf"district{_SP}+of",
    r"с/о",
    r"с\.о\.",
    rf"сельск(?:ий|ого){_SP}+округ(?:а)?",
)
_REGION_AFTER = _words(
    r"обл\.",
    rf"обл(?={_SP}|,)",
    r"област(?:ь|и)",
    r"облысы(?:ның)?",
    r"кра(?:й|я|е)",
    r"region",
    r"oblast",
    r"province",
)
_REGION_BEFORE = _words(r"обл\.", r"област(?:ь|и)", r"респ\.")
# Regions by their initials: "ВКО", "СҚО".
_REGION_CODES = ("ВКО", "СКО", "ЗКО", "ЮКО", "ШҚО", "СҚО", "БҚО", "ОҚО")
COUNTRIES = (
    "Республика Казахстан",
    "Республики Казахстан",
    "Казахстан",
    "Қазақстан Республикасы",
    "Қазақстан",
    "Republic of Kazakhstan",
    "Kazakhstan",
    "Российская Федерация",
    "Россия",
    "Russian Federation",
    "Russia",
    "Кыргызстан",
    "Кыргызская Республика",
    "Узбекистан",
    "Uzbekistan",
    "Kyrgyzstan",
    "Беларусь",
    "Belarus",
    "Украина",
    "Ukraine",
    "Грузия",
    "Georgia",
    "Азербайджан",
    "Azerbaijan",
    "Армения",
    "Armenia",
    "Таджикистан",
    "Tajikistan",
    "Туркменистан",
    "Turkmenistan",
    "Китай",
    "China",
    "Турция",
    "Turkey",
    "Türkiye",
    "Германия",
    "Germany",
    "Франция",
    "France",
    "Италия",
    "Italy",
    "Испания",
    "Spain",
    "Нидерланды",
    "Netherlands",
    "Швейцария",
    "Switzerland",
    "Великобритания",
    "United Kingdom",
    "США",
    "United States",
    "United States of America",
    "Canada",
    "Канада",
    "United Arab Emirates",
    "ОАЭ",
    "UAE",
    "India",
    "Japan",
    "South Korea",
    "Republic of Korea",
    "Korea",
    "Singapore",
)
_COUNTRY_CODES = ("РК", "ҚР", "РФ", "USA", "U.S.A.", "UK", "KZ")
_COMPLEX_BEFORE = (
    r"(?:(?i:жилой\s+комплекс|бизнес-центр|бизнес\s+центр|торговый\s+центр|"
    r"residential\s+complex|business\s+cent(?:er|re))|ЖК|ТҚК|БЦ|ТРЦ|ТЦ|BC)(?![\p{L}])"
)
# A garden, dacha or garage cooperative: only with its name in quotes ("ГК РК" is the
# Civil Code).
_COOPERATIVE = r"(?:СНТ|СТ|ДНТ|ДНП|ТСН|ГСК|ПГК)(?![\p{L}])"
_COMPLEX_AFTER = (
    r"(?:(?i:тұрғын\s+үй\s+кешені|бизнес\s+орталығы|business\s+cent(?:er|re)|"
    r"residential\s+complex)(?![\p{L}])|(?:БО|ТҮК)(?![\p{L}]))"
)
# Kazpost's code of a building, also with a space or with Cyrillic letters that look
# like the Latin ones ("Z05 X1Y2", "Х12Т4М8"); not a product's code ("Артикул A12B3C4").
_CODE_LETTER = r"[A-ZАВЕКМНОРСТУХ]"
_PRODUCT = (
    r"(?i:артикул|арт\.|модель|model|sku|серия|series|партия|batch|lot|код|code|p/n|"
    r"part|s/n|serial)"
)
_BUILDING_CODE = (
    rf"(?<![\p{{L}}\d])(?<!{_PRODUCT}[\s:.№#-]{{0,4}})"
    rf"{_CODE_LETTER}\d{{2}}{_SP}?{_CODE_LETTER}\d{_CODE_LETTER}\d(?![\p{{L}}\d])"
)
_UK_POSTCODE = rf"[A-PR-UWYZ][A-HK-Y]?\d[A-Z\d]?{_SP}?\d[ABD-HJLNP-UW-Z]{{2}}(?![\p{{L}}\d])"
_CA_POSTCODE = rf"[A-Z]\d[A-Z]{_SP}?\d[A-Z]\d(?![\p{{L}}\d])"
_CA_PROVINCE = r"(?:AB|BC|MB|NB|NL|NS|NT|NU|ON|PE|QC|SK|YT)"
_US_STATE_ZIP = rf"[A-Z]{{2}}{_SP}+\d{{5}}(?:-\d{{4}})?(?![\p{{L}}\d])"


def _alternatives(words: Iterable[str]) -> str:
    return "|".join(label_regex(w) for w in sorted(set(words), key=len, reverse=True))


def _compile(pattern: str) -> regex.Pattern[str]:
    return regex.compile(pattern, regex.VERSION1)


# Words before a number that make it a reference, not a house: "Section 5 Park Lane",
# "Case 15 Supreme Court", "Lesson 4 Great Silk Road".
_REFERENCE = (
    r"(?i:sections?|chapters?|articles?|art|clauses?|pages?|pp|p|items?|para|paragraphs?|"
    r"parts?|tables?|figures?|fig|appendix|annex|schedule|exhibit|rules?|steps?|"
    r"versions?|v|no|nos|number|cases?|resolutions?|decisions?|rulings?|orders?|phases?|"
    r"stages?|rounds?|lessons?|lectures?|modules?|weeks?|grades?|levels?|episodes?|"
    r"seasons?|issues?|tickets?|releases?|top|"
    r"п|пп|ст|стр|гл|глава|главы|раздел|раздела|пункт|пункта|статья|статьи|бап|бабы|"
    r"тармақ|тармағы|тарау|бөлім)"
)
# Words before a year: "In 2023 Wall Street rallied".
_TEMPORAL = r"(?i:in|since|by|from|until|till|of|during|before|after|year|fy|circa)"
_HOUSE_NUMBER_START = (
    rf"(?<!(?<![\p{{L}}]){_REFERENCE}\.?{_SP}*)"
    rf"(?!(?<=(?<![\p{{L}}]){_TEMPORAL}{_SP}+){_YEAR})"
)


def _house_street(types: str, years: bool) -> str:
    """An English house number, its street and type: "221B Baker Street". ``years``:
    only a number that looks like a year ("2000 Pennsylvania Ave"), which needs a place
    next to it, else none ("Annual Report 2023 Silk Road Fund")."""
    number = rf"(?={_YEAR})" if years else rf"(?!{_YEAR})"
    return (
        rf"{_HOUSE_NUMBER_START}{_NO}{number}{_NUM}(?:{_SP}+{_DIRECTION}\.?)?{_SP}+"
        rf"(?:{_TOKEN})(?:{_SP}+(?:{_TOKEN}|of|the)){{0,3}}{_SP}+{types}\.?"
        rf"(?:{_SP}+{_POST_DIRECTION})?"
    )


# A house's number: no dated year, no measure.
_HOUSE_NUM = rf"{_NOT_DATED_YEAR}{_NUM}{_NOT_MEASURE}"
# Markers and words that may follow a bare house number: "ул. Абая 10 кв 5", "ул. Абая
# 10, г. Алматы", "ул. Абая 10 в г. Алматы". Any other word in lower case makes it a
# count: "Сәтбаев көшесі 2 жыл бұрын", "Oxford Street 5 stores", "Площадь Республики 10
# тысяч человек".
_AFTER_HOUSE = (
    rf"(?:{_FLAT_BEFORE}|{_UNIT_BEFORE}|{_BUILDING}|{_STRUCTURE}|{_FLOOR_BEFORE}|{_FLAT_AFTER}|"
    rf"{_HOUSE_AFTER}|{_FLOOR_AFTER}|{_BUILDING_AFTER_KK}|{_BUILDING_AFTER_RU}|"
    rf"{_LOCALITY_BEFORE}|{_PLOT}|(?:в|во|на|по|и|тел|моб|уг|угол|at|in|tel)(?![\p{{L}}])|"
    # a Kazakh label after the address: "Сәтбаев 22 мекенжайында"
    r"мекен-?жай\p{L}*)"
)
_NOT_COUNT = rf"(?!{_SP}+(?!{_AFTER_HOUSE})\p{{Ll}})"
# A bare number (after a street, or after a name under a label) that is a year is a
# house only when a flat, a building or a floor follows it ("ул. Абая, 2010, кв. 5").
_YEAR_HOUSE = rf"(?:{_FLAT_BEFORE}|{_UNIT_BEFORE}|{_BUILDING}|{_FLOOR_BEFORE})"
_BARE_NUM = rf"(?!{_YEAR}(?!{_GAP_PATTERN}{_YEAR_HOUSE})){_HOUSE_NUM}{_NOT_COUNT}"
_PLOT_NUM = rf"(?!{_YEAR}){_HOUSE_NUM}{_NOT_COUNT}"


def _field(marker: str) -> str:
    """A marker and the spaces after it (a line may wrap after it); in a form also a
    colon ("дом: 22", "кв.: 5"), though not after a word ("Registered office: 221B Baker
    Street" is a label) and not before a street's name ("Office: 450 Lexington Ave")."""
    return (
        rf"(?:{marker}{_SPW}|(?<!\p{{L}}{_SP}+){marker}{_SP}*:{_SP}*"
        rf"(?!{_NO}\d[\p{{L}}\d/-]*{_SP}+\p{{Lu}}))"
    )


_PATTERNS: tuple[tuple[Role, regex.Pattern[str]], ...] = (
    (Role.HOUSE_STREET, _compile(_house_street(_STREET_EN_STRONG, years=False))),
    (Role.WEAK_HOUSE_STREET, _compile(_house_street(_STREET_EN_STRONG, years=True))),
    (Role.WEAK_HOUSE_STREET, _compile(_house_street(_STREET_EN_WEAK, years=False))),
    (
        Role.HOUSE_STREET,
        _compile(
            rf"{_HOUSE_NUMBER_START}{_NUM}(?:{_SP}?(?:bis|ter))?,?{_SP}+{_FRENCH_TYPES}"
            rf"(?:{_SP}+(?:de{_SP}+la|de|du|des|la|le)|{_SP}+(?:l|d)['’])*"
            rf"{_SP}*\p{{Lu}}[\p{{L}}'’-]*+(?:{_SP}+\p{{Lu}}[\p{{L}}'’-]*+){{0,2}}"
        ),
    ),
    (Role.STREET, _compile(rf"{_B}(?<!\p{{L}}{_SP}+){_STREET_FIELD}{_SP}*:{_SP}*\K{_NAME}")),
    (Role.STREET, _compile(rf"{_B}{_STREET_BEFORE}{_SPW}(?:{_NO}){_NAME}")),
    (Role.STREET, _compile(rf"{_B}{_STREET_BEFORE_SURE}{_SP}*{_LOWER_NAME}")),
    (Role.STREET, _compile(rf"{_SHORT_NAME}{_WRAP}{_STREET_AFTER_KK}")),
    (Role.STREET, _compile(_LOWER_KK_STREET)),
    (
        Role.STREET,
        _compile(
            rf"{_SHORT_NAME}{_WRAP}{_STREET_AFTER_RU}"
            # not the type of the next street: "Алматы ул. Абая"
            rf"(?!{_SP}*(?:\p{{Lu}}|«|\"|\d{{1,3}}-?[яйе](?![\p{{L}}])))"
        ),
    ),
    (Role.STREET, _compile(_LINE)),
    (Role.STREET, _compile(rf"{_SHORT_NAME}{_SP}+{_STREET_EN_NUMBERED}\.?")),
    (Role.STREET, _compile(_STREET_GLUED)),
    (Role.STREET, _compile(_STREET_ROMANCE)),
    (Role.NAMED_STREET, _compile(rf"{_SHORT_NAME}{_SP}+{_STREET_EN_OTHER}\.?")),
    (Role.MICRODISTRICT, _compile(rf"{_B}{_field(_MICRO_BEFORE)}{_MICRO_NAME}")),
    (Role.MICRODISTRICT, _compile(rf"{_B}{_MICRO_BEFORE_SURE}{_SP}*{_LOWER_NAME}")),
    (Role.MICRODISTRICT, _compile(rf"{_MICRO_NAME}{_SP}*-?{_SP}*{_MICRO_AFTER}")),
    (
        Role.COMPLEX,
        _compile(rf"{_B}{_COMPLEX_BEFORE}{_SP}*(?:{_QUOTED}|{_SHORT_NAME})"),
    ),
    (Role.COMPLEX, _compile(rf"{_B}{_COOPERATIVE}{_SP}*{_QUOTED}")),
    # "ГК «Автомобилист», ряд 3": a garage cooperative only before its row or box ("ГК
    # «Альфа»" is a group of companies)
    (
        Role.COMPLEX,
        _compile(rf"{_B}ГК{_SP}*{_QUOTED}(?={_SP}*,?{_SP}*(?i:ряд|бокс)(?![\p{{L}}]))"),
    ),
    (Role.COMPLEX, _compile(rf"{_QUOTED}{_SP}*{_COMPLEX_AFTER}")),
    (Role.HOUSE, _compile(rf"{_B}{_field(_HOUSE_BEFORE)}{_NO}{_HOUSE_NUM}")),
    (Role.HOUSE, _compile(rf"{_B}{_field(_HOUSE_EN)}{_NO}(?!{_YEAR}){_HOUSE_NUM}")),
    (Role.HOUSE, _compile(rf"{_B}(?:д\.{_SP}*)?б/н(?![\p{{L}}])")),  # "без номера"
    (Role.HOUSE, _compile(rf"{_NO}{_HOUSE_NUM}{_SP}*-{_SP}*{_HOUSE_AFTER}")),
    (Role.HOUSE, _compile(rf"{_NO}{_HOUSE_NUM}(?:үй|уй)(?:де|дегі|і|інде|індегі)?(?![\p{{L}}])")),
    (Role.SPACED_HOUSE, _compile(rf"{_NO}{_HOUSE_NUM}{_SP}+{_HOUSE_AFTER}")),
    (
        Role.BUILDING,
        _compile(rf"{_B}{_field(_BUILDING)}{_NO}(?:{_NUM}|\p{{Lu}}(?![\p{{L}}\d]))"),
    ),
    (
        Role.BUILDING,
        _compile(rf"(?:{_NUM}|{_B}\p{{Lu}}(?![\p{{L}}\d])){_SP}*-?{_SP}*{_BUILDING_AFTER_KK}"),
    ),
    (Role.BUILDING, _compile(rf"{_NUM}{_SP}+{_BUILDING_AFTER_RU}")),
    (Role.STRUCTURE, _compile(rf"{_B}{_field(_STRUCTURE)}{_NO}{_NUM}")),
    (Role.FLAT, _compile(rf"{_B}(?!{_QUARTER}){_field(_FLAT_BEFORE)}{_NO}{_HOUSE_NUM}")),
    (Role.FLAT, _compile(rf"{_NO}{_HOUSE_NUM}{_SP}*-?{_SP}*{_FLAT_AFTER}")),
    (Role.UNIT, _compile(rf"{_B}{_field(_UNIT_BEFORE)}{_NO}{_HOUSE_NUM}")),
    (Role.UNIT, _compile(rf"{_NO}{_HOUSE_NUM}{_SP}*-?{_SP}*{_UNIT_AFTER}")),
    (Role.UNIT, _compile(rf"(?<![\p{{L}}\d&])#{_SP}*{_NUM}")),
    # a non-residential room: "ВП-5", "НП 12"
    (Role.UNIT, _compile(rf"{_B}(?:ВП|НП)(?:-|{_SP}*){_NUM}")),
    (Role.FLOOR, _compile(rf"{_B}{_field(_FLOOR_BEFORE)}{_NUM}")),
    (Role.FLOOR, _compile(rf"{_NUM}{_SP}*-?{_SP}*{_FLOOR_AFTER}")),
    (Role.FLOOR, _compile(rf"{_B}\d{{1,2}}(?:st|nd|rd|th){_SP}+(?i:floor)(?![\p{{L}}])")),
    (Role.PLOT, _compile(rf"{_B}{_field(_PLOT)}{_NO}{_PLOT_NUM}")),
    (Role.PO_BOX, _compile(rf"{_B}{_PO_BOX}")),
    (Role.CORNER, _compile(rf"{_B}{_CORNER}")),
    (Role.LOCALITY, _compile(rf"{_B}{_LOCALITY_BEFORE}{_SPW}{_SHORT_NAME}")),
    (Role.LOCALITY, _compile(rf"{_SHORT_NAME}{_SP}*{_LOCALITY_AFTER}")),
    (
        Role.LOCALITY,
        _compile(
            rf"{_B}(?:{_alternatives((*KNOWN_CITIES, *(c.upper() for c in KNOWN_CITIES)))}){_E}"
        ),
    ),
    (Role.DISTRICT, _compile(rf"{_SHORT_NAME}{_SP}+{_DISTRICT_AFTER}")),
    (Role.DISTRICT, _compile(rf"{_B}{_DISTRICT_BEFORE}{_SPW}{_SHORT_NAME}")),
    (Role.DISTRICT, _compile(rf"{_B}В\.{_SP}?О\.(?![\p{{L}}])")),  # Vasilyevsky Island
    (Role.REGION, _compile(rf"{_SHORT_NAME}{_SP}+{_REGION_AFTER}")),
    (Role.REGION, _compile(rf"{_B}{_REGION_BEFORE}{_SPW}{_SHORT_NAME}")),
    (Role.REGION, _compile(rf"{_B}(?:{'|'.join(_REGION_CODES)}){_E}")),
    (Role.COUNTRY, _compile(rf"{_B}(?i:{_alternatives(COUNTRIES)}){_E}")),
    (Role.COUNTRY, _compile(rf"{_B}(?:{'|'.join(regex.escape(c) for c in _COUNTRY_CODES)}){_E}")),
    (Role.BUILDING_CODE, _compile(_BUILDING_CODE)),
    # Kazakhstan and Russia: six digits.
    (Role.POSTCODE, _compile(r"(?<![\p{L}\d])\d{6}(?![\p{L}\d])")),
    # UK, Canada (with its province), a US state with its ZIP code, and five digits
    # before a European city: "10115 Berlin", "75001 Paris".
    (
        Role.POSTCODE,
        _compile(
            rf"(?<![\p{{L}}\d])(?:{_UK_POSTCODE}|(?:{_CA_PROVINCE}{_SP}+)?{_CA_POSTCODE}"
            rf"|{_US_STATE_ZIP}|\d{{5}}{_SP}+{_SHORT_NAME})"
        ),
    ),
    (
        Role.BARE,
        _compile(rf"(?!{_MONTHS}){_SHORT_NAME}{_SP}*,?{_SP}*{_NO}(?!{_YEAR}){_BARE_NUM}"),
    ),
    # Aktau's microdistrict, house and flat: "14-5-12", after a label only.
    (
        Role.BARE,
        _compile(r"(?<![\p{L}\d.,/-])\d{1,2}-\d{1,3}-\d{1,4}(?![\p{L}\d.,/-])"),
    ),
    (Role.NUMBER, _compile(rf"(?<!(?:№|#){_SP}*){_BARE_NUM}")),
)

# A town before a US state and ZIP code, a Canadian province and postal code or a UK
# postcode, also on the line before it: "Springfield, IL 62704", "Leeds\nLS1 4AP". Read
# overlapped: "2000 Pennsylvania Ave NW Washington DC 20006" names the town "Washington",
# not "Ave NW Washington".
_TOWN_BEFORE_POSTCODE = _compile(
    rf"(?!{_POST_DIRECTION}{_SP}){_SHORT_NAME}(?=,?(?:{_SP}+|{_SP}*{_BREAK}{_SP}*)"
    rf"(?:{_US_STATE_ZIP}|{_CA_PROVINCE}{_SP}+{_CA_POSTCODE}|{_UK_POSTCODE}))"
)

_GAP = regex.compile(_GAP_PATTERN)
_GAP_WORDS = regex.compile(_GAP_WORDS_PATTERN)
_GAP_LINE = regex.compile(_LINE_GAP)
# A bare number is a house only right after a street, a microdistrict or a corner.
_NUMBER_AFTER = frozenset({Role.STREET, Role.MICRODISTRICT, Role.CORNER})
_STREETS = frozenset({Role.STREET, Role.NAMED_STREET, Role.HOUSE_STREET, Role.WEAK_HOUSE_STREET})
_UNITS = frozenset({Role.FLAT, Role.UNIT})
# Chosen after all other components, in this order.
_TIERS = {Role.BARE: 1, Role.NUMBER: 2}
# What makes "5 Supreme Court" an address: a place or a flat next to it.
_PLACES = frozenset({Role.POSTCODE, Role.LOCALITY, Role.REGION, Role.COUNTRY, *_UNITS})
# Of two components at one place and of one length, the first of these: a complex
# before a city ("ЖК Esentai City").
_PRIORITY = {
    role: index
    for index, role in enumerate(
        (
            Role.HOUSE_STREET,
            Role.WEAK_HOUSE_STREET,
            Role.COMPLEX,
            *(r for r in Role if r not in _STREETS and r is not Role.COMPLEX),
            Role.STREET,
            Role.NAMED_STREET,
        )
    )
}

ADDRESS_LABELS: tuple[str, ...] = (
    # ru
    "адрес",
    "юридический адрес",
    "фактический адрес",
    "почтовый адрес",
    "домашний адрес",
    "адрес регистрации",
    "адрес прописки",
    "адрес проживания",
    "адрес места жительства",
    "адрес места регистрации",
    "адрес места проживания",
    "адрес доставки",
    "прописка",
    "место жительства",
    "место проживания",
    "место фактического проживания",
    "место регистрации",
    "место нахождения",
    "местонахождение",
    "местожительство",
    "по адресу",
    "проживающий",
    "проживающая",
    "проживающего",
    "проживающей",
    "проживает",
    "проживаю",
    "зарегистрирован",
    "зарегистрирована",
    "зарегистрированный",
    "зарегистрированная",
    "зарегистрированного",
    # kk
    "мекенжай",
    "мекенжайы",
    "мекен-жай",
    "мекен-жайы",
    "мекен жайы",
    "адресі",
    "заңды мекенжайы",
    "нақты мекенжайы",
    "пошталық мекенжайы",
    "тұратын мекенжайы",
    "тұрғылықты мекенжайы",
    "тіркелген мекенжайы",
    "тұрғылықты жері",
    "тіркелген жері",
    "тұратын жері",
    "мекенжайы бойынша",
    # en
    "address",
    "home address",
    "residential address",
    "registered address",
    "registered office",
    "mailing address",
    "postal address",
    "billing address",
    "shipping address",
    "street address",
    "residence",
    "ship to",
    "residing at",
    "resides at",
    "lives at",
    "located at",
    "domiciled at",
)
# Labels that are also common words: "в адрес Ответчика" (to the defendant), "will
# address Issue 42", "located at Line 45". They make less than a street level an
# address only before a colon or a dash.
_GENERIC_LABELS = ("адрес", "мекенжай", "мекенжайы", "address", "located at", "проживает")
# Labels of an e-mail, web or IP address: "E-mail address:", "адрес электронной почты",
# "электрондық пошта мекенжайы".
_ELECTRONIC_BEFORE = (
    r"(?i:e-?mail|ip|web|mac|url|сайт|сайттың|интернет|веб|электрондық(?:\s+пошта)?)"
)
_ELECTRONIC_AFTER = (
    r"(?i:электронной|эл\.|сайта|веб|интернет|e-?mail|ip|of\s+(?:the\s+)?(?:web)?site)"
)


def _label_pattern(labels: Iterable[str], colon: bool) -> str:
    # "Адрес объекта:", "Адрес (улица, дом, кв.):"
    tail = r"(?:\s+\p{Ll}+)?(?:\s*\([^)\n]{0,40}\))?\s*[:–—-]" if colon else ""
    return (
        rf"(?<![\w-])(?<!{_ELECTRONIC_BEFORE}[\s-]{{0,3}})(?<!(?<![\w-])(?i:в|на)\s+)"
        rf"(?:{_alternatives(labels)})(?![\w-])(?!\s*{_ELECTRONIC_AFTER}){tail}"
    )


_LABELS = regex.compile(_label_pattern(ADDRESS_LABELS, colon=False), regex.IGNORECASE)
_STRONG_LABELS = regex.compile(
    _label_pattern([w for w in ADDRESS_LABELS if w not in _GENERIC_LABELS], colon=False)
    + "|"
    + _label_pattern(_GENERIC_LABELS, colon=True),
    regex.IGNORECASE,
)
# A Kazakh label after the address: "Абай 10 мекенжайында тұратын".
_LABELS_AFTER = regex.compile(
    r"(?<![\w-])(?:мекенжайында(?:ғы)?|мекен-жайында|мекенжайына|мекенжайы\s+бойынша|"
    r"мекенжайда)(?![\w-])",
    regex.IGNORECASE,
)
# A building code alone is an address after a postcode label: "Индекс: Z05X1Y2".
_POSTCODE_LABELS = regex.compile(
    r"(?<![\w-])(?:почтовый\s+индекс|пошта\s+индексі|индексі|индекс|post\s*code|"
    r"postal\s+code|zip(?:\s+code)?)(?![\w-])",
    regex.IGNORECASE,
)
_SENTENCE_END = regex.compile(r"[.!?](?:\s|$)")
LABEL_DISTANCE = 20


@dataclass(frozen=True, slots=True)
class Component:
    start: int
    end: int
    role: Role


@dataclass(frozen=True, slots=True)
class Address:
    start: int
    end: int
    # The chain has a street level of its own; otherwise only a label made it one.
    structured: bool
    components: tuple[Component, ...]


def components(text: str) -> list[Component]:
    """The address components of ``text``, without overlaps: the earliest first, and of
    two at one place the longer. A bare name and number, then a bare number, only where
    no other component is: they must not take a house number from a street ("Sarah
    Collins, 742 Evergreen Terrace", "Құжаттарды 4 шағын аудан")."""
    tiers: dict[int, list[Component]] = {0: [], 1: [], 2: []}
    for role, pattern in _PATTERNS:
        tier = _TIERS.get(role, 0)
        tiers[tier].extend(Component(m.start(), m.end(), role) for m in pattern.finditer(text))
    tiers[0].extend(
        Component(m.start(), m.end(), Role.LOCALITY)
        for m in _TOWN_BEFORE_POSTCODE.finditer(text, overlapped=True)
    )
    chosen: list[Component] = []
    for tier in (0, 1, 2):
        found = sorted(tiers[tier], key=lambda c: (c.start, -(c.end - c.start), _PRIORITY[c.role]))
        if tier == 0:
            for component in found:  # in order: only the last chosen can overlap
                if not chosen or component.start >= chosen[-1].end:
                    chosen.append(component)
            continue
        starts = [c.start for c in chosen]
        added: list[Component] = []
        for component in found:
            index = bisect_left(starts, component.start)
            before = chosen[index - 1] if index > 0 else None
            after = chosen[index] if index < len(chosen) else None
            clear = (before is None or before.end <= component.start) and (
                after is None or after.start >= component.end
            )
            if clear and (not added or added[-1].end <= component.start):
                added.append(component)
        chosen = sorted(chosen + added, key=lambda c: c.start)
    return chosen


def _joined(text: str, chain: list[Component], item: Component, within_lines: bool) -> bool:
    """Whether ``item`` continues the chain."""
    last = chain[-1]
    if within_lines:
        if _GAP_LINE.fullmatch(text, last.end, item.start) is None:
            return False
    elif item.role is Role.NUMBER:
        # a bare number only right after its street, with no preposition between
        return last.role in _NUMBER_AFTER and _GAP.fullmatch(text, last.end, item.start) is not None
    elif _GAP_WORDS.fullmatch(text, last.end, item.start) is None:
        return False
    return item.role is not Role.NUMBER or last.role in _NUMBER_AFTER


def _chains(text: str, items: list[Component], within_lines: bool) -> Iterator[list[Component]]:
    chain: list[Component] = []
    has_street = False
    for item in items:
        if within_lines and any(c in text[item.start : item.end] for c in "\r\n"):
            if chain:
                yield chain
            chain, has_street = [], False
            continue
        joined = bool(chain) and _joined(text, chain, item, within_lines)
        if joined and item.role in _STREETS and has_street and chain[-1].role is not Role.CORNER:
            # A second street is the next address of a list, unless a corner joins them:
            # "ул. Абая и ул. Байзакова", "пр. Абая/ул. Байзакова".
            joined = _CONNECTED.match(text, chain[-1].end, item.start) is not None
        if not joined:
            if chain:
                yield chain
            chain, has_street = [], False
            if item.role is Role.NUMBER:
                continue
        chain.append(item)
        has_street = has_street or item.role in _STREETS
    if chain:
        yield chain


def _house_after(chain: list[Component], index: int) -> bool:
    """A house right after the street: a number, a house, or a building ("Abay Ave.,
    bld. 10", Zelenograd's "корп. 1124")."""
    following = chain[index + 1] if index + 1 < len(chain) else None
    return following is not None and following.role in (
        Role.NUMBER,
        Role.HOUSE,
        Role.SPACED_HOUSE,
        Role.BUILDING,
    )


def _is_house(chain: list[Component], index: int) -> bool:
    """Whether a house component is one: a spaced "12 үй" only right after its street or
    microdistrict, or before a flat."""
    if chain[index].role is Role.HOUSE:
        return True
    if chain[index].role is not Role.SPACED_HOUSE:
        return False
    before = chain[index - 1].role if index > 0 else None
    after = chain[index + 1].role if index + 1 < len(chain) else None
    return before in (*_STREETS, Role.MICRODISTRICT, Role.COMPLEX) or after in _UNITS


def _complete(chain: list[Component]) -> bool:
    """Whether the chain has a street level of its own, without a label."""
    has = {c.role for c in chain}
    if Role.HOUSE_STREET in has or (Role.WEAK_HOUSE_STREET in has and has & _PLACES):
        return True
    houses = [i for i in range(len(chain)) if _is_house(chain, i)]
    streets = has & {Role.STREET, Role.NAMED_STREET, Role.MICRODISTRICT, Role.COMPLEX}
    if streets and (houses or Role.PLOT in has):
        return True
    for index, component in enumerate(chain):
        if (
            component.role in _NUMBER_AFTER
            and _house_after(chain, index)
            and (component.role is not Role.CORNER or has & _STREETS)
        ):
            return True
        # "Абая 10, кв. 5": a name and a number are a street and its house when a flat
        # or an office follows.
        following = chain[index + 1] if index + 1 < len(chain) else None
        if component.role is Role.BARE and following is not None and following.role is Role.FLAT:
            return True
    if has & {Role.MICRODISTRICT, Role.COMPLEX} and has & {*_UNITS, Role.BUILDING, Role.PLOT}:
        return True
    # A village and its house or plot after it: "с. Ақсай, уч. 15" (not "Детский дом №
    # 5, г. Алматы"); a rural district and its plot: "с/о Ельтай, уч. 123".
    for place, i in ((c.role, i) for i, c in enumerate(chain)):
        if place not in (Role.LOCALITY, Role.DISTRICT):
            continue
        if any(
            j > i and (c.role is Role.PLOT or (place is Role.LOCALITY and j in houses))
            for j, c in enumerate(chain)
        ):
            return True
    if Role.BUILDING_CODE in has and has & (
        (STREET_LEVEL - {Role.BUILDING_CODE}) | {Role.LOCALITY}
    ):
        return True
    return Role.PO_BOX in has and bool(has & {Role.POSTCODE, Role.LOCALITY})


def _labelled_level(chain: list[Component]) -> bool:
    """A street level once a label says the chain is an address: a street without its
    house, a name and a number ("Абая 10"), a microdistrict, a building code."""
    return any(
        c.role in (*_STREETS, Role.BARE, Role.MICRODISTRICT, Role.COMPLEX, Role.PLOT)
        or c.role is Role.BUILDING_CODE
        for c in chain
    )


def _label_before(text: str, start: int, pattern: regex.Pattern[str]) -> bool:
    """A label before ``start`` in the same sentence."""
    if not has_label_before(text, start, pattern, LABEL_DISTANCE):
        return False
    left = text[max(0, start - LABEL_DISTANCE - 80) : start]
    labels = list(pattern.finditer(left))
    return not labels or not _SENTENCE_END.search(left, labels[-1].end())


def _has_label(text: str, chain: list[Component], strong: bool) -> bool:
    """An address label for the chain; ``strong``: one that makes less than a street
    level an address, not a word that is often something else ("в адрес", "will
    address")."""
    if _label_before(text, chain[0].start, _STRONG_LABELS if strong else _LABELS):
        return True
    if has_label_after(text, chain[-1].end, _LABELS_AFTER):
        return True
    return (
        len(chain) == 1
        and chain[0].role is Role.BUILDING_CODE
        and _label_before(text, chain[0].start, _POSTCODE_LABELS)
    )


def find_addresses(
    text: str, labelled: bool | None = None, within_lines: bool = False
) -> list[Address]:
    """The addresses of ``text``. ``labelled=True`` reads all of it as an address's
    value, as under an "Адрес" column header; ``None`` looks for labels in the text.
    ``within_lines``: each chain within one line, joined only by spaces and commas with
    a space after them, as verification reads an output that joins text nodes, lines
    and the cells of a CSV row."""
    found: list[Address] = []
    for chain in _chains(text, components(text), within_lines):
        structured = _complete(chain)
        if not structured:
            label = labelled if labelled is not None else _has_label(text, chain, strong=True)
            if not (label and _labelled_level(chain)):
                continue
        elif not (labelled or _has_label(text, chain, strong=False)):
            # Without a label a bare name and number is no part of the address unless a
            # flat follows it ("Абая 10, кв. 5"): cut it off the edges.
            while len(chain) > 1 and chain[0].role is Role.BARE and chain[1].role is not Role.FLAT:
                chain = chain[1:]
            while chain and chain[-1].role is Role.BARE:
                chain = chain[:-1]
        if chain:
            found.append(Address(chain[0].start, _closed(text, chain), structured, tuple(chain)))
    return found


_CLOSING = regex.compile(rf"{_SP}*\)")


def _closed(text: str, chain: list[Component]) -> int:
    """The end of the address, with the bracket it opened: "пр. Абая, 150 (уг. ул.
    Байзакова)"."""
    end = chain[-1].end
    span = text[chain[0].start : end]
    if span.count("(") > span.count(")"):
        closing = _CLOSING.match(text, end)
        if closing:
            return closing.end()
    return end


class AddressRecognizer(DeterministicRecognizer):
    ENTITY = ADDRESS
    CONTEXT: ClassVar[tuple[str, ...]] = ADDRESS_LABELS
    SCORE: ClassVar[float] = 0.85
    # A street without its house, or a name and a number, after an address label.
    LABELLED_SCORE: ClassVar[float] = 0.6

    def __init__(
        self,
        supported_language: str = "en",
        *,
        structured_only: bool = False,
        within_lines: bool = False,
    ) -> None:
        """``structured_only`` and ``within_lines`` are for verification, which scans an
        output whose text nodes, lines and CSV cells are joined: only addresses that
        need no label, each within one line and one cell."""
        self.structured_only = structured_only
        self.within_lines = within_lines
        super().__init__(supported_language=supported_language)

    def find(self, text: str) -> Iterable[Candidate]:
        for address in find_addresses(text, within_lines=self.within_lines):
            if self.structured_only and not address.structured:
                continue
            if address.structured:
                yield Candidate(
                    address.start, address.end, self.SCORE, True, "address: street level"
                )
            else:
                yield Candidate(
                    address.start,
                    address.end,
                    self.LABELLED_SCORE,
                    False,
                    "address: after an address label",
                    False,
                )


# --- placeholder key -----------------------------------------------------------------

_KEY_TOKEN = regex.compile(r"#|[\p{L}\p{M}\d]+(?:[-/][\p{L}\p{M}\d]+)*")
# "15-үй", "5-пәтер": the number and its marker are two words of the key.
_NUMBER_MARKER = regex.compile(r"(?<=\d)-(?=\p{Ll}{2})")
# "10 А", "10 «А»": one house number, written "10а"; "10 / 1" is "10/1".
_HOUSE_LETTER = regex.compile(r"(?<=\d)\s*[«\"“]?\s*(\p{L})[»\"”]?(?![\p{L}])")
_NUMBER_SLASH = regex.compile(r"(?<=\d)\s*([/\\-])\s*(?=\d)")
# "10к2": house 10, building 2.
_GLUED_BUILDING = regex.compile(r"(?<=\d)(?:к|k)(?=\d)")
_CANONICAL = {
    **dict.fromkeys(("улица", "улице", "улицы", "улицу", "улицей"), "ул"),
    **dict.fromkeys(
        ("проспект", "проспекте", "проспекта", "проспекту", "просп", "пр-кт", "пр-т"), "пр"
    ),
    **dict.fromkeys(("переулок", "переулке", "переулка"), "пер"),
    **dict.fromkeys(("бульвар", "бульваре", "бульв"), "б-р"),
    "шоссе": "ш",
    **dict.fromkeys(("набережная", "набережной"), "наб"),
    **dict.fromkeys(("площадь", "площади"), "пл"),
    **dict.fromkeys(("тупик", "тупике"), "туп"),
    **dict.fromkeys(("микрорайон", "микрорайоне", "микрорайона", "мкр-н", "м-н"), "мкр"),
    **dict.fromkeys(("квартира", "квартире", "квартиры", "квартиру"), "кв"),
    **dict.fromkeys(("корпус", "корпусе", "корпуса", "корп"), "к"),
    **dict.fromkeys(("строение", "строении"), "стр"),
    **dict.fromkeys(("офис", "офисе", "офиса"), "оф"),
    **dict.fromkeys(("помещение", "помещении", "помещ"), "пом"),
    "комната": "комн",
    "кабинет": "каб",
    **dict.fromkeys(("этаж", "этаже"), "эт"),
    **dict.fromkeys(("участок", "участке"), "уч"),
    **dict.fromkeys(("город", "городе", "города", "гор"), "г"),
    **dict.fromkeys(("область", "области"), "обл"),
    **dict.fromkeys(("район", "районе", "района"), "р-н"),
    **dict.fromkeys(("көшесі", "көшесінде", "көшесіндегі", "көшесінің", "к-сі", "к-і"), "көш"),
    **dict.fromkeys(("даңғылы", "даңғылында", "даңғылындағы", "даңғ", "д-лы", "даң-лы"), "даң"),
    **dict.fromkeys(("қаласы", "қаласында"), "қ"),
    **dict.fromkeys(("пәтер", "пәтері", "пәтерде", "пәтерінде", "пәт", "патер"), "пәтер"),
    **dict.fromkeys(("қабат", "қабаты", "қабатта"), "қабат"),
    **dict.fromkeys(("street", "str", "straße", "strasse"), "st"),
    **dict.fromkeys(("avenue", "av"), "ave"),
    "road": "rd",
    "boulevard": "blvd",
    "lane": "ln",
    **dict.fromkeys(("apartment", "unit", "suite", "ste", "flat", "#"), "apt"),
    **dict.fromkeys(("building", "bld"), "bldg"),
    "floor": "fl",
    **dict.fromkeys(("prospekt", "prospect"), "pr"),
}
# Markers dropped from a house: "д. 10", "дом 10", "10-үй" and "10" after a street are
# one house. Only in a house: "блок D" keeps its letter.
_HOUSE_MARKERS = frozenset(
    {"д", "дом", "доме", "дома", "үй", "үйде", "үйі", "үйінде", "уй", "house", "h", "d"}
)
# Type and marker words. One that ends a component goes first: "Абая ул." and "ул. Абая",
# "5-пәтер" and "пәтер 5", "3 этаж" and "этаж 3" are one value; "10 к 2" (house 10,
# building 2) keeps its order.
_MARKERS = frozenset(_CANONICAL.values()) | {"ул", "кв", "оф", "к", "apt", "мкр", "уч"}
_GLUED_STREET = regex.compile(r"(?<=\p{L}{3})(?:straße|strasse|str)$")


def _component_key(role: Role, piece: str) -> str:
    normal = piece.casefold().replace("ё", "е")
    normal = _NUMBER_MARKER.sub(" ", normal)
    normal = _NUMBER_SLASH.sub(r"\1", normal)
    if role in (Role.HOUSE, Role.SPACED_HOUSE, Role.NUMBER, Role.FLAT, Role.UNIT):
        normal = _HOUSE_LETTER.sub(r"\1", normal)
    normal = _GLUED_BUILDING.sub(" к ", normal)
    words: list[str] = []
    for token in _KEY_TOKEN.findall(normal):
        token = _GLUED_STREET.sub("str", _CANONICAL.get(token, token))
        if role in (Role.HOUSE, Role.SPACED_HOUSE, Role.NUMBER) and token in _HOUSE_MARKERS:
            continue
        words.append(token)
    if len(words) > 1 and words[-1] in _MARKERS and words[0] not in _MARKERS:
        words = [words[-1], *words[:-1]]
    return " ".join(words)


def address_key(text: str) -> str:
    """One value however it is written: "ул. Абая, д. 10, кв. 5" and "улица Абая, 10,
    квартира 5" are one address. Every part of the chain counts, its postcode and city
    too: one street and house in two cities are two addresses, and an address with its
    city and the same without it get two placeholders, never one for two homes. Marker
    words are in one spelling and come first, house markers are left out; a text with
    no component is compared as written."""
    parts = components(text)
    if not parts:
        return " ".join(_KEY_TOKEN.findall(text.casefold().replace("ё", "е")))
    return " ".join(_component_key(c.role, text[c.start : c.end]) for c in parts)
