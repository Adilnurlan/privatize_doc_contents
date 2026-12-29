"""Vehicle identifiers: the registration plate (госномер), the VIN or body number and the
number of the registration certificate (техпаспорт, СРТС, СТС, ПТС). ADR 0038.

Each leads to the owner through a register, as a phone number does.

* **Plate.** Kazakhstan since 2012: three digits, three letters (a person's vehicle) or
  two (an organization's) and a region 01 to 20, ``123 ABC 02``. Before 2012, still
  valid: a region letter, three digits, two or three letters, ``A 123 BCD``. Russia: a
  letter, three digits, two letters and a region, ``А123ВС 77``. The Kazakh plate with
  three letters and the Russian one are rare enough to report without a label. The
  others look like "150 KG 10" and need a plate label before them or a vehicle named on
  their line. After a plate label any other short code of letters and digits is a plate
  too: trailers, motorcycles, diplomatic and foreign plates.
* **VIN**: 17 letters and digits without I, O and Q. The ninth character is a check
  digit in North America and China only: a right one proves a VIN, a wrong one proves
  nothing. Without a label a VIN has the right check digit, or ends in four digits as
  ISO 3779 has it, with letters among its first and its later characters. After a label
  also a VIN written in groups, and the shorter body and chassis numbers
  ("JZX100-0012345").
* **Certificate**: only after its label. Kazakhstan: two letters and eight digits;
  Russia: ``99 12 345678``, ``78 УВ 123456``; an electronic one: 15 digits.

Letters are written in Latin or in the Cyrillic letters that look the same, in one
document both ways: :func:`vehicle_key` is one for all spellings of a number.
"""

from __future__ import annotations

import unicodedata
from bisect import bisect_left, insort
from collections.abc import Iterable, Sequence
from typing import ClassVar, Final

import regex

from engine.core.detection.entity_types import VEHICLE_CERTIFICATE, VEHICLE_PLATE, VIN
from engine.core.kazakh_latin import to_latin
from engine.recognizers.base import (
    Candidate,
    DeterministicRecognizer,
    has_label_before,
    same_line_after,
)

__all__ = [
    "CERTIFICATE_LABEL_RE",
    "VEHICLE_TYPES",
    "VehicleCertificateRecognizer",
    "VehiclePlateRecognizer",
    "VinRecognizer",
    "code_keys",
    "find_far_from_labels",
    "fold_code",
    "is_certificate_like",
    "is_plate_like",
    "is_vin_like",
    "vehicle_key",
    "vin_check_digit_valid",
]

VEHICLE_TYPES: Final = frozenset({VEHICLE_PLATE, VIN, VEHICLE_CERTIFICATE})

# Cyrillic letters that look like Latin ones, as plates use them, and the letters people
# write for the digits 0 and 1.
_LOOK_ALIKE = str.maketrans("АВЕКМНОРСТУХІ", "ABEKMHOPCTYXI")
_TO_DIGITS = str.maketrans("OОIІ", "0011")


def fold_code(text: str) -> str:
    """Letters and digits of a code as they are compared: upper case, Latin for the
    Cyrillic look-alikes, 0 for O and 1 for I."""
    return text.upper().translate(_TO_DIGITS).translate(_LOOK_ALIKE)


_NUMBER_WORD = regex.compile(
    r"№|(?<!\w)(?:номер|серии|серия|нөмірі|сериясы)(?!\w)|(?<=\w\s)N[oо]?(?:[.°]\s*|\s+)(?=\d)",
    regex.I,
)
_NOT_CODE = regex.compile(r"[\W_]+")


def vehicle_key(value: str) -> str:
    """One key for the spellings of a number: "123 ABC 02" (Latin) and "123авс02"
    (Cyrillic), "AB № 12345678" and "AB12345678"."""
    value = unicodedata.normalize("NFKC", _NUMBER_WORD.sub(" ", value))
    return fold_code(_NOT_CODE.sub("", value))


def code_keys(values: Iterable[str]) -> frozenset[str]:
    """The keys of vehicle numbers that are looked for written another way: with letters
    and digits, or ten digits and more. Shorter numbers are too often something else."""
    keys = set()
    for value in values:
        key = vehicle_key(value)
        digits = sum(c.isdecimal() for c in value)
        if (len(key) >= 5 and 2 <= digits < len(key)) or digits >= 10:
            keys.add(key)
    return frozenset(keys)


