"""Generated synthetic documents with exact gold spans (Phase 4, step 1).

The hand-written corpus (``tests/fixtures/corpus``) was written alongside the rules, so
its score says that the corpus passes. This generator gives numbers that the rules were
not fitted to: contracts, applications, CVs and letters in Russian, Kazakh, English and
mixed languages, with values drawn at random from pools of invented ones.

Two splits use disjoint halves of every pool (names, streets, cities, organizations) and
different random streams:

* ``dev`` may be looked at while rules are tuned (``scripts/benchmark.py --errors``);
* ``held-out`` is only scored: its errors are not printed, so that tuning does not fit it.

The same templates serve both splits, so the held-out score measures new values in known
phrasing, not new phrasing.

Gold follows the corpus conventions (``tests/fixtures/corpus/README.md``): names in any
grammatical case, with the case ending ("Сапарова Ержана", "Сәрсенбаевтың"); a date is a
date of birth only when labelled as one; an organization when it has a legal form.
Values are invented: identifiers have valid check digits but random serials, phones use
fictional ranges where they exist, e-mail domains are ``example.*``, IP addresses are
from documentation and private ranges, card numbers have a computed Luhn digit, bank
codes are 995..999.
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

import regex

from engine.core.detection.entity_types import (
    ADDRESS,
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
from engine.core.kazakh_latin import to_latin
from engine.evaluation.corpus import Sample, Span
from engine.recognizers.kazakh.identifiers import kz_check_digit
from engine.recognizers.russian.identifiers import account_key_valid, snils_check

__all__ = ["KINDS", "LANGS", "LATIN", "SPLITS", "generate", "kk_case", "ru_case"]

Split = Literal["dev", "held-out"]
SPLITS: tuple[Split, ...] = ("dev", "held-out")
# "kk-latn": the Kazakh templates written in the Latin alphabet, 2021 and 2018 versions in
# turn (Phase 4, step 4).
# "switch": languages change inside a paragraph or a sentence (Phase 4, step 8); its
# held-out samples come from templates of their own.
LANGS = ("ru", "kk", "en", "mixed", "kk-latn", "switch")
LATIN = "kk-latn"
# "ids": a personnel form with identity documents and, for Russia, tax and pension
# numbers and bank details (Phase 4, step 5).
KINDS = ("contract", "form", "cv", "letter", "ids", "vehicle")

Case = Literal["nom", "gen", "dat", "acc", "ins"]


# --- Pools -------------------------------------------------------------------------------
# Every pool is split in two by position (even: dev, odd: held-out).

_RU_MALE = (
    "Алексей", "Андрей", "Сергей", "Дмитрий", "Иван", "Олег", "Михаил", "Николай",
    "Роман", "Артём", "Виктор", "Максим", "Егор", "Денис", "Борис", "Игорь",
    "Владимир", "Константин", "Георгий", "Антон", "Вадим", "Григорий", "Тимофей", "Леонид",
)  # fmt: skip
_RU_FEMALE = (
    "Анна", "Мария", "Елена", "Ольга", "Наталья", "Ирина", "Татьяна", "Светлана",
    "Юлия", "Екатерина", "Дарья", "Ксения", "Марина", "Алина", "Вероника", "Полина",
    "Галина", "Людмила", "Евгения", "Валентина", "Надежда", "Софья", "Кира", "Лариса",
)  # fmt: skip
_RU_SURNAMES = (
    "Иванов", "Смирнов", "Кузнецов", "Попов", "Васильев", "Петров", "Соколов", "Михайлов",
    "Новиков", "Фёдоров", "Морозов", "Волков", "Алексеев", "Лебедев", "Семёнов", "Егоров",
    "Павлов", "Козлов", "Степанов", "Николаев", "Орлов", "Андреев", "Макаров", "Никитин",
    "Захаров", "Зайцев", "Борисов", "Яковлев", "Григорьев", "Романов", "Сорокин", "Белов",
    "Покровский", "Вишневский", "Островский", "Ковальский", "Ким", "Пак", "Шевченко",
    "Ткаченко",
)  # fmt: skip
_RU_PATRONYMICS = (
    "Алексеевич", "Андреевич", "Сергеевич", "Дмитриевич", "Иванович", "Олегович",
    "Михайлович", "Николаевич", "Романович", "Викторович", "Максимович", "Евгеньевич",
    "Борисович", "Игоревич", "Владимирович", "Константинович", "Петрович", "Юрьевич",
    "Анатольевич", "Валерьевич", "Геннадьевич", "Павлович", "Александрович", "Васильевич",
)  # fmt: skip

# Kazakh names: (Kazakh spelling, the Russian spelling of the same name).
_KZ_MALE = (
    ("Ержан", "Ержан"), ("Нұрлан", "Нурлан"), ("Асхат", "Асхат"), ("Болат", "Болат"),
    ("Данияр", "Данияр"), ("Ерлан", "Ерлан"), ("Тимур", "Тимур"), ("Арман", "Арман"),
    ("Бауыржан", "Бауржан"), ("Серік", "Серик"), ("Марат", "Марат"), ("Талғат", "Талгат"),
    ("Қанат", "Канат"), ("Жандос", "Жандос"), ("Азамат", "Азамат"), ("Дастан", "Дастан"),
    ("Асқар", "Аскар"), ("Айдос", "Айдос"), ("Ерболат", "Ерболат"), ("Нұржан", "Нуржан"),
    ("Қайрат", "Кайрат"), ("Мұрат", "Мурат"), ("Жәнібек", "Жанибек"), ("Ғалым", "Галым"),
)  # fmt: skip
_KZ_FEMALE = (
    ("Динара", "Динара"), ("Мадина", "Мадина"), ("Жанна", "Жанна"), ("Әлия", "Алия"),
    ("Гүлнара", "Гульнара"), ("Камила", "Камила"), ("Айгерім", "Айгерим"), ("Сәуле", "Сауле"),
    ("Әсем", "Асем"), ("Қарлығаш", "Карлыгаш"), ("Айжан", "Айжан"), ("Жанар", "Жанар"),
    ("Ақмарал", "Акмарал"), ("Дана", "Дана"), ("Балжан", "Балжан"), ("Индира", "Индира"),
    ("Зарина", "Зарина"), ("Лаура", "Лаура"), ("Аружан", "Аружан"), ("Томирис", "Томирис"),
)  # fmt: skip
_KZ_SURNAMES = (
    ("Сәрсенбаев", "Сарсенбаев"), ("Жұмабаев", "Жумабаев"), ("Нұрланов", "Нурланов"),
    ("Ахметов", "Ахметов"), ("Қасымов", "Касымов"), ("Оспанов", "Оспанов"),
    ("Сүлейменов", "Сулейменов"), ("Әбенов", "Абенов"), ("Есенов", "Есенов"),
    ("Байжанов", "Байжанов"), ("Ысқақов", "Искаков"), ("Төлегенов", "Тулегенов"),
    ("Кенжебаев", "Кенжебаев"), ("Садықов", "Садыков"), ("Омаров", "Омаров"),
    ("Бекмұханов", "Бекмуханов"), ("Ержанов", "Ержанов"), ("Кәрімов", "Каримов"),
    ("Рахымов", "Рахимов"), ("Сапаров", "Сапаров"), ("Тоқтаров", "Токтаров"),
    ("Мұқанов", "Муканов"), ("Әлиев", "Алиев"), ("Шәріпов", "Шарипов"),
)  # fmt: skip

_EN_MALE = (
    "James", "Michael", "David", "Robert", "Daniel", "Thomas", "Andrew", "Christopher",
    "Matthew", "Richard", "Steven", "Paul", "Mark", "George", "Edward", "Peter",
    "Henry", "Samuel", "Oliver", "Jack",
)  # fmt: skip
_EN_FEMALE = (
    "Emily", "Sarah", "Jessica", "Laura", "Emma", "Olivia", "Sophie", "Rachel",
    "Hannah", "Charlotte", "Rebecca", "Lucy", "Grace", "Amelia", "Megan", "Claire",
    "Helen", "Alice", "Kate", "Natalie",
)  # fmt: skip
_EN_SURNAMES = (
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Miller", "Davis", "Wilson",
    "Anderson", "Taylor", "Morgan", "Moore", "Martin", "Thompson", "White", "Harris",
    "Clark", "Lewis", "Walker", "Hall", "Allen", "Young", "King", "Wright",
    "Scott", "Green", "Baker", "Adams", "Nelson", "Hill", "Campbell", "Mitchell",
    "Roberts", "Carter", "Phillips", "Evans", "Turner", "Parker", "Collins", "Edwards",
)  # fmt: skip

# (Russian, Kazakh, English) names of a city.
_CITIES = (
    ("Алматы", "Алматы", "Almaty"), ("Астана", "Астана", "Astana"),
    ("Шымкент", "Шымкент", "Shymkent"), ("Караганда", "Қарағанды", "Karaganda"),
    ("Актобе", "Ақтөбе", "Aktobe"), ("Павлодар", "Павлодар", "Pavlodar"),
    ("Усть-Каменогорск", "Өскемен", "Oskemen"), ("Семей", "Семей", "Semey"),
    ("Костанай", "Қостанай", "Kostanay"), ("Атырау", "Атырау", "Atyrau"),
    ("Актау", "Ақтау", "Aktau"), ("Тараз", "Тараз", "Taraz"),
    ("Кокшетау", "Көкшетау", "Kokshetau"), ("Петропавловск", "Петропавл", "Petropavl"),
    ("Туркестан", "Түркістан", "Turkistan"), ("Уральск", "Орал", "Oral"),
    ("Кызылорда", "Қызылорда", "Kyzylorda"), ("Талдыкорган", "Талдықорған", "Taldykorgan"),
)  # fmt: skip
# (Russian "ул. …", Kazakh "… көшесі", English "… Street").
_STREETS = (
    ("Абая", "Абай", "Abay"), ("Сатпаева", "Сәтбаев", "Satpayev"),
    ("Толе би", "Төле би", "Tole Bi"), ("Жандосова", "Жандосов", "Zhandosov"),
    ("Байтурсынова", "Байтұрсынұлы", "Baitursynuly"), ("Кабанбай батыра", "Қабанбай батыр",
    "Kabanbay Batyr"), ("Богенбай батыра", "Бөгенбай батыр", "Bogenbay Batyr"),
    ("Наурызбай батыра", "Наурызбай батыр", "Nauryzbay Batyr"), ("Ауэзова", "Әуезов",
    "Auezov"), ("Сейфуллина", "Сейфуллин", "Seifullin"), ("Желтоксан", "Желтоқсан",
    "Zheltoksan"), ("Курмангазы", "Құрманғазы", "Kurmangazy"), ("Шевченко", "Шевченко",
    "Shevchenko"), ("Розыбакиева", "Розыбакиев", "Rozybakiev"), ("Жарокова", "Жароков",
    "Zharokov"), ("Муратбаева", "Мұратбаев", "Muratbayev"), ("Тимирязева", "Тимирязев",
    "Timiryazev"), ("Гоголя", "Гоголь", "Gogol"), ("Пушкина", "Пушкин", "Pushkin"),
    ("Луганского", "Луганский", "Lugansky"),
)  # fmt: skip
# (Russian "пр. …", Kazakh "… даңғылы", English "… Avenue").
_AVENUES = (
    ("Достык", "Достық", "Dostyk"), ("Аль-Фараби", "Әл-Фараби", "Al-Farabi"),
    ("Республики", "Республика", "Respublika"), ("Тауелсиздик", "Тәуелсіздік",
    "Tauelsizdik"), ("Мангилик Ел", "Мәңгілік Ел", "Mangilik El"), ("Туран", "Тұран",
    "Turan"), ("Райымбека", "Райымбек", "Raiymbek"), ("Абылай хана", "Абылай хан",
    "Abylai Khan"),
)  # fmt: skip
# (Russian district "… р-н", Kazakh "… ауданы").
_DISTRICTS = (
    ("Медеуский", "Медеу"), ("Бостандыкский", "Бостандық"), ("Алмалинский", "Алмалы"),
    ("Ауэзовский", "Әуезов"), ("Наурызбайский", "Наурызбай"), ("Сарыаркинский", "Сарыарқа"),
    ("Есильский", "Есіл"), ("Алатауский", "Алатау"), ("Турксибский", "Түрксіб"),
    ("Жетысуский", "Жетісу"),
)  # fmt: skip
_MICRODISTRICTS = (
    "Самал-2", "Орбита-3", "Аксай-4", "Мамыр-1", "Коктем-2", "Жетысу-3", "Таугуль-1",
    "Алмагуль", "Сайран", "Кулагер",
)  # fmt: skip
_EN_STREETS = (
    "Oak Street", "Maple Avenue", "Cedar Lane", "Elm Road", "Pine Street",
    "Lake Shore Drive", "Hillside Avenue", "Park Road", "Church Street", "Station Road",
    "High Street", "Victoria Road", "Kings Road", "Queen Street", "Mill Lane", "River Road",
    "Sunset Boulevard", "Washington Avenue", "Lincoln Street", "Bridge Street",
)  # fmt: skip
_US_CITIES = (
    ("Springfield", "IL", "627"), ("Chicago", "IL", "606"), ("Portland", "OR", "972"),
    ("Austin", "TX", "787"), ("Denver", "CO", "802"), ("Boston", "MA", "021"),
    ("Seattle", "WA", "981"), ("Columbus", "OH", "432"),
)  # fmt: skip
_UK_CITIES = (
    ("London", "SW"), ("Manchester", "M"), ("Leeds", "LS"), ("Bristol", "BS"),
    ("London", "NW"), ("Sheffield", "S"), ("London", "SE"), ("Liverpool", "L"),
)  # fmt: skip

# Organizations: the name without its legal form (Cyrillic; English names separately).
_ORGS = (
    "Каспий Технолоджи", "Алтын Дала", "Береке Строй", "Нур Логистик", "Тенгри Софт",
    "Жетысу Агро", "Кокжиек Трейд", "Сарыарка Энерджи", "Арна Медиа", "Алатау Сервис",
    "Шанырак Девелопмент", "Достар Фуд", "Мерей Финанс", "Аспан Телеком", "Инкар Фарм",
    "Бастау Групп", "Север Логистик", "Восток Строй", "Радуга Плюс", "Меридиан Групп",
)  # fmt: skip
_EN_ORGS = (
    "Bluefield Analytics", "Riverstone Logistics", "Greenway Software",
    "Silverline Consulting", "Brightpath Media", "Oakridge Partners",
    "Harbor Point Trading", "Summit Peak Engineering", "Clearwater Labs", "Redwood Systems",
    "Ironbridge Capital", "Lakeside Foods",
)  # fmt: skip
_BANKS = ("Банк Примерный", "Банк Условный", "Банк Тестовый", "Банк Образцовый")
_EN_BANKS = ("Example Bank", "Sample Trust Bank", "Fictional Savings Bank", "Model Bank")

_POOLS: dict[str, Sequence[Any]] = {
    "ru_male": _RU_MALE,
    "ru_female": _RU_FEMALE,
    "ru_surnames": _RU_SURNAMES,
    "ru_patronymics": _RU_PATRONYMICS,
    "kz_male": _KZ_MALE,
    "kz_female": _KZ_FEMALE,
    "kz_surnames": _KZ_SURNAMES,
    "en_male": _EN_MALE,
    "en_female": _EN_FEMALE,
    "en_surnames": _EN_SURNAMES,
    "cities": _CITIES,
    "streets": _STREETS,
    "avenues": _AVENUES,
    "districts": _DISTRICTS,
    "microdistricts": _MICRODISTRICTS,
    "en_streets": _EN_STREETS,
    "us_cities": _US_CITIES,
    "uk_cities": _UK_CITIES,
    "orgs": _ORGS,
    "en_orgs": _EN_ORGS,
    "banks": _BANKS,
    "en_banks": _EN_BANKS,
}


def pool(name: str, split: Split) -> Sequence[Any]:
    """The half of a pool a split draws from."""
    items = _POOLS[name]
    return items[0::2] if split == "dev" else items[1::2]


# --- Russian declension ------------------------------------------------------------------
# Enough for the pools above: regular first names, -ов/-ев/-ин and -ский surnames,
# -ович/-евич patronymics. A female name ending in a consonant, and a surname ending in
# -ко, do not decline.

_HUSHING = "жшчщц"
_VELAR_HUSHING = "гкхжшчщ"


def _ru_first_name(name: str, female: bool, case: Case) -> str:
    if case == "nom":
        return name
    if female:
        if name.endswith(("ия", "ья")):
            stem = name[:-1]
            soft = {"gen": "и", "dat": "и" if name.endswith("ия") else "е", "acc": "ю"}
            return stem + soft.get(case, "ей")
        if name.endswith("а"):
            stem = name[:-1]
            return (
                stem
                + {
                    "gen": "и" if stem[-1] in _VELAR_HUSHING else "ы",
                    "dat": "е",
                    "acc": "у",
                    "ins": "ей" if stem[-1] in _HUSHING else "ой",
                }[case]
            )
        return name
    if name.endswith(("й", "ь")):
        stem = name[:-1]
        return stem + {"gen": "я", "dat": "ю", "acc": "я", "ins": "ем"}[case]
    ins = "ем" if name[-1] in _HUSHING else "ом"
    return name + {"gen": "а", "dat": "у", "acc": "а", "ins": ins}[case]


def _ru_surname(surname: str, female: bool, case: Case) -> str:
    if surname.endswith("ко"):
        return surname
    if surname.endswith("ский"):
        stem = surname[:-2]
        if female:
            return stem + {"nom": "ая", "acc": "ую"}.get(case, "ой")
        return stem + {"nom": "ий", "gen": "ого", "dat": "ому", "acc": "ого", "ins": "им"}[case]
    if surname.endswith(("ов", "ев", "ёв", "ин", "ын")):
        if female:
            return surname + {"nom": "а", "acc": "у"}.get(case, "ой")
        return surname + {"nom": "", "gen": "а", "dat": "у", "acc": "а", "ins": "ым"}[case]
    if female:
        return surname  # Ким, Пак: a woman's surname ending in a consonant
    return _ru_first_name(surname, False, case)


def _ru_patronymic(patronymic: str, female: bool, case: Case) -> str:
    if female:
        stem = patronymic[:-2] + "н"  # Сергеевич -> Сергеевн(а)
        return stem + {"nom": "а", "gen": "ы", "dat": "е", "acc": "у", "ins": "ой"}[case]
    return patronymic + {"nom": "", "gen": "а", "dat": "у", "acc": "а", "ins": "ем"}[case]


def ru_case(surname: str, name: str, patronymic: str, female: bool, case: Case) -> str:
    """'Фамилия Имя Отчество' in a case: ``ru_case(..., "gen")`` -> 'Сапарова Ержана …'."""
    words = [
        _ru_surname(surname, female, case),
        _ru_first_name(name, female, case),
        _ru_patronymic(patronymic, female, case) if patronymic else "",
    ]
    return " ".join(w for w in words if w)


# --- Kazakh case endings -----------------------------------------------------------------
# The ending goes on the last word of the name and follows vowel harmony (the last vowel;
# a Russian -ев suffix does not count) and the last sound.

_BACK = set("аоұыяё")
_FRONT = set("әөүіеиэ")
_VOWELS = _BACK | _FRONT | set("ую")
_SONORANT = set("жзлруй")
_NASAL = set("мнң")


def _kk_back(word: str) -> bool:
    letters = word.lower()
    if letters.endswith("ев"):
        letters = letters[:-2]
    for char in reversed(letters):
        if char in _BACK:
            return True
        if char in _FRONT:
            return False
    return True


def kk_case(word: str, case: Literal["gen", "dat"]) -> str:
    """A Kazakh word with the genitive (-ның) or dative (-ға) ending."""
    back = _kk_back(word)
    last = word[-1].lower()
    if case == "gen":
        if last in _VOWELS - set("у") or last in _NASAL:
            consonant = "н"
        elif last in _SONORANT:
            consonant = "д"
        else:
            consonant = "т"
        return word + consonant + ("ың" if back else "ің")
    voiced = last in _VOWELS or last in _SONORANT or last in _NASAL
    if voiced:
        return word + ("ға" if back else "ге")
    return word + ("қа" if back else "ке")


# --- People ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    """A person; ``kk`` and ``en`` hold the other spellings of the same name."""

    surname: str
    name: str
    patronymic: str  # male form; "" for none
    female: bool
    birth: dt.date
    kazakh: bool = False
    kk_surname: str = ""
    kk_name: str = ""
    kk_father: str = ""  # Kazakh patronymic: father's name + ұлы / қызы

    @property
    def family(self) -> str:
        """The surname in Russian spelling, in the nominative, for this person's sex."""
        return _ru_surname(self.surname, self.female, "nom")

    # Russian -------------------------------------------------------------------------
    def ru(self, case: Case = "nom") -> str:
        return ru_case(self.surname, self.name, self.patronymic, self.female, case)

    def ru_ns(self, case: Case = "nom") -> str:
        """'Имя Фамилия'."""
        return (
            f"{_ru_first_name(self.name, self.female, case)} "
            f"{_ru_surname(self.surname, self.female, case)}"
        )

    def ru_np(self, case: Case = "nom") -> str:
        """'Имя Отчество', as in a greeting."""
        return (
            f"{_ru_first_name(self.name, self.female, case)} "
            f"{_ru_patronymic(self.patronymic, self.female, case)}"
        )

    def ru_initials(self, case: Case = "nom", before: bool = False, spaced: bool = False) -> str:
        """'Иванов И.И.' or 'И. И. Иванов'."""
        letters = [self.name[0] + "."]
        if self.patronymic:
            letters.append(self.patronymic[0] + ".")
        initials = (" " if spaced else "").join(letters)
        surname = _ru_surname(self.surname, self.female, case)
        return f"{initials} {surname}" if before else f"{surname} {initials}"

    # Kazakh --------------------------------------------------------------------------
    @property
    def _kk_parts(self) -> tuple[str, str, str]:
        if self.kazakh:
            suffix = "қызы" if self.female else "ұлы"
            surname = self.kk_surname + ("а" if self.female else "")
            return surname, self.kk_name, self.kk_father + suffix
        return (
            self.family,
            self.name,
            _ru_patronymic(self.patronymic, self.female, "nom") if self.patronymic else "",
        )

    def kk(self) -> str:
        return " ".join(p for p in self._kk_parts if p)

    def kk_ns(self, case: Literal["nom", "gen", "dat"] = "nom") -> str:
        surname, name, _ = self._kk_parts
        return f"{name} {surname if case == 'nom' else kk_case(surname, case)}"

    def kk_sn(self, case: Literal["nom", "gen", "dat"] = "nom") -> str:
        surname, name, _ = self._kk_parts
        return f"{surname} {name if case == 'nom' else kk_case(name, case)}"

    def kk_np(self) -> str:
        _, name, patronymic = self._kk_parts
        return f"{name} {patronymic}"

    def kk_email_parts(self) -> tuple[str, str]:
        surname, name, _ = self._kk_parts
        return name, surname

    def kk_initials(self) -> str:
        surname, name, patronymic = self._kk_parts
        letters = name[0] + "." + (patronymic[0] + "." if patronymic else "")
        return f"{surname} {letters}"

    # Latin ---------------------------------------------------------------------------
    def latin(self) -> str:
        """'Askar Sarsenbaev': the name as written in English text."""
        return f"{translit(self.name)} {translit(self.family)}"