# --- Labels --------------------------------------------------------------------------------
# Whole words, unlike the prefixes of ``context_pattern``: "вин" is not "вина", and the
# type's name in a placeholder, "[VEHICLE_PLATE_001]", is no label of the next number.


def _labels(*patterns: str, kazakh: tuple[str, ...] = ()) -> regex.Pattern[str]:
    """``kazakh``: plain labels, also in both Latin alphabets."""
    plain = [*kazakh, *(to_latin(label, v).text for label in kazakh for v in ("2021", "2018"))]
    joined = "|".join((*patterns, *(r"\s+".join(map(regex.escape, p.split())) for p in plain)))
    return regex.compile(rf"(?<!\w)(?:{joined})(?!\w)", regex.IGNORECASE)


_VEHICLE = (
    r"(?:ТС|а/м|авто|автомобил\w+|автомашин\w+|машин\w+|"
    r"(?:авто)?транспортн\w+\s+средств\w*|прицеп\w*|мотоцикл\w*)"
)
_PLATE_LABELS = _labels(
    r"гос\.?\s?-?номер\w*(?:\s+знак\w*)?",
    r"гос\.?\s?№",
    r"г\s?/\s?н(?:омер)?",
    r"г\.\s?н",
    r"г\.\s?р\.\s?(?:н|з)",
    r"г\.?\s?р\.?\s?н\.?\s?з",
    r"грз",
    r"гос\.?\s?рег\.?\s?(?:номер\w*|знак\w*|№)(?:\s+знак\w*)?",
    r"гос(?:ударственн\w+|\.)\s+(?:регистрационн\w+\s+)?(?:номер\w*\s+знак\w*|номер\w*|знак\w*)",
    r"(?:регистрационн\w+\s+)?номерн\w+\s+знак\w*",
    rf"(?:регистрационн\w+\s+)?номер\w*\s+{_VEHICLE}",
    r"автомобильн\w+\s+номер\w*",
    r"(?:licen[cs]e|registration|number|vehicle)\s+plate(?:\s+(?:number|no))?",
    r"(?:vehicle|car)\s+(?:registration\s+)?(?:number|no)",
    r"plate\s+(?:number|no)",
    kazakh=(
        "мемлекеттік нөмірі",
        "мемлекеттік нөмір",
        "мемлекеттік нөмірлік белгісі",
        "мемлекеттік нөмірлік белгі",
        "мемлекеттік тіркеу нөмірі",
        "мемлекеттік тіркеу нөмірлік белгісі",
        "мемлекеттік тіркеу белгісі",
        "көлік нөмірі",
        "көліктің нөмірі",
        "автокөлік нөмірі",
        "автокөліктің нөмірі",
    ),
)
_VIN_LABELS = _labels(
    r"(?:vin|вин)(?:\s?-?\s?(?:код\w*|номер\w*|code|number))?",
    rf"идентификационн\w+\s+номер\w*\s+{_VEHICLE}",
    r"vehicle\s+identification\s+(?:number|no)",
    kazakh=("көлік құралының сәйкестендіру нөмірі", "көліктің сәйкестендіру нөмірі"),
)
_BODY = r"(?:кузов\w*|шасси|рам[аы])"
# "Кузов (рама)", "Шасси (рама, кузов)".
_BODY_NAME = rf"{_BODY}(?:\s?\(\s?{_BODY}(?:,\s?{_BODY})?\s?\))?"
_BODY_LABELS = _labels(
    rf"(?:номер\w*\s+|№\s?)?{_BODY_NAME}",
    r"(?:chassis|frame|body)\s+(?:number|no)",
    kazakh=("шанақ нөмірі", "шанағының нөмірі", "шасси нөмірі"),
)
CERTIFICATE_LABEL_RE: Final = _labels(
    r"тех\.?\s?-?паспорт\w*",
    r"техническ\w+\s+паспорт\w*",
    r"с(?:р)?тс",
    r"э?птс",
    rf"паспорт\w*\s+{_VEHICLE}",
    rf"(?:свидетельств\w*|св-в\w)\s+о\s+(?:гос(?:ударственн\w+|\.)\s+)?регистрации\s+{_VEHICLE}",
    r"vehicle\s+registration\s+(?:certificate|card|document)(?:\s+(?:number|no))?",
    kazakh=(
        "техникалық паспорты",
        "техникалық паспорт",
        "техникалық төлқұжаты",
        "техникалық төлқұжат",
        "көлік құралын тіркеу туралы куәлігі",
        "көлік құралын тіркеу туралы куәлік",
        "көлік құралын мемлекеттік тіркеу туралы куәлік",
        "көлік құралының тіркеу куәлігі",
        "көлікті тіркеу туралы куәлік",
    ),
)
# "Госномер автомобиля Toyota Camry: …", "Техпаспорт серии …": words between the label
# and the value.
_LABEL_DISTANCE = 30