@dataclass(frozen=True)
class EnPerson:
    first: str
    last: str
    middle: str
    female: bool
    birth: dt.date

    def full(self) -> str:
        return f"{self.first} {self.last}"

    def with_middle(self) -> str:
        return f"{self.first} {self.middle}. {self.last}"

    def initial(self) -> str:
        return f"{self.first[0]}. {self.last}"

    def reversed(self) -> str:
        return f"{self.last}, {self.first}"


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "ә": "a", "ғ": "g", "қ": "k", "ң": "n", "ө": "o", "ұ": "u", "ү": "u",
    "һ": "h", "і": "i",
}  # fmt: skip


def translit(text: str) -> str:
    out = []
    for char in text:
        latin = _TRANSLIT.get(char.lower(), char)
        out.append(latin.capitalize() if char.isupper() else latin)
    return "".join(out)


# --- The writer --------------------------------------------------------------------------


class Value(NamedTuple):
    text: str
    type: str
    who: object = None  # the person a name belongs to


class _Writer:
    def __init__(self) -> None:
        self._parts: list[str] = []
        self._size = 0
        self.gold: list[Span] = []
        # (start, end, person number): who each name belongs to, numbered in order.
        self.people: list[tuple[int, int, int]] = []
        self._numbers: dict[int, int] = {}

    def __call__(self, *pieces: str | Value) -> None:
        for piece in pieces:
            if isinstance(piece, Value):
                span = (self._size, self._size + len(piece.text))
                self.gold.append((*span, piece.type))
                if piece.who is not None:
                    number = self._numbers.setdefault(id(piece.who), len(self._numbers))
                    self.people.append((*span, number))
                text = piece.text
            else:
                text = piece
                if text.startswith(".") and self._parts and self._parts[-1].endswith("."):
                    text = text[1:]  # "… г." or "… Р.А." ends the sentence already
            self._parts.append(text)
            self._size += len(text)

    def line(self, *pieces: str | Value) -> None:
        self(*pieces, "\n")

    @property
    def text(self) -> str:
        return "".join(self._parts)


def P(text: str, who: Person | EnPerson) -> Value:  # a short marker keeps templates readable
    return Value(text, PERSON, who)


# --- Values ------------------------------------------------------------------------------


class _Gen:
    """Random values for one sample."""

    def __init__(self, rng: random.Random, split: Split) -> None:
        self.rng = rng
        self.split = split
        # The people of one sample differ in first name and in surname: "Emily" next to
        # "Emily Morgan" and another Emily is a riddle no reader solves, so it is no test
        # of whose name is whose.
        self._names: set[str] = set()
        self._surnames: set[str] = set()

    def _new(self, name: str, surname: str) -> bool:
        if name in self._names or surname in self._surnames:
            return False
        self._names.add(name)
        self._surnames.add(surname)
        return True

    def pick(self, name: str) -> Any:
        return self.rng.choice(pool(name, self.split))

    def birth(self) -> dt.date:
        start = dt.date(1955, 1, 1).toordinal()
        return dt.date.fromordinal(self.rng.randint(start, dt.date(2004, 12, 31).toordinal()))

    def person(self, kazakh: bool | None = None, female: bool | None = None) -> Person:
        for _ in range(100):
            person = self._person(kazakh, female)
            if self._new(person.name, person.surname):
                return person
        raise RuntimeError("the name pools are too small for distinct people")

    def _person(self, kazakh: bool | None, female: bool | None) -> Person:
        rng = self.rng
        female = rng.random() < 0.5 if female is None else female
        kazakh = rng.random() < 0.6 if kazakh is None else kazakh
        if kazakh:
            kk_surname, surname = self.pick("kz_surnames")
            kk_name, name = self.pick("kz_female" if female else "kz_male")
            kk_father, father = self.pick("kz_male")
            return Person(
                surname, name, father + "ович", female, self.birth(), True,
                kk_surname, kk_name, kk_father,
            )  # fmt: skip
        surname = self.pick("ru_surnames")
        name = self.pick("ru_female" if female else "ru_male")
        patronymic = self.pick("ru_patronymics")
        return Person(surname, name, patronymic, female, self.birth())

    def en_person(self) -> EnPerson:
        for _ in range(100):
            female = self.rng.random() < 0.5
            first = self.pick("en_female" if female else "en_male")
            last = self.pick("en_surnames")
            middle = self.rng.choice("ABCDEFGHJKLMNPRSTW")
            if self._new(first, last):
                return EnPerson(first, last, middle, female, self.birth())
        raise RuntimeError("the name pools are too small for distinct people")

    def digits(self, count: int) -> str:
        return "".join(self.rng.choice("0123456789") for _ in range(count))

    def iin(self, person: Person | EnPerson) -> Value:
        birth = person.birth
        century = 3 if birth.year < 2000 else 5
        sex = century + (1 if person.female else 0)
        while True:
            head = birth.strftime("%y%m%d") + str(sex) + self.digits(4)
            check = kz_check_digit(head)
            if check is not None:
                return Value(head + str(check), KZ_IIN)

    def spaced_iin(self, person: Person | EnPerson) -> Value:
        """An IIN as forms print it: together, 6 and 6, or 4, 4 and 4."""
        digits = self.iin(person).text
        text = self.rng.choice(
            (digits, f"{digits[:6]} {digits[6:]}", f"{digits[:4]} {digits[4:8]} {digits[8:]}")
        )
        return Value(text, KZ_IIN)

    def kz_id_card(self) -> Value:
        return Value("0" + self.digits(8), KZ_ID_CARD)

    def kz_passport(self, spaced: bool = False) -> Value:
        return Value(("N " if spaced else "N") + self.digits(8), KZ_PASSPORT)

    # Russian identifiers -------------------------------------------------------------
    def _region(self) -> str:
        return f"{self.rng.randint(1, 92):02d}"

    def ru_inn(self, person: bool = True) -> Value:
        """A person's 12-digit ИНН, or an organization's 10-digit one."""
        weights_10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        weights_11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        weights_12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)

        def check(head: str, weights: tuple[int, ...]) -> str:
            return str(sum(int(d) * w for d, w in zip(head, weights, strict=True)) % 11 % 10)

        if not person:
            head = self._region() + self.digits(7)
            return Value(head + check(head, weights_10), RU_INN)
        head = self._region() + self.digits(8)
        head += check(head, weights_11)
        return Value(head + check(head, weights_12), RU_INN)

    def snils(self) -> Value:
        head = f"{self.rng.randint(2_000_000, 999_999_999):09d}"
        check = f"{snils_check(head):02d}"
        sep = self.rng.choice(("-", "-", " "))
        return Value(f"{head[:3]}{sep}{head[3:6]}{sep}{head[6:9]} {check}", RU_SNILS)

    def ogrn(self, entrepreneur: bool = False) -> Value:
        year = f"{self.rng.randint(2, 24):02d}"
        if entrepreneur:
            head = "3" + year + self.digits(11)
            return Value(head + str(int(head) % 13 % 10), RU_OGRN)
        head = self.rng.choice("15") + year + self.digits(9)
        return Value(head + str(int(head) % 11 % 10), RU_OGRN)

    def ru_passport(self) -> Value:
        series = self._region() + f"{self.rng.randint(0, 24):02d}"
        number = self.digits(6)
        text = self.rng.choice((
            f"{series} {number}", f"{series[:2]} {series[2:]} {number}",
            f"{series[:2]} {series[2:]} № {number}", f"{series} № {number}",
        ))  # fmt: skip
        return Value(text, RU_PASSPORT)

    def ru_bik(self) -> str:
        """A БИК: not a gold value, the bank's (``BIC`` is off by default)."""
        return "04" + self._region() + self.digits(2) + str(self.rng.randint(100, 999))

    def _keyed(self, head: str, tail: str, bik: str) -> str:
        for key in "0123456789":
            if account_key_valid(head + key + tail, bik):
                return head + key + tail
        raise AssertionError("every account has a key")  # pragma: no cover

    def ru_account(self, bik: str, balance: str = "40817") -> Value:
        number = self._keyed(balance + "810", self.digits(11), bik)
        if self.rng.random() < 0.2:
            number = f"{number[:5]} {number[5:8]} {number[8]} {number[9:13]} {number[13:]}"
        return Value(number, RU_BANK_ACCOUNT)

    def ru_correspondent(self, bik: str) -> str:
        return self._keyed("30101810", "00000000" + bik[6:], bik)

    def kz_plate(self, organization: bool = False) -> Value:
        """Of 2012: "123 ABC 02", an organization's with two letters."""
        letters = "".join(self.rng.choices("ABCDEFHKLMNOPRSTUVXYZ", k=2 if organization else 3))
        sep = self.rng.choice((" ", " ", ""))
        region = self.rng.randint(1, 20)
        return Value(f"{self.digits(3)}{sep}{letters}{sep}{region:02d}", VEHICLE_PLATE)

    def ru_plate(self) -> Value:
        letters = self.rng.choices("АВЕКМНОРСТУХ", k=3)
        region = self.rng.choice(("77", "54", "102", "174"))
        sep = self.rng.choice((" ", ""))
        text = f"{letters[0]}{self.digits(3)}{letters[1]}{letters[2]}{sep}{region}"
        return Value(text, VEHICLE_PLATE)

    def vin(self) -> Value:
        """No check digit: only North America and China have one."""
        maker = self.rng.choice(("XTA", "JT0", "KM0", "WB0", "Z90"))
        middle = "".join(self.rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ123456789", k=8))
        return Value(f"{maker}{middle}{self.digits(6)}", VIN)

    def vehicle_certificate(self) -> Value:
        series = "".join(self.rng.choices("ABCDEFHKLMNPRSTUVXYZ", k=2))
        sep = self.rng.choice(("", "", " ", " № "))
        return Value(f"{series}{sep}{self.digits(8)}", VEHICLE_CERTIFICATE)

    def car(self) -> str:
        make = self.rng.choice(("Toyota Camry", "Hyundai Accent", "Lada Granta", "Kia Sportage"))
        return f"{make}, {self.rng.randint(2005, 2024)}"

    def ru_phone(self) -> Value:
        code = self.rng.choice(("903", "905", "910", "915", "916", "925", "926", "985"))
        a, b, c = self.digits(3), self.digits(2), self.digits(2)
        text = self.rng.choice(
            (f"+7 {code} {a}-{b}-{c}", f"8 ({code}) {a}-{b}-{c}", f"+7 ({code}) {a} {b} {c}")
        )
        return Value(text, PHONE_NUMBER)

    def bin(self) -> Value:
        while True:
            year = self.rng.randint(5, 23)
            head = f"{year:02d}{self.rng.randint(1, 12):02d}4{self.rng.choice('01')}" + (
                "0" + self.digits(4)
            )
            check = kz_check_digit(head)
            if check is not None:
                return Value(head + str(check), KZ_BIN)

    def iban(self) -> Value:
        bank = str(self.rng.randint(995, 999))
        account = (
            self.rng.choice(("KZT", "000", "USD")) + self.digits(10)
            if self.rng.random() < 0.5
            else self.digits(13)
        )
        body = bank + account
        rearranged = body + "KZ00"
        number = int("".join(str(int(char, 36)) for char in rearranged))
        compact = f"KZ{98 - number % 97:02d}{body}"
        if self.rng.random() < 0.4:
            return Value(" ".join(compact[i : i + 4] for i in range(0, 20, 4)), KZ_IBAN)
        return Value(compact, KZ_IBAN)

    def card(self) -> Value:
        head = self.rng.choice("45") + self.digits(14)
        total = 0
        for index, char in enumerate(reversed(head)):
            value = int(char)
            if index % 2 == 0:
                value *= 2
                value -= 9 if value > 9 else 0
            total += value
        number = head + str((10 - total % 10) % 10)
        sep = self.rng.choice((" ", "-", " "))
        return Value(sep.join(number[i : i + 4] for i in range(0, 16, 4)), PAYMENT_CARD)

    def kz_phone(self) -> Value:
        rng = self.rng
        prefix = rng.choice(("700", "701", "702", "705", "707", "708", "747", "771", "775",
                             "776", "777", "778", "727"))  # fmt: skip
        a, b, c = self.digits(3), self.digits(2), self.digits(2)
        if prefix == "727":  # Almaty landlines: allocated ranges start with 2 or 3
            a = rng.choice("23") + a[1:]
        formats = (
            f"+7 {prefix} {a} {b} {c}",
            f"8 ({prefix}) {a}-{b}-{c}",
            f"+7{prefix}{a}{b}{c}",
            f"8 {prefix} {a} {b} {c}",
            f"+7 ({prefix}) {a}-{b}-{c}",
            f"8{prefix}{a}{b}{c}",
        )
        return Value(rng.choice(formats), PHONE_NUMBER)

    def en_phone(self) -> Value:
        rng = self.rng
        if rng.random() < 0.5:
            area = rng.choice(("312", "415", "617", "206", "512", "303"))
            tail = f"01{self.digits(2)}"
            text = rng.choice((f"+1 ({area}) 555-{tail}", f"({area}) 555-{tail}",
                               f"+1 {area} 555 {tail}"))  # fmt: skip
        else:
            tail = f"0{self.digits(3)}"
            text = rng.choice((f"+44 20 7946 {tail}", f"020 7946 {tail}"))
        return Value(text, PHONE_NUMBER)

    def email(self, first: str, last: str) -> Value:
        rng = self.rng
        first, last = translit(first).lower(), translit(last).lower()
        local = rng.choice((f"{first}.{last}", f"{first[0]}.{last}", f"{last}{rng.randint(1, 99)}",
                            f"{first}_{last}", f"{last}.{first[0]}"))  # fmt: skip
        domain = rng.choice(("example.kz", "example.com", "mail.example.kz", "example.org"))
        return Value(f"{local}@{domain}", EMAIL_ADDRESS)

    def ip(self) -> Value:
        rng = self.rng
        n = rng.randint
        text = rng.choice((
            f"192.0.2.{n(1, 254)}", f"198.51.100.{n(1, 254)}", f"203.0.113.{n(1, 254)}",
            f"10.{n(0, 255)}.{n(0, 255)}.{n(1, 254)}", f"192.168.{n(0, 255)}.{n(1, 254)}",
            f"2001:db8:{n(0, 0xFFFF):x}::{n(1, 0xFFFF):x}",
        ))  # fmt: skip
        return Value(text, IP_ADDRESS)

    def contract_date(self) -> dt.date:
        start = dt.date(2023, 1, 1).toordinal()
        return dt.date.fromordinal(self.rng.randint(start, dt.date(2026, 6, 30).toordinal()))

    # Addresses ---------------------------------------------------------------------
    def ru_address(self) -> Value:
        rng = self.rng
        city = self.pick("cities")[0]
        parts = []
        if rng.random() < 0.3:
            parts.append(f"0{rng.randint(10, 99)}0{rng.randint(0, 9)}0")
        parts.append(f"г. {city}")
        if rng.random() < 0.3:
            parts.append(f"{self.pick('districts')[0]} р-н")
        roll = rng.random()
        if roll < 0.55:
            parts.append(f"ул. {self.pick('streets')[0]}")
        elif roll < 0.8:
            parts.append(f"пр. {self.pick('avenues')[0]}")
        else:
            parts.append(f"мкр. {self.pick('microdistricts')}")
        house = str(rng.randint(1, 180)) + rng.choice(("", "", "", "А", "/2"))
        parts.append(rng.choice((f"д. {house}", house)))
        if rng.random() < 0.7:
            parts.append(rng.choice((f"кв. {rng.randint(1, 240)}", f"офис {rng.randint(1, 900)}")))
        return Value(", ".join(parts), ADDRESS)

    def kk_address(self) -> Value:
        rng = self.rng
        city = self.pick("cities")[1]
        parts = [rng.choice((f"{city} қ.", f"{city} қаласы"))]
        if rng.random() < 0.4:
            parts.append(f"{self.pick('districts')[1]} ауданы")
        if rng.random() < 0.65:
            parts.append(f"{self.pick('streets')[1]} көшесі")
        else:
            parts.append(f"{self.pick('avenues')[1]} даңғылы")
        house = rng.randint(1, 180)
        parts.append(rng.choice((f"{house}-үй", f"{house} үй", str(house))))
        if rng.random() < 0.6:
            flat = rng.randint(1, 240)
            parts.append(rng.choice((f"{flat}-пәтер", f"{flat} пәтер")))
        return Value(", ".join(parts), ADDRESS)

    def en_address(self) -> Value:
        rng = self.rng
        number = rng.randint(1, 1999)
        street = self.pick("en_streets")
        roll = rng.random()
        if roll < 0.4:
            city, state, zip3 = self.pick("us_cities")
            unit = f"Apt {rng.randint(1, 30)}{rng.choice('ABCD')}, " if rng.random() < 0.3 else ""
            text = f"{unit}{number} {street}, {city}, {state} {zip3}{self.digits(2)}"
        elif roll < 0.75:
            city, area = self.pick("uk_cities")
            flat = f"Flat {rng.randint(1, 12)}, " if rng.random() < 0.4 else ""
            letters = "".join(rng.choice("ABDEFGHJLNPQRSTUWXYZ") for _ in range(2))
            postcode = f"{area}{rng.randint(1, 19)} {rng.randint(1, 9)}{letters}"
            text = f"{flat}{rng.randint(1, 199)} {street}, {city} {postcode}"
        else:
            city = self.pick("cities")[2]
            name = self.pick("streets")[2]
            kind = "Street"
            if rng.random() < 0.4:
                name, kind = self.pick("avenues")[2], "Avenue"
            text = f"{rng.randint(1, 180)} {name} {kind}, {city} 0{self.digits(5)}, Kazakhstan"
        return Value(text, ADDRESS)

    # Organizations -----------------------------------------------------------------
    def ru_org(self) -> Value:
        form = self.rng.choice(("ТОО", "ТОО", "АО", "ООО"))
        return Value(f"{form} «{self.pick('orgs')}»", ORGANIZATION)

    def kk_org(self) -> Value:
        form = self.rng.choice(("ЖШС", "ЖШС", "АҚ"))
        return Value(f"«{self.pick('orgs')}» {form}", ORGANIZATION)

    def en_org(self) -> Value:
        form = self.rng.choice(("LLP", "Ltd", "Inc.", "LLC"))
        return Value(f"{self.pick('en_orgs')} {form}", ORGANIZATION)

    def ru_bank(self) -> Value:
        return Value(f"АО «{self.pick('banks')}»", ORGANIZATION)

    def kk_bank(self) -> Value:
        return Value(f"«{self.pick('banks')}» АҚ", ORGANIZATION)

    def en_bank(self) -> Value:
        return Value(f"{self.pick('en_banks')} Ltd", ORGANIZATION)


# --- Dates -------------------------------------------------------------------------------

_RU_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря")  # fmt: skip
_KK_MONTHS = ("қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым", "шілде", "тамыз",
              "қыркүйек", "қазан", "қараша", "желтоқсан")  # fmt: skip
_EN_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December")  # fmt: skip


def _ru_date_parts(day: dt.date, rng: random.Random) -> tuple[str, str]:
    """The date and what follows it: "15 июля 1997" + " г." (not part of the date)."""
    if rng.random() < 0.6:
        return day.strftime("%d.%m.%Y"), ""
    return f"{day.day} {_RU_MONTHS[day.month - 1]} {day.year}", " г."


def _ru_date(day: dt.date, rng: random.Random) -> str:
    return "".join(_ru_date_parts(day, rng))


def _ru_dob(day: dt.date, rng: random.Random) -> tuple[Value, str]:
    date, suffix = _ru_date_parts(day, rng)
    return _dob(date), suffix


def _kk_date(day: dt.date, rng: random.Random) -> str:
    if rng.random() < 0.5:
        return day.strftime("%d.%m.%Y")
    return f"{day.year} жылғы {day.day} {_KK_MONTHS[day.month - 1]}"


def _en_date(day: dt.date, rng: random.Random) -> str:
    month = _EN_MONTHS[day.month - 1]
    return rng.choice((f"{day.day} {month} {day.year}", f"{month} {day.day}, {day.year}",
                       day.strftime("%Y-%m-%d")))  # fmt: skip


def _dob(text: str) -> Value:
    return Value(text, DATE_OF_BIRTH)


# --- Templates ---------------------------------------------------------------------------

Template = Callable[[_Writer, _Gen], None]


def _ru_contract(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    org, bank = g.ru_org(), g.ru_bank()
    director, contractor = g.person(), g.person()
    city = g.pick("cities")[0]
    signed = g.contract_date()
    w.line(f"ДОГОВОР ОКАЗАНИЯ УСЛУГ № {rng.randint(1, 300)}/{signed.year}")
    w.line(f"г. {city}, {_ru_date(signed, rng)}")
    w.line()
    position = rng.choice(("директора", "генерального директора", "председателя правления"))
    acting = "действующей" if director.female else "действующего"
    citizen = "гражданка" if contractor.female else "гражданин"
    living = "проживающая" if contractor.female else "проживающий"
    named = "именуемая" if contractor.female else "именуемый"
    w.line(
        org, ", БИН ", g.bin(), f", в лице {position} ", P(director.ru("gen"), director),
        f", {acting} на основании Устава, именуемое в дальнейшем «Заказчик», и {citizen} ",
        P(contractor.ru(), contractor), ", ИИН ", g.iin(contractor), f", {living} по адресу: ",
        g.ru_address(), f", {named} в дальнейшем «Исполнитель», заключили настоящий договор.",
    )  # fmt: skip
    w.line()
    service = rng.choice(("бухгалтерскому сопровождению", "разработке программного обеспечения",
                          "переводу документации", "юридическому консультированию"))  # fmt: skip
    w.line("1. Предмет договора")
    w.line(f"1.1. Исполнитель обязуется оказать услуги по {service}.")
    w.line(f"1.2. Стоимость услуг составляет {rng.randint(50, 900)} 000 тенге, срок — "
           f"{rng.randint(10, 60)} рабочих дней.")  # fmt: skip
    w.line()
    w.line("2. Реквизиты сторон")
    w.line("Заказчик: ", org, ", адрес: ", g.ru_address(), ", ИИК ", g.iban(), " в ", bank, ".")
    w.line(
        "Исполнитель: ", P(contractor.ru(), contractor), ", тел. ", g.kz_phone(), ", e-mail: ",
        g.email(contractor.name, contractor.family), ", ИИК ", g.iban(), ".",
    )  # fmt: skip
    w.line()
    w.line("Заказчик ____________ ", P(director.ru_initials(), director))
    w.line(
        "Исполнитель ____________ ",
        P(contractor.ru_initials(before=rng.random() < 0.5), contractor),
    )


def _ru_form(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    org, director, applicant = g.ru_org(), g.person(), g.person()
    w.line("Директору ", org)
    w.line(P(director.ru_initials("dat", before=rng.random() < 0.5), director))
    w.line("от ", P(applicant.ru("gen"), applicant))
    w.line()
    w.line("ЗАЯВЛЕНИЕ")
    action = rng.choice(("предоставить мне ежегодный оплачиваемый отпуск",
                         "перечислять заработную плату на указанную карту",
                         "принять меня на должность менеджера по продажам"))  # fmt: skip
    start = g.contract_date()
    w.line(f"Прошу {action} с ", _ru_date(start, rng), ".")
    w.line()
    w.line("Сведения о заявителе:")
    w.line("ФИО: ", P(applicant.ru(), applicant))
    w.line("Дата рождения: ", *_ru_dob(applicant.birth, rng))
    w.line("ИИН: ", g.iin(applicant))
    w.line("Адрес регистрации: ", g.ru_address())
    w.line("Контактный телефон: ", g.kz_phone())
    w.line("Электронная почта: ", g.email(applicant.name, applicant.family))
    if rng.random() < 0.5:
        w.line("Номер карты: ", g.card())
    w.line()
    w.line(f"{_ru_date(start, rng)}  ____________ / ", P(applicant.ru_initials(), applicant), " /")


def _ru_cv(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person, referee = g.person(), g.person()
    w.line("РЕЗЮМЕ")
    w.line(P(person.ru() if rng.random() < 0.5 else person.ru_ns(), person))
    w.line("Дата рождения: ", *_ru_dob(person.birth, rng))
    w.line("Телефон: ", g.kz_phone(), " · E-mail: ", g.email(person.name, person.family))
    w.line("Адрес: ", g.ru_address())
    w.line()
    w.line("Опыт работы")
    year = rng.randint(2010, 2018)
    w.line(f"{year}–{year + 3}  ", g.ru_org(), ", бухгалтер")
    w.line(f"{year + 3}–н.в.  ", g.ru_org(), ", главный бухгалтер")
    w.line()
    w.line("Рекомендации")
    w.line(P(referee.ru_ns(), referee), ", руководитель отдела, тел. ", g.kz_phone())


def _ru_letter(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    boss, sender, employee, admin = g.person(), g.person(), g.person(), g.person()
    w.line("Служебная записка")
    w.line()
    w.line("Кому: начальнику отдела ИТ ", P(boss.ru_initials("dat"), boss))
    w.line("От: ", P(sender.ru_initials("gen", before=True, spaced=rng.random() < 0.5), sender))
    w.line()
    dear = "Уважаемая" if boss.female else "Уважаемый"
    w.line(f"{dear} ", P(boss.ru_np(), boss), "!")
    when = g.contract_date()
    w.line(
        f"{_ru_date(when, rng)} с IP-адреса ", g.ip(), " выполнен вход в учётную запись "
        "сотрудника ", P(employee.ru_ns("gen"), employee),
        ". Прошу заблокировать доступ и связаться с ",
        P(admin.ru_ns("ins"), admin), " по телефону ", g.kz_phone(), " или по почте ",
        g.email(admin.name, admin.family), ". Копию направить ",
        P(employee.ru_initials("dat"), employee), ".",
    )  # fmt: skip
    w.line()
    w.line("С уважением,")
    w.line(P(sender.ru_ns(), sender))


def _kk_contract(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    org, bank = g.kk_org(), g.kk_bank()
    director, contractor = g.person(kazakh=True), g.person(kazakh=rng.random() < 0.8)
    city = g.pick("cities")[1]
    signed = g.contract_date()
    w.line(f"ҚЫЗМЕТ КӨРСЕТУ ШАРТЫ № {rng.randint(1, 300)}")
    w.line(f"{city} қ., {_kk_date(signed, rng)}")
    w.line()
    w.line(
        org, ", БСН ", g.bin(), ", Жарғы негізінде әрекет ететін директор ",
        P(director.kk(), director),
        " атынан, бұдан әрі «Тапсырыс беруші», және ", P(contractor.kk(), contractor), ", ЖСН ",
        g.iin(contractor), ", мекенжайы: ", g.kk_address(),
        ", бұдан әрі «Орындаушы», осы шартты жасасты.",
    )  # fmt: skip
    w.line()
    service = rng.choice(("бухгалтерлік қызмет", "бағдарламалық қамтамасыз ету әзірлеу",
                          "құжаттарды аудару", "заң кеңесі"))  # fmt: skip
    w.line("1. Шарттың мәні")
    w.line(f"1.1. Орындаушы {service} бойынша қызмет көрсетуге міндеттенеді.")
    w.line(f"1.2. Қызмет құны {rng.randint(50, 900)} 000 теңге.")
    w.line("1.3. Төлем ", P(contractor.kk_ns("gen"), contractor), " шотына аударылады.")
    w.line()
    w.line("2. Тараптардың деректемелері")
    w.line("Тапсырыс беруші: ", org, ", мекенжайы: ", g.kk_address(), ", ЖСК ", g.iban(),
           ", ", bank, ".")  # fmt: skip
    w.line("Орындаушы: ", P(contractor.kk(), contractor), ", тел.: ", g.kz_phone(), ", эл. пошта: ",
           g.email(*contractor.kk_email_parts()), ", ЖСК ", g.iban(), ".")  # fmt: skip
    w.line()
    w.line(P(director.kk_initials(), director), " ____________      ",
           P(contractor.kk_initials(), contractor), " ____________")  # fmt: skip


def _kk_form(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    org, director, applicant = g.kk_org(), g.person(kazakh=True), g.person(kazakh=True)
    w.line(org, " директоры")
    w.line(P(director.kk_ns("dat"), director))
    w.line()
    w.line("ӨТІНІШ")
    start = g.contract_date()
    w.line(f"{start:%d.%m.%Y} бастап маған кезекті еңбек демалысын беруіңізді сұраймын.")
    w.line()
    w.line("Өтініш беруші туралы мәліметтер:")
    w.line("Тегі, аты, әкесінің аты: ", P(applicant.kk(), applicant))
    w.line("Туған күні: ", _dob(_kk_date(applicant.birth, rng)))
    w.line("ЖСН: ", g.iin(applicant))
    w.line("Тіркелген мекенжайы: ", g.kk_address())
    w.line("Байланыс телефоны: ", g.kz_phone())
    w.line("Электрондық пошта: ", g.email(*applicant.kk_email_parts()))
    w.line()
    w.line(f"{_kk_date(start, rng)}  ____________ ", P(applicant.kk_initials(), applicant))


def _kk_cv(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person, referee = g.person(kazakh=True), g.person(kazakh=rng.random() < 0.7)
    w.line("ТҮЙІНДЕМЕ")
    w.line("Аты-жөні: ", P(person.kk(), person))
    w.line("Туған күні: ", _dob(_kk_date(person.birth, rng)))
    w.line("Мекенжайы: ", g.kk_address())
    w.line("Телефон: ", g.kz_phone(), ", эл. пошта: ",
           g.email(*person.kk_email_parts()))  # fmt: skip
    w.line()
    w.line("Жұмыс тәжірибесі")
    year = rng.randint(2010, 2018)
    w.line(f"{year}–{year + 3} — ", g.kk_org(), ", есепші")
    w.line(f"{year + 3}–қазір — ", g.kk_org(), ", бас есепші")
    w.line()
    w.line("Ұсынымдар")
    w.line(P(referee.kk_ns(), referee), ", бөлім басшысы, тел. ", g.kz_phone())


def _kk_letter(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    boss, employee, admin, sender = (g.person(kazakh=True) for _ in range(4))
    w.line("Қызметтік хат")
    w.line()
    w.line("Құрметті ", P(boss.kk_np(), boss), "!")
    when = g.contract_date()
    w.line(
        f"{_kk_date(when, rng)} күні ", g.ip(), " IP-мекенжайынан ",
        P(employee.kk_ns("gen"), employee),
        " есептік жазбасына кіру тіркелді. Қолжетімділікті бұғаттап, ақпаратты ",
        P(admin.kk_sn("dat"), admin), " жіберуіңізді сұраймын. Байланыс: ", g.kz_phone(), ", ",
        g.email(*admin.kk_email_parts()), ".",
    )  # fmt: skip
    w.line()
    w.line("Құрметпен,")
    w.line(P(sender.kk_ns(), sender))


def _en_contract(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    org, bank = g.en_org(), g.en_bank()
    director, contractor = g.en_person(), g.en_person()
    signed = g.contract_date()
    w.line(f"SERVICES AGREEMENT No. {rng.randint(1, 300)}")
    w.line(f"Dated {_en_date(signed, rng)}")
    w.line()
    w.line(
        "This Agreement is made between ", org, ", represented by its Director ",
        P(director.full(), director), " (the \"Client\"), and ", P(contractor.full(), contractor),
        ", residing at ", g.en_address(), " (the \"Contractor\").",
    )  # fmt: skip
    service = rng.choice(("software development", "translation", "bookkeeping", "design"))
    w.line(f"1. Services. The Contractor shall provide {service} services.")
    w.line(f"2. Fees. The Client shall pay USD {rng.randint(2, 40)},000 within 10 business days.")
    w.line(
        "3. Notices. Notices to the Contractor shall be sent to ",
        g.email(contractor.first, contractor.last), " or by phone to ", g.en_phone(), ".",
    )  # fmt: skip
    w.line("4. Payment details of the Contractor: IBAN ", g.iban(), ", ", bank, ".")
    w.line()
    w.line(
        "Signed: ",
        P(director.full(), director),
        ", Director        ",
        P(contractor.initial(), contractor),
    )


def _en_form(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person, contact = g.en_person(), g.en_person()
    w.line("Employee Information Form")
    w.line("Full name: ", P(person.with_middle() if rng.random() < 0.5 else person.full(), person))
    w.line("Date of birth: ", _dob(_en_date(person.birth, rng)))
    w.line("Home address: ", g.en_address())
    w.line("Mobile: ", g.en_phone())
    w.line("Personal email: ", g.email(person.first, person.last))
    relation = rng.choice(("spouse", "sister", "brother", "parent", "friend"))
    w.line("Emergency contact: ", P(contact.full(), contact), f", {relation}, ", g.en_phone())
    if rng.random() < 0.5:
        w.line("Payroll card: ", g.card())
    w.line(f"Start date: {_en_date(g.contract_date(), rng)}")


def _en_cv(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person, referee = g.en_person(), g.en_person()
    w.line(P(person.full(), person))
    w.line(g.en_address(), " · ", g.en_phone(), " · ", g.email(person.first, person.last))
    if rng.random() < 0.5:
        w.line("Date of birth: ", _dob(_en_date(person.birth, rng)))
    w.line()
    w.line("Experience")
    year = rng.randint(2010, 2018)
    w.line(f"{year}–{year + 4}  Analyst, ", g.en_org())
    w.line(f"{year + 4}–present  Senior Analyst, ", g.en_org())
    w.line()
    w.line("References")
    w.line(
        P(referee.reversed(), referee), ", Head of Finance, ", g.email(referee.first, referee.last)
    )


def _en_letter(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    reader, employee, admin, sender = (g.en_person() for _ in range(4))
    w.line("Subject: Suspicious sign-in to the account of ", P(employee.full(), employee))
    w.line()
    w.line("Hi ", P(reader.first, reader), ",")
    w.line()
    w.line(
        f"On {_en_date(g.contract_date(), rng)} our VPN logged a sign-in to ",
        P(employee.full(), employee), "'s account from ", g.ip(),
        ", followed by a second attempt from ",
        g.ip(), ". Please reset the password and call ", P(admin.initial(), admin), " at ",
        g.en_phone(), " today.",
    )  # fmt: skip
    w.line()
    w.line("Best regards,")
    w.line(P(sender.full(), sender))
    w.line("IT Security, ", g.en_org())


def _mixed_contract(w: _Writer, g: _Gen) -> None:
    """A bilingual contract: the same parties in Kazakh and in Russian."""
    rng = g.rng
    name = g.pick("orgs")
    kk_org = Value(f"«{name}» ЖШС", ORGANIZATION)
    ru_org = Value(f"ТОО «{name}»", ORGANIZATION)
    director, contractor = g.person(kazakh=True), g.person(kazakh=True)
    bin_, iin = g.bin(), g.iin(contractor)
    w.line(f"ҚЫЗМЕТ КӨРСЕТУ ШАРТЫ / ДОГОВОР ОКАЗАНИЯ УСЛУГ № {rng.randint(1, 300)}")
    w.line()
    w.line(
        kk_org, ", БСН ", bin_, ", директор ", P(director.kk(), director), " атынан, және ",
        P(contractor.kk(), contractor), ", ЖСН ", iin, ", осы шартты жасасты.",
    )  # fmt: skip
    w.line(
        ru_org, ", БИН ", bin_, ", в лице директора ", P(director.ru("gen"), director), ", и ",
        P(contractor.ru(), contractor), ", ИИН ", iin, ", заключили настоящий договор.",
    )  # fmt: skip
    w.line()
    w.line("Мекенжайы / Адрес: ", g.kk_address() if rng.random() < 0.5 else g.ru_address())
    w.line("Тел.: ", g.kz_phone(), ", e-mail: ", g.email(contractor.name, contractor.family))
    w.line("ЖСК / ИИК: ", g.iban())
    w.line()
    w.line(P(director.kk_initials(), director), " ____________   ",
           P(contractor.ru_initials(), contractor), " ____________")  # fmt: skip


def _mixed_form(w: _Writer, g: _Gen) -> None:
    """A Russian form with English fields: the name in Cyrillic and in Latin letters."""
    rng = g.rng
    person = g.person(kazakh=rng.random() < 0.7)
    w.line("АНКЕТА / APPLICATION FORM")
    w.line("ФИО: ", P(person.ru(), person))
    w.line("Full name (as in passport): ", P(person.latin(), person))
    birth = person.birth.strftime("%d.%m.%Y")
    w.line("Дата рождения / Date of birth: ", _dob(birth))
    w.line("ИИН / IIN: ", g.iin(person))
    w.line("Адрес / Address: ", g.en_address() if rng.random() < 0.4 else g.ru_address())
    w.line("Телефон / Phone: ", g.kz_phone())
    w.line("E-mail: ", g.email(person.name, person.family))


def _mixed_cv(w: _Writer, g: _Gen) -> None:
    """A Kazakh CV with Russian and English parts."""
    rng = g.rng
    person, referee = g.person(kazakh=True), g.en_person()
    w.line("ТҮЙІНДЕМЕ / РЕЗЮМЕ / CV")
    w.line("Аты-жөні: ", P(person.kk(), person))
    w.line("Name: ", P(person.latin(), person))
    w.line("Туған күні: ", _dob(_kk_date(person.birth, rng)))
    w.line("Телефон: ", g.kz_phone(), ", e-mail: ", g.email(person.name, person.family))
    w.line()
    w.line("Опыт работы / Experience")
    year = rng.randint(2012, 2019)
    w.line(f"{year}–{year + 3}: ", g.ru_org(), ", аналитик")
    w.line(f"{year + 3}–present: ", g.en_org(), ", Senior Analyst")
    w.line()
    w.line("References: ", P(referee.full(), referee), ", ", g.email(referee.first, referee.last))


def _mixed_letter(w: _Writer, g: _Gen) -> None:
    """An English e-mail quoting a Russian message, with a Kazakh greeting."""
    rng = g.rng
    reader, sender = g.en_person(), g.en_person()
    client, manager = g.person(), g.person(kazakh=True)
    w.line("Subject: Contract with ", g.ru_org())
    w.line()
    w.line("Dear ", P(reader.full(), reader), ",")
    w.line()
    w.line("Please find attached the contract signed by ", P(client.latin(), client), " (",
           P(client.ru(), client), "), IIN ", g.iin(client), ".")  # fmt: skip
    w.line("The client wrote:")
    w.line(
        "«Сәлеметсіз бе! Прошу связаться с ", P(manager.ru_ns("ins"), manager), " по телефону ",
        g.kz_phone(), ", ал құжаттарды ", P(manager.kk_sn("dat"), manager), " жіберіңіз.»",
    )  # fmt: skip
    w.line()
    w.line("Kind regards,")
    w.line(P(sender.full(), sender), ", ", g.en_phone() if rng.random() < 0.5 else g.kz_phone())


def _ru_ids(w: _Writer, g: _Gen) -> None:
    """A personnel form: of Russia (passport, ИНН, СНИЛС, bank details) or of Kazakhstan
    (ID card, passport, IIN)."""
    rng = g.rng
    if rng.random() < 0.6:
        _ru_ids_russia(w, g)
        return
    person, org = g.person(kazakh=rng.random() < 0.8), g.ru_org()
    w.line("АНКЕТА РАБОТНИКА")
    w.line("ФИО: ", P(person.ru(), person))
    w.line("Дата рождения: ", *_ru_dob(person.birth, rng))
    w.line("ИИН: ", g.spaced_iin(person))
    issued = g.contract_date().replace(year=rng.randint(2012, 2022))
    w.line("Удостоверение личности № ", g.kz_id_card(), f", выдано МВД РК {issued:%d.%m.%Y}")
    if rng.random() < 0.6:
        w.line("Паспорт: ", g.kz_passport(spaced=rng.random() < 0.2))
    w.line("Адрес проживания: ", g.ru_address())
    w.line("Телефон: ", g.kz_phone(), ", e-mail: ", g.email(person.name, person.family))
    w.line("Работодатель: ", org, ", БИН ", g.bin())
    w.line("ИИК для зарплаты: ", g.iban())


def _ru_ids_russia(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person = g.person(kazakh=False)
    org = Value(f"{rng.choice(('ООО', 'ООО', 'АО'))} «{g.pick('orgs')}»", ORGANIZATION)
    w.line("АНКЕТА РАБОТНИКА")
    w.line("Фамилия, имя, отчество: ", P(person.ru(), person))
    w.line("Дата рождения: ", *_ru_dob(person.birth, rng))
    issued = g.contract_date().replace(year=rng.randint(2012, 2022))
    if rng.random() < 0.5:
        w.line("Паспорт: ", g.ru_passport(), f", дата выдачи {issued:%d.%m.%Y}")
    else:
        passport = g.ru_passport()
        series, _, number = passport.text.rpartition(" ")
        series = series.removesuffix(" №")
        w.line("Паспорт гражданина РФ: серия ", Value(f"{series} номер {number}", RU_PASSPORT),
               f", выдан {issued:%d.%m.%Y}")  # fmt: skip
    w.line("ИНН: ", g.ru_inn())
    w.line("СНИЛС: ", g.snils())
    w.line("Телефон: ", g.ru_phone(), ", e-mail: ", g.email(person.name, person.family))
    if rng.random() < 0.4:
        w.line("Зарегистрирован как ИП, ОГРНИП ", g.ogrn(entrepreneur=True))
    w.line("Работодатель: ", org, ", ИНН ", g.ru_inn(person=False), ", ОГРН ", g.ogrn())
    bik = g.ru_bik()
    balance = rng.choice(("40817", "40817", "40820"))
    w.line("Реквизиты для перечисления заработной платы:")
    w.line("р/с ", g.ru_account(bik, balance), ", БИК ", bik, ", к/с ", g.ru_correspondent(bik))


def _kk_ids(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    person, org = g.person(kazakh=True), g.kk_org()
    w.line("ҚЫЗМЕТКЕР САУАЛНАМАСЫ")
    w.line("Тегі, аты, әкесінің аты: ", P(person.kk(), person))
    w.line("Туған күні: ", _dob(_kk_date(person.birth, rng)))
    w.line("ЖСН: ", g.spaced_iin(person))
    issued = g.contract_date().replace(year=rng.randint(2012, 2022))
    w.line("Жеке куәлік № ", g.kz_id_card(), f", берген ҚР ІІМ, {issued:%d.%m.%Y}")
    if rng.random() < 0.6:
        w.line("Төлқұжат: ", g.kz_passport(spaced=rng.random() < 0.2))
    w.line("Мекенжайы: ", g.kk_address())
    w.line("Телефон: ", g.kz_phone(), ", эл. пошта: ", g.email(*person.kk_email_parts()))
    w.line("Жұмыс беруші: ", org, ", БСН ", g.bin())
    w.line("Жалақы шоты (ЖСК): ", g.iban())


def _en_ids(w: _Writer, g: _Gen) -> None:
    """An employee data sheet in English for a citizen of Kazakhstan or of Russia."""
    rng = g.rng
    person = g.person(kazakh=rng.random() < 0.6)
    w.line("EMPLOYEE DATA SHEET")
    w.line("Full name: ", P(person.latin(), person))
    w.line("Date of birth: ", _dob(_en_date(person.birth, rng)))
    if person.kazakh:
        w.line("Passport No.: ", g.kz_passport())
        w.line("ID card No.: ", g.kz_id_card())
        w.line("IIN: ", g.spaced_iin(person))
        w.line("Mobile: ", g.kz_phone())
    else:
        w.line("Passport: ", g.ru_passport())
        w.line("INN: ", g.ru_inn())
        w.line("SNILS: ", g.snils())
        w.line("Mobile: ", g.ru_phone())
    w.line("Email: ", g.email(person.name, person.family))
    w.line("Employer: ", g.en_org())


def _mixed_ids(w: _Writer, g: _Gen) -> None:
    """A bilingual form, Russian and English labels."""
    rng = g.rng
    person = g.person(kazakh=False)
    w.line("АНКЕТА / APPLICATION FORM")
    w.line("ФИО / Full name: ", P(person.ru(), person), " / ", P(person.latin(), person))
    w.line("Дата рождения / Date of birth: ", _dob(person.birth.strftime("%d.%m.%Y")))
    w.line("Паспорт / Passport: ", g.ru_passport())
    w.line("ИНН / INN: ", g.ru_inn())
    w.line("СНИЛС / SNILS: ", g.snils())
    w.line("Телефон / Phone: ", g.ru_phone())
    if rng.random() < 0.5:
        bik = g.ru_bik()
        w.line("Счёт / Account: ", g.ru_account(bik), ", БИК / BIC: ", bik)


# --- Vehicles (ADR 0038) -------------------------------------------------------------------


def _ru_vehicle(w: _Writer, g: _Gen) -> None:
    """The sale of a car, or a power of attorney for one of an organization."""
    rng = g.rng
    seller, buyer = g.person(), g.person()
    if rng.random() < 0.35:
        w.line("ДОВЕРЕННОСТЬ")
        w.line(
            g.ru_org(), " доверяет ", P(seller.ru("dat"), seller), ", ИИН ", g.iin(seller),
            f", управлять автомобилем {g.car()} года выпуска, белого цвета, ",
            rng.choice(("госномер ", "гос. номер ", "")), g.kz_plate(organization=True), ".",
        )  # fmt: skip
        w.line("СРТС: ", g.vehicle_certificate(), ", выдано 12.05.2021.")
        return
    russian = rng.random() < 0.25
    w.line("ДОГОВОР КУПЛИ-ПРОДАЖИ АВТОМОБИЛЯ")
    w.line("Продавец: ", P(seller.ru(), seller), ", ИИН ", g.iin(seller))
    w.line("Покупатель: ", P(buyer.ru(), buyer), ", тел. ", g.kz_phone())
    plate = g.ru_plate() if russian else g.kz_plate()
    w.line(f"Марка, модель: {g.car()} г.в.")
    w.line(rng.choice(("Государственный номер: ", "Госномер: ", "ГРНЗ: ")), plate)
    w.line(rng.choice(("VIN: ", "VIN-код: ", "Номер кузова (VIN): ")), g.vin())
    if russian:
        series = "".join(rng.choices("АВЕКМНОРСТУХ", k=2))
        w.line("ПТС: ", Value(f"78 {series} {g.digits(6)}", VEHICLE_CERTIFICATE))
    else:
        w.line(
            rng.choice(("Техпаспорт серия ", "Техпаспорт № ", "Свидетельство о регистрации ТС ")),
            g.vehicle_certificate(), f" от {_ru_date(g.contract_date(), rng)}",
        )  # fmt: skip
    w.line(f"Цена автомобиля: {rng.randint(20, 90)}00000 тенге, пробег {rng.randint(20, 200)} KM.")


def _kk_vehicle(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    seller, buyer = g.person(kazakh=True), g.person(kazakh=True)
    w.line("КӨЛІК ҚҰРАЛЫН САТЫП АЛУ-САТУ ШАРТЫ")
    w.line("Сатушы: ", P(seller.kk(), seller), ", ЖСН ", g.iin(seller))
    w.line("Сатып алушы: ", P(buyer.kk(), buyer), ", тел. ", g.kz_phone())
    w.line(f"Көліктің маркасы: {g.car()} жылы шығарылған")
    w.line(rng.choice(("Мемлекеттік нөмірі: ", "Көліктің нөмірі: ")), g.kz_plate())
    w.line("VIN коды: ", g.vin())
    w.line("Көлік құралын тіркеу туралы куәлік: ", g.vehicle_certificate())


def _en_vehicle(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    driver = g.en_person()
    w.line("VEHICLE HANDOVER RECORD")
    w.line("Driver: ", P(driver.full(), driver))
    w.line(f"Vehicle: {g.car()}")
    organization = rng.random() < 0.5
    w.line(rng.choice(("License plate: ", "Plate number: ")), g.kz_plate(organization))
    w.line(rng.choice(("VIN: ", "Vehicle identification number: ")), g.vin())
    w.line("Vehicle registration certificate: ", g.vehicle_certificate())
    w.line("Phone: ", g.en_phone())


def _mixed_vehicle(w: _Writer, g: _Gen) -> None:
    rng = g.rng
    driver = g.person()
    w.line("ПУТЕВОЙ ЛИСТ / TRIP SHEET")
    w.line("Водитель / Driver: ", P(driver.ru(), driver))
    w.line(f"Автомобиль / Vehicle: {g.car()}")
    w.line("Госномер / Plate number: ", g.kz_plate(organization=rng.random() < 0.5))
    w.line("VIN: ", g.vin())
    w.line("Техпаспорт / Vehicle registration certificate: ", g.vehicle_certificate())


# --- Languages switching inside a paragraph (Phase 4, step 8) ----------------------------
# "switch": a sentence or a line changes language midway, names stand in the other
# script. The dev split uses the templates below; the held-out split has templates of its
# own (``_HELD_OUT_TEMPLATES``), so its score measures phrasing the rules were not tuned to.


def _switch_contract(w: _Writer, g: _Gen) -> None:
    """A Russian contract with English terms and an English-speaking party."""
    rng = g.rng
    org, director, manager = g.ru_org(), g.person(), g.person()
    consultant = g.en_person()
    w.line(f"SERVICE AGREEMENT № {rng.randint(1, 300)} / ДОГОВОР ОКАЗАНИЯ УСЛУГ")
    w.line()
    w.line(
        org, " (the Client), в лице директора ", P(director.ru("gen"), director), ", и ",
        P(consultant.full(), consultant), " (the Consultant), гражданин Великобритании, "
        "заключили настоящий Agreement о нижеследующем.",
    )  # fmt: skip
    w.line(
        "Consultant обязуется provide advisory services; contact person со стороны "
        "Client — ", P(manager.ru_ns(), manager), ", tel. ", g.kz_phone(), ", e-mail ",
        g.email(manager.name, manager.family), ".",
    )  # fmt: skip
    w.line("Payment: на счёт IBAN ", g.iban(), " в течение 10 business days.")
    w.line()
    w.line(P(director.ru_initials(), director), " ________   ",
           P(consultant.initial(), consultant), " ________")  # fmt: skip


def _switch_form(w: _Writer, g: _Gen) -> None:
    """An application that switches between Kazakh and Russian inside its sentences."""
    rng = g.rng
    person, mother = g.person(kazakh=True), g.person(kazakh=True, female=True)
    w.line("Кадр бөліміне / В отдел кадров")
    w.line(
        "Мен, ", P(person.kk(), person), ", ЖСН ", g.iin(person),
        f", прошу предоставить ежегодный отпуск с {_ru_date(g.contract_date(), rng)}, "
        "өйткені анам ", P(mother.kk_ns(), mother), " ауырып жатыр.",
    )  # fmt: skip
    w.line("Туған күнім / дата рождения: ", _dob(person.birth.strftime("%d.%m.%Y")))
    w.line("Байланыс / для связи: ", g.kz_phone(), ", мекенжайым: ", g.kk_address())
    w.line(P(person.kk_initials(), person), " ________")


def _switch_cv(w: _Writer, g: _Gen) -> None:
    """An English CV with Russian phrases inside its sentences."""
    person, boss, colleague = g.person(), g.person(), g.person()
    referee = g.en_person()
    w.line(P(person.latin(), person), " (", P(person.ru(), person), ")")
    w.line(g.kz_phone(), " · ", g.email(person.name, person.family))
    w.line()
    w.line(
        "Summary: 8 лет опыта в финансах; worked at ", g.ru_org(), " под руководством ",
        P(boss.ru_initials("gen", before=True), boss), ", then joined ", g.en_org(),
        " as Senior Analyst.",
    )  # fmt: skip
    w.line(
        "References: ", P(referee.full(), referee), ", Senior Partner, а также ",
        P(colleague.ru_ns(), colleague), ", тел. ", g.kz_phone(), ".",
    )  # fmt: skip


def _switch_letter(w: _Writer, g: _Gen) -> None:
    """A chat: Russian lines with names in Latin letters, English lines with Cyrillic."""
    rng = g.rng
    first, second = g.person(), g.person()
    guest, lawyer, caller = g.en_person(), g.person(), g.person()
    a, b = P(first.latin(), first), P(second.latin(), second)
    w.line(f"[10:0{rng.randint(0, 4)}] ", a, ": Привет! Встреча с ", P(guest.full(), guest),
           " переносится на пятницу, ok?")  # fmt: skip
    w.line(f"[10:1{rng.randint(0, 4)}] ", b, ": Ok. Please send the NDA to ",
           P(lawyer.ru(), lawyer), ", e-mail ", g.email(lawyer.name, lawyer.family),
           ".")  # fmt: skip
    w.line(f"[10:2{rng.randint(0, 4)}] ", a, ": Сделаю. Also, ", P(caller.latin(), caller),
           " просил перезвонить на ", g.kz_phone(), ".")  # fmt: skip


def _switch_vehicle(w: _Writer, g: _Gen) -> None:
    driver = g.person()
    w.line(
        "Driver ", P(driver.latin(), driver), " принял автомобиль ", g.car(), " г.в., госномер ",
        g.kz_plate(), ", VIN ", g.vin(), ", техпаспорт ", g.vehicle_certificate(), ".",
    )  # fmt: skip


def _switch_ids(w: _Writer, g: _Gen) -> None:
    """Identity details in one line, labels in three languages."""
    rng = g.rng
    person = g.person(kazakh=True)
    w.line("APPLICANT DETAILS / ӨТІНІШ БЕРУШІ")
    w.line(
        "Applicant / Өтініш беруші: ", P(person.latin(), person), " (", P(person.kk(), person),
        "), удостоверение личности № ", g.kz_id_card(), ", ИИН ", g.iin(person),
        ", born / туған күні ", _dob(person.birth.strftime("%d.%m.%Y")), ".",
    )  # fmt: skip
    if rng.random() < 0.6:
        w.line("Паспорт / Passport: ", g.kz_passport())
    w.line("Mobile / Телефон: ", g.kz_phone(), ", e-mail: ", g.email(person.name, person.family))


# Held-out phrasing: written before the step 8 changes, scored only.


def _switch_contract_held_out(w: _Writer, g: _Gen) -> None:
    """An English lease with Russian and Kazakh insertions."""
    owner, rep, agent = g.person(), g.person(kazakh=True), g.person()
    w.line("LEASE AGREEMENT / ДОГОВОР АРЕНДЫ")
    w.line(
        "This Lease Agreement is concluded between ", P(owner.ru(), owner),
        " (Арендодатель / Landlord), ИИН ", g.iin(owner), ", and ", g.kk_org(),
        " (the Tenant), represented by ", P(rep.latin(), rep), ".",
    )  # fmt: skip
    w.line("Объект аренды / Premises: ", g.ru_address(), ".")
    w.line(
        "Rent is payable to the Landlord's account ", g.iban(),
        "; по всем вопросам обращаться к ", P(agent.ru_ns("dat"), agent), " (", g.kz_phone(), ").",
    )  # fmt: skip


def _switch_form_held_out(w: _Writer, g: _Gen) -> None:
    """A Russian application with its Kazakh parts in the same lines."""
    rng = g.rng
    person, proxy = g.person(kazakh=True), g.person(kazakh=True)
    w.line(
        "Заявитель ", P(person.ru(), person), " (қазақша: ", P(person.kk(), person),
        "), ИИН ", g.iin(person), ", дата рождения ", *_ru_dob(person.birth, rng),
        ", просит перерегистрировать автомобиль.",
    )  # fmt: skip
    w.line(
        "Сенімхат берген / доверенность выдал: ", P(proxy.kk_sn(), proxy), ", ЖСН ",
        g.iin(proxy), ". Байланыс телефоны: ", g.kz_phone(),
    )  # fmt: skip


def _switch_cv_held_out(w: _Writer, g: _Gen) -> None:
    """A Kazakh CV with English phrases inside its sentences."""
    person, referee = g.person(kazakh=True), g.person(kazakh=True)
    lead, other = g.en_person(), g.person(kazakh=False)
    w.line(P(person.kk(), person), ", ", g.email(person.name, person.family))
    w.line(
        "Мен ", g.kk_org(), " компаниясында Data Analyst болып жұмыс істедім, team lead — ",
        P(lead.full(), lead), ".",
    )  # fmt: skip
    w.line(
        "Ұсынымдар / References: ", P(referee.kk(), referee), ", ", g.kz_phone(), "; ",
        P(other.latin(), other), ", ", g.en_phone(), ".",
    )  # fmt: skip


def _switch_letter_held_out(w: _Writer, g: _Gen) -> None:
    """An English e-mail with Russian clauses inside its sentences."""
    manager, client, expert = g.person(kazakh=True), g.person(), g.en_person()
    w.line(
        "Hi all, quick update from ", P(manager.latin(), manager), ": клиент ",
        P(client.ru(), client), " подтвердил оплату, so please issue the invoice to ",
        g.ru_org(), ".",
    )  # fmt: skip
    w.line(
        "If anything is unclear, ask ", P(expert.full(), expert), " or write to ",
        g.email(client.name, client.family), ".",
    )  # fmt: skip
    w.line("Рахмет, ", P(manager.kk(), manager))


def _switch_vehicle_held_out(w: _Writer, g: _Gen) -> None:
    driver = g.person()
    w.line(
        "На парковке стоит ", g.car(), " model year, ", g.kz_plate(), ", көлік иесі ",
        P(driver.kk(), driver), ". Body and VIN number: ", g.vin(),
        ". Документы: СРТС ", g.vehicle_certificate(), ", страховка.",
    )  # fmt: skip


def _switch_ids_held_out(w: _Writer, g: _Gen) -> None:
    """A Russian employee's details with English labels inside the sentence."""
    person = g.person(kazakh=False)
    w.line(
        "Сотрудник ", P(person.ru(), person), " / employee ", P(person.latin(), person),
        ", паспорт ", g.ru_passport(), ", SNILS ", g.snils(), ", ИНН ", g.ru_inn(),
        ", mobile ", g.ru_phone(), ".",
    )  # fmt: skip


TEMPLATES: dict[tuple[str, str], Template] = {
    ("ru", "contract"): _ru_contract,
    ("ru", "form"): _ru_form,
    ("ru", "cv"): _ru_cv,
    ("ru", "letter"): _ru_letter,
    ("kk", "contract"): _kk_contract,
    ("kk", "form"): _kk_form,
    ("kk", "cv"): _kk_cv,
    ("kk", "letter"): _kk_letter,
    ("en", "contract"): _en_contract,
    ("en", "form"): _en_form,
    ("en", "cv"): _en_cv,
    ("en", "letter"): _en_letter,
    ("mixed", "contract"): _mixed_contract,
    ("mixed", "form"): _mixed_form,
    ("mixed", "cv"): _mixed_cv,
    ("mixed", "letter"): _mixed_letter,
    ("ru", "ids"): _ru_ids,
    ("kk", "ids"): _kk_ids,
    ("en", "ids"): _en_ids,
    ("mixed", "ids"): _mixed_ids,
    ("switch", "contract"): _switch_contract,
    ("switch", "form"): _switch_form,
    ("switch", "cv"): _switch_cv,
    ("switch", "letter"): _switch_letter,
    ("switch", "ids"): _switch_ids,
    ("ru", "vehicle"): _ru_vehicle,
    ("kk", "vehicle"): _kk_vehicle,
    ("en", "vehicle"): _en_vehicle,
    ("mixed", "vehicle"): _mixed_vehicle,
    ("switch", "vehicle"): _switch_vehicle,
}
# Templates the held-out split uses instead: phrasing nobody tunes rules to.
_HELD_OUT_TEMPLATES: dict[tuple[str, str], Template] = {
    ("switch", "contract"): _switch_contract_held_out,
    ("switch", "form"): _switch_form_held_out,
    ("switch", "cv"): _switch_cv_held_out,
    ("switch", "letter"): _switch_letter_held_out,
    ("switch", "ids"): _switch_ids_held_out,
    ("switch", "vehicle"): _switch_vehicle_held_out,
}


def generate(
    split: Split,
    count: int = 10,
    seed: int = 0,
    langs: Sequence[str] = LANGS,
    kinds: Sequence[str] = KINDS,
) -> list[Sample]:
    """``count`` samples per language and kind; the same arguments give the same samples."""
    if split not in SPLITS:
        raise ValueError(f"unknown split: {split!r}")
    samples = []
    for lang in langs:
        for kind in kinds:
            key = ("kk" if lang == LATIN else lang, kind)
            template = (
                _HELD_OUT_TEMPLATES.get(key, TEMPLATES[key])
                if split == "held-out"
                else TEMPLATES[key]
            )
            for index in range(count):
                # Reproducible test data, not secrets.
                rng = random.Random(f"{split}/{seed}/{lang}/{kind}/{index}")  # noqa: S311
                writer = _Writer()
                template(writer, _Gen(rng, split))
                sample_id = f"{split}-{lang}-{kind}-{index:03d}"
                text = writer.text
                gold = tuple(sorted(_sentence_dots(text, writer.gold)))
                people = tuple(sorted(writer.people))
                if lang == LATIN:
                    text, gold, people = _in_latin(
                        text, gold, people, "2021" if index % 2 else "2018"
                    )
                samples.append(Sample(sample_id, lang, kind, text, gold, people))
    return samples


# A sentence or a line ends after the dot: spaces and a line break, the end, or spaces
# and a capital letter.
_ENDS_SENTENCE = regex.compile(r"(?:[^\S\r\n]*(?:[\r\n]|$)|[^\S\r\n]+\p{Lu})")


def _sentence_dots(text: str, gold: Sequence[Span]) -> list[Span]:
    """Gold without the dot of an organization's form that ends a sentence or a line
    ("… Brightpath Media Inc." at the end of a CV line): the corpus convention
    (``tests/fixtures/corpus/README.md``)."""
    spans = []
    for start, end, entity_type in gold:
        value = text[start:end]
        if (
            entity_type == ORGANIZATION
            and value.endswith(".")
            and "." not in value.rsplit(" ", 1)[-1][:-1]
            and _ENDS_SENTENCE.match(text, end)
        ):
            end -= 1
        spans.append((start, end, entity_type))
    return spans


def _in_latin(
    text: str,
    gold: tuple[tuple[int, int, str], ...],
    people: tuple[tuple[int, int, int], ...],
    version: Literal["2021", "2018"],
) -> tuple[str, tuple[tuple[int, int, str], ...], tuple[tuple[int, int, int], ...]]:
    """The sample in Latin letters, its spans moved with it. Latin text (e-mail
    addresses, "LLP") and digits are kept as they are."""
    latin = to_latin(text, version)
    # The first Latin character of each Cyrillic offset, and of the text's end.
    first: dict[int, int] = {}
    for index, source in enumerate(latin.offsets):
        first.setdefault(source, index)

    def at(offset: int) -> int:
        while offset not in first:  # a letter that has no Latin form (ь, ъ)
            offset += 1
        return first[offset]

    return (
        latin.text,
        tuple((at(s), at(e), t) for s, e, t in gold),
        tuple((at(s), at(e), p) for s, e, p in people),
    )