# A vehicle on the line: its number may stand anywhere after it.
_VEHICLE_WORDS = _labels(
    r"ТС",
    r"а/м",
    r"авто",
    r"автомобил\w+",
    r"автомашин\w+",
    r"автотранспорт\w*",
    r"машин(?:а|ы|е|у|ой)",
    r"транспортн\w+\s+средств\w*",
    r"(?:полу)?прицеп\w*",
    r"тягач\w*",
    r"грузовик\w*",
    r"седан\w*",
    r"внедорожник\w*",
    r"авто(?:көлік|мобиль|машина)\p{L}*",
    r"көлі(?:к|г)\p{L}*",
    r"vehicles?",
    r"cars?",
    r"trucks?",
    r"trailers?",
    # Makes, as documents here name them.
    r"toyota|lexus|hyundai|kia|lada|bmw|mercedes(?:-benz)?|audi|volkswagen|vw|skoda|chevrolet",
    r"ford|nissan|mitsubishi|mazda|honda|subaru|suzuki|renault|daewoo|ravon|geely|chery|haval",
    r"changan|jac|exeed|porsche|land\s+rover|range\s+rover|jeep|volvo|scania|iveco|isuzu|opel",
    r"peugeot|citroen|infiniti|tesla|byd|zeekr|kamaz|uaz",
    r"тойота|лексус|хенд[эа]й?|хундай|киа|лада|ваз|мерседес|ауди|фольксваген|шкода|шевроле",
    r"форд|ниссан|мицубиси|мазда|хонда|субару|рено|газель|камаз|маз|уаз|нива",
)
_CONTEXT_BEFORE = 100

# --- Plates --------------------------------------------------------------------------------

_L = "A-ZАВЕКМНОРСТУХІ"  # a letter of a plate: Latin, or Cyrillic of the same look
_RU = "ABEKMHOPCTYXАВЕКМНОРСТУХ"
_ONE_SPACE = r"[ \u00a0\u2009\u202f]"
# Or a line break, where a paragraph goes on; not a blank line.
_SPACE = rf"(?:{_ONE_SPACE}|\r?\n(?![^\S\n]*\n))"
_GAP = rf"(?:{_SPACE}{{0,2}}|{_SPACE}?[-–|/]{_SPACE}?)"
_START = r"(?<![\w-])(?<!\d[.,:])"
# Not "KC 123 ALA 15:30", a flight, nor "100 EUR 12.50", a price.
_END = r"(?![\w-])(?![.,:]\d)"
_REGION = r"(?:0[1-9]|1[0-9]|20)"
_PLAIN = rf"{_SPACE}?"

_KZ_PERSON = regex.compile(
    rf"{_START}\d{{3}}{_PLAIN}(?P<letters>[{_L}]{{3}}){_PLAIN}[|/]?{_REGION}{_END}"
)
_RU_PLATE = regex.compile(
    rf"{_START}[{_RU}]{_PLAIN}\d{{3}}{_PLAIN}(?P<letters>[{_RU}]{{2}}){_PLAIN}[|/]?{_PLAIN}"
    rf"(?:[1-9]\d|0[1-9]|[1279]\d\d){_END}"
)
# With a label, whatever the case.
_KZ_PLATE = regex.compile(
    rf"{_START}\d{{3}}{_GAP}(?P<letters>[{_L}]{{2,3}}){_GAP}{_REGION}{_END}", regex.I
)
_KZ_OLD = regex.compile(
    rf"{_START}[{_L}]{_GAP}\d{{3}}{_GAP}(?P<letters>[{_L}]{{2,3}}){_END}", regex.I
)
_RU_ANY = regex.compile(
    rf"{_START}[{_RU}]{_GAP}\d{{3}}{_GAP}(?P<letters>[{_RU}]{{2}}){_GAP}\d{{2,3}}{_END}", regex.I
)
# Any other plate after a label: up to four groups of letters or digits.
_ANY_PLATE = regex.compile(
    rf"{_START}(?=[^\d\n]{{0,8}}\d)(?=[\d \u00a0-]{{0,8}}[{_L}])"
    rf"(?:[{_L}]{{1,3}}|\d{{1,4}})(?:{_ONE_SPACE}?-?(?:[{_L}]{{1,3}}|\d{{1,4}})){{1,3}}{_END}"
)

# Letters between two numbers that are a currency, a unit or a word, when spaces part
# them from both: "100 USD 15". Written together, "123DAY02", they are a plate's.
_UNITS_3 = frozenset(
    {
        "USD", "EUR", "KZT", "RUB", "RUR", "KGS", "UZS", "CNY", "GBP", "CHF", "TRY", "AED",
        "JPY", "INR", "UAH", "BYN", "GEL", "AMD", "AZN", "TJS", "TMT", "KRW", "CAD", "AUD",
        "SGD", "HKD", "PLN", "CZK", "SEK", "NOK", "DKK", "MIN", "SEC", "HRS", "DAY", "MHZ",
        "GHZ", "KHZ", "DPI", "RPM", "GSM", "LED", "KWH", "KVA", "MPA", "KPA", "BAR", "PSI",
        "BTU", "PCS", "PCE", "SET", "BOX", "PKG", "PAK", "LTR", "MTR", "MTK", "MTQ", "KMT",
        "TNE", "KGM", "GRM", "KGF", "SQM", "SQF", "PPM", "TOO", "ISO", "GMT", "UTC", "DIN",
        "AND", "THE", "FOR", "NOT", "PER", "VAT",
    }
)  # fmt: skip
_UNITS_2 = frozenset(
    {
        "KG", "KM", "CM", "MM", "DM", "MB", "GB", "TB", "KB", "ML", "HL", "HP", "KW", "MW", "PC",
        "EA", "LT", "TN", "MV", "KV", "CC", "OZ", "LB", "FT", "YD", "MG", "KN", "HZ",
    }
)  # fmt: skip


# Word gives paragraphs, lists and revisions such numbers: "C310EC42", in the XML of
# every file.
_HEX = regex.compile(r"[0-9A-F]{8}")


def _is_measure(match: regex.Match[str]) -> bool:
    """ "100 USD 15", "150 KG 10": a number and its unit, and another number."""
    text, start, end = match.string, *match.span("letters")
    if not text[start - 1].isspace() or text[end : end + 1].isdecimal():
        return False
    letters = match.group("letters").upper().translate(_LOOK_ALIKE)
    return letters in _UNITS_3 or letters in _UNITS_2


class _Taken:
    """The spans found so far, none overlapping: a value is reported once."""

    def __init__(self) -> None:
        self._spans: list[tuple[int, int]] = []

    def take(self, start: int, end: int) -> bool:
        """Whether nothing was found there yet; it is taken from now on."""
        index = bisect_left(self._spans, (start, end))
        if index < len(self._spans) and self._spans[index][0] < end:
            return False
        if index and self._spans[index - 1][1] > start:
            return False
        insort(self._spans, (start, end))
        return True


def _alnum(text: str) -> str:
    return _NOT_CODE.sub("", text)


def _counts(text: str) -> tuple[int, int]:
    """Letters and digits of a code."""
    code = _alnum(text)
    digits = sum(c.isdecimal() for c in code)
    return len(code) - digits, digits


def is_plate_like(text: str) -> bool:
    """Whether a whole cell can be a plate, of any country."""
    letters, digits = _counts(text)
    return letters >= 1 and digits >= 2 and 5 <= letters + digits <= 10 and _one_code(text, 4)


class VehiclePlateRecognizer(DeterministicRecognizer):
    ENTITY = VEHICLE_PLATE
    SCORE: ClassVar[float] = 0.85
    SHAPE_SCORE: ClassVar[float] = 0.6
    CONTEXT_SCORE: ClassVar[float] = 0.65

    def __init__(self, supported_language: str = "en", *, structured_only: bool = False) -> None:
        """``structured_only``: only plates that need neither a vehicle on the line nor a
        plate label that makes any code one, and no eight hexadecimal digits without a
        label. For reading an output: the words around a number are not those of the
        source, and the XML of an office file is read too."""
        super().__init__(supported_language)
        self._structured_only = structured_only

    def find(self, text: str) -> Iterable[Candidate]:
        free = _Taken().take
        for pattern in (_KZ_PLATE, _RU_ANY, _KZ_OLD):
            for match in pattern.finditer(text):
                if self._structured_only and "\n" in match.group():
                    continue
                if self._labelled(text, match.start()) and free(*match.span()):
                    yield Candidate(*match.span(), self.SCORE, False, "plate: label and shape")
        for pattern in (_KZ_PERSON, _RU_PLATE):
            for match in pattern.finditer(text):
                if self._structured_only and (
                    "\n" in match.group() or _HEX.fullmatch(match.group())
                ):
                    continue
                if not _is_measure(match) and free(*match.span()):
                    yield Candidate(*match.span(), self.SHAPE_SCORE, False, "plate: shape")
        if self._structured_only:
            return
        for pattern in (_KZ_PLATE, _KZ_OLD):
            for match in pattern.finditer(text):
                if _is_measure(match) or not match.group().isupper():
                    continue
                if _names_vehicle(text, match.start()) and free(*match.span()):
                    yield Candidate(
                        *match.span(), self.CONTEXT_SCORE, False, "plate: shape near a vehicle"
                    )
        for match in _ANY_PLATE.finditer(text):
            start, end = match.start(), _plate_end(text, *match.span())
            letters_count, digits = _counts(text[start:end])
            if letters_count < 1 or digits < 2 or not 5 <= letters_count + digits <= 9:
                continue
            if self._labelled(text, start, 5) and free(start, end):
                yield Candidate(start, end, self.SHAPE_SCORE, False, "plate: label and code")

    def _labelled(self, text: str, start: int, distance: int = _LABEL_DISTANCE) -> bool:
        return has_label_before(text, start, _PLATE_LABELS, distance)


def _plate_end(text: str, start: int, end: int) -> int:
    """The end of a plate without the number after it: "12 ABC 02" of "12 ABC 02 2015"."""
    while sum(_counts(text[start:end])) > 9:
        cut = max(text.rfind(space, start, end) for space in " \u00a0\u2009\u202f")
        if cut < 0:
            break
        end = cut
    return end


def _names_vehicle(text: str, start: int) -> bool:
    """Whether a vehicle is named before ``start`` on its line."""
    return _VEHICLE_WORDS.search(_line_before(text, start, _CONTEXT_BEFORE)) is not None


def _line_before(text: str, start: int, size: int) -> str:
    line = text[max(0, start - size) : start]
    return line[max(line.rfind("\n"), line.rfind("\r")) + 1 :]


# --- VIN -----------------------------------------------------------------------------------

_V = "A-HJ-NPR-ZАВЕКМНРСТУХ0-9"  # no I, O, Q
_VIN = regex.compile(rf"(?<![\w-])[{_V}]{{17}}(?![\w-])")
# After a label: whatever the case, with O and I for 0 and 1, in groups.
_VIN_LABELLED = regex.compile(
    rf"(?<![\w-])(?:[A-ZАВЕКМНОРСТУХІ0-9]{_SPACE}?-?){{16}}[A-ZАВЕКМНОРСТУХІ0-9](?![\w-])", regex.I
)
_BODY_NUMBER = regex.compile(
    r"(?<![\w-])(?:[A-ZАВЕКМНОРСТУХ0-9]{2,10}-\d{4,8}|[A-ZАВЕКМНОРСТУХ0-9]{6,17})(?![\w-])", regex.I
)
_VALUES = {
    **{str(d): d for d in range(10)},
    **dict(zip("ABCDEFGH", range(1, 9), strict=True)),
    **dict(zip("JKLMN", range(1, 6), strict=True)),
    "P": 7,
    "R": 9,
    **dict(zip("STUVWXYZ", range(2, 10), strict=True)),
}
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def vin_check_digit_valid(vin: str) -> bool:
    """The check digit of 49 CFR 565.15: the ninth of 17 characters."""
    code = fold_code(_alnum(vin))
    if len(code) != 17 or any(c not in _VALUES for c in code):
        return False
    remainder = sum(_VALUES[c] * w for c, w in zip(code, _WEIGHTS, strict=True)) % 11
    return code[8] == ("X" if remainder == 10 else str(remainder))


def _vin_shaped(vin: str) -> bool:
    """17 characters as manufacturers write them: four digits at the end, letters among
    the first three characters and after them. An order number "TRX20250115001234" has
    none after them."""
    return (
        vin[-4:].isdecimal()
        and vin[0] != "0"
        and any(c.isalpha() for c in vin[:3])
        and any(c.isalpha() for c in vin[3:])
        and sum(c.isalpha() for c in vin) >= 3
    )


def _one_code(text: str, groups: int) -> bool:
    """A cell that holds a code of up to ``groups`` groups and nothing else."""
    return len(text.split()) <= groups and regex.search(r"\p{L}{4}", text) is None


def is_vin_like(text: str) -> bool:
    letters, digits = _counts(text)
    code = letters + digits
    return digits >= 4 and (code == 17 or (6 <= code <= 17 and len(text.split()) <= 2))


class VinRecognizer(DeterministicRecognizer):
    ENTITY = VIN
    SCORE: ClassVar[float] = 0.85
    CHECKED_SCORE: ClassVar[float] = 0.9
    SHAPE_SCORE: ClassVar[float] = 0.5

    def __init__(self, supported_language: str = "en", *, structured_only: bool = False) -> None:
        """``structured_only``: only whole VINs, no body numbers, for reading an output."""
        super().__init__(supported_language)
        self._structured_only = structured_only

    def find(self, text: str) -> Iterable[Candidate]:
        free = _Taken().take
        for match in _VIN.finditer(text):
            vin = match.group()
            letters, digits = _counts(vin)
            if letters < 2 or digits < 4:
                continue
            labelled = self._labelled(text, match.start())
            if vin_check_digit_valid(vin):
                free(*match.span())
                yield Candidate(*match.span(), self.CHECKED_SCORE, True, "vin: check digit")
            elif labelled:
                free(*match.span())
                yield Candidate(*match.span(), self.SCORE, False, "vin: label and shape")
            elif _vin_shaped(vin):
                free(*match.span())
                yield Candidate(*match.span(), self.SHAPE_SCORE, False, "vin: shape")
        for match in _VIN_LABELLED.finditer(text):
            letters, digits = _counts(match.group())
            if letters < 1 or digits < 5 or not vehicle_key(match.group())[-4:].isdecimal():
                continue
            if self._structured_only and "\n" in match.group():
                continue
            if self._labelled(text, match.start()) and free(*match.span()):
                yield Candidate(*match.span(), self.SCORE, False, "vin: label, in groups")
        if self._structured_only:
            return
        for match in _BODY_NUMBER.finditer(text):
            letters, digits = _counts(match.group())
            if digits < 4:
                continue
            labels = _BODY_LABELS if letters else _BODY_NUMBER_LABELS
            if has_label_before(text, match.start(), labels) and free(*match.span()):
                yield Candidate(*match.span(), self.SCORE, False, "vin: body number and label")

    @staticmethod
    def _labelled(text: str, start: int) -> bool:
        return has_label_before(text, start, _VIN_LABELS, _LABEL_DISTANCE) or has_label_before(
            text, start, _BODY_LABELS, _LABEL_DISTANCE
        )


# Digits alone are a body number only where the label says "number".
_BODY_NUMBER_LABELS = _labels(
    rf"(?:номер\w*\s+|№\s?){_BODY_NAME}",
    rf"{_BODY_NAME}\s?(?:№|номер)",
    r"(?:chassis|frame|body)\s+(?:number|no)",
    kazakh=("шанақ нөмірі", "шанағының нөмірі", "шасси нөмірі"),
)

# --- Certificate ---------------------------------------------------------------------------

_ANY_LETTER = "A-ZА-ЯЁ"
_SIGN = rf"{_SPACE}?(?:(?:№|N[oо]?\.?|номер|нөмірі){_SPACE}?)?"
_CERTIFICATE = regex.compile(
    r"(?<![\w-])(?:"
    rf"[{_ANY_LETTER}]{{2}}{_SIGN}\d{{8}}"
    rf"|\d{{2}}{_SPACE}?[{_ANY_LETTER}0-9]{{2}}{_SIGN}\d{{6}}"
    r"|\d{15}"
    r"|\d{8}"
    r")(?![\w-])",
    regex.I,
)
_EIGHT = regex.compile(r"\d{8}")


def is_certificate_like(text: str) -> bool:
    letters, digits = _counts(_NUMBER_WORD.sub(" ", text))
    return letters <= 2 and 6 <= digits <= 15 and digits + letters >= 8


class VehicleCertificateRecognizer(DeterministicRecognizer):
    ENTITY = VEHICLE_CERTIFICATE
    SCORE: ClassVar[float] = 0.85

    def __init__(self, supported_language: str = "en", *, structured_only: bool = False) -> None:
        """``structured_only``: only right after the label, for reading an output."""
        super().__init__(supported_language)
        self._structured_only = structured_only

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _CERTIFICATE.finditer(text):
            if self._structured_only and "\n" in match.group():
                continue
            # Eight digits alone may be a date or a sum: right after the label only.
            distance = 5 if _EIGHT.fullmatch(match.group()) else _LABEL_DISTANCE
            labelled = has_label_before(text, match.start(), CERTIFICATE_LABEL_RE, distance)
            if not labelled and not self._structured_only and _counts(match.group())[0]:
                # "Техпаспорт от 12.05.2020 № AB12345678": the letters make it rare enough.
                line = _line_before(text, match.start(), 60)
                labelled = CERTIFICATE_LABEL_RE.search(line) is not None
            if labelled:
                yield Candidate(
                    *match.span(), self.SCORE, False, "vehicle certificate: label and shape", False
                )


# --- Far from the label --------------------------------------------------------------------

_LETTERED_CERTIFICATE = regex.compile(
    rf"(?<![\w-])(?:[{_L}]{{2}}{_SPACE}?(?:№{_SPACE}?)?\d{{8}}"
    rf"|\d{{2}}{_SPACE}?[А-Я]{{2}}{_SPACE}?(?:№{_SPACE}?)?\d{{6}})(?![\w-])"
)
# "Накладная TK04827165", "партия 482 KB 02": the number of something else.
_OTHER_NUMBER = _labels(
    r"договор\w*|контракт\w*|сч[её]т\w*|заказ\w*|приказ\w*|накладн\w+|акт\w*|заявк\w+",
    r"парти\w+|артикул\w*|полис\w*|рейс\w*|шарт\w*|бұйрық\w*",
    r"contract|invoice|order|batch|article|policy|flight",
)
_CHASSIS = regex.compile(r"(?<![\w-])[A-Z][A-Z0-9]{2,7}-\d{6,7}(?![\w-])")
_FAR = {
    VEHICLE_PLATE: (_PLATE_LABELS, (_KZ_PLATE, _KZ_OLD)),
    VIN: (_BODY_LABELS, (_CHASSIS,)),
    VEHICLE_CERTIFICATE: (CERTIFICATE_LABEL_RE, (_LETTERED_CERTIFICATE,)),
}


def _alone_on_line(text: str, start: int, end: int) -> bool:
    """A cell of a table: "402 TN 12" under "Госномер" is no weight."""
    line = max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1
    return not text[line:start].strip() and not same_line_after(text, end, 5).strip()


def find_far_from_labels(texts: Sequence[str], entity_type: str) -> list[tuple[int, int, int]]:
    """``(text, start, end)`` of the numbers of one type whose label stands anywhere in
    ``texts``: the title of a column in a table without lines, read as one paragraph. Only
    shapes with letters, in capitals; not "150 KG 10" nor "накладная TK04827165"."""
    labels, patterns = _FAR[entity_type]
    if not any(labels.search(text) for text in texts):
        return []
    found: list[tuple[int, int, int]] = []
    for number, text in enumerate(texts):
        for pattern in patterns:
            for match in pattern.finditer(text):
                if not match.group().isupper():
                    continue
                if (
                    "letters" in pattern.groupindex
                    and _is_measure(match)
                    and not _alone_on_line(text, *match.span())
                ):
                    continue
                if not has_label_before(text, match.start(), _OTHER_NUMBER, 5):
                    found.append((number, *match.span()))
    return found
