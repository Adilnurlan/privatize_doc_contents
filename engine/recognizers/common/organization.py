"""Organizations with their legal form (ORGANIZATION), in Russian, Kazakh and English.

A company, a public body or a foundation is named with its legal form: "ТОО «Каспий
Технолоджи»", "«Альфа» ЖШС", "АО Kaspi Bank", "Товарищество с ограниченной
ответственностью «Бета»", "Acme Ltd", "JSC "Kazakhtelecom"". The legal form is the
evidence (ADR 0012); an organization a model finds without one is only a suggestion
(see :mod:`engine.core.detection.analyzer`).

Patterns:

* a legal form, then the name in quotes: ``ТОО «Альфа»``, ``АО "НК «КазМунайГаз»"``,
  ``ЖШС «Бета»``, ``LLP "Gamma"``, ``ИП «Ромашка»``, ``ГУ «Аппарат акима»``, the full forms
  in any case and inflection ("товарищества с ограниченной ответственностью «Альфа»");
* the name in quotes, then the form, as Kazakh writes it: ``«Альфа» ЖШС``, ``«Бета»
  жауапкершілігі шектеулі серіктестігі``, ``"Gamma" LLP``; a case ending after a hyphen
  is not part of the value ("«Альфа» ЖШС-нің");
* a legal form, then a name of capitalised words without quotes, for the forms that
  are never anything else: ``ТОО Альфа Групп``, ``АО Kaspi Bank``, ``JSC Halyk Bank``;
* a name of capitalised words, then an English or European form: ``Acme Ltd``,
  ``Kaspi Bank JSC``, ``Apple, Inc.``, ``Siemens AG``, ``Johnson & Johnson LLC``.

An individual entrepreneur's name is a person's: "ИП Иванов И.И." is left to person
detection; only a trade name in quotes ("ИП «Ромашка»") is an organization. A state body
without a legal form ("Министерство финансов") is not found.

The value is the whole match, the legal form included. Its key (:func:`organization_key`)
is the form's family and the name: "ТОО «Альфа»", "«Альфа» ЖШС" and "LLP "Альфа"" are one
organization (ТОО, ЖШС and LLP are one legal form in three languages), "АО «Альфа»" is
another.

Nothing here logs text.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import ClassVar

import regex

from engine.core.detection.entity_types import ORGANIZATION
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = [
    "FoundOrganization",
    "OrganizationRecognizer",
    "find_organizations",
    "is_legal_form",
    "organization_key",
    "organization_name",
    "same_organization",
]

_SP = r"[^\S\r\n]"
# A quoted name: «…», "…", “…”, „…“, one level of nested quotes («НК «КазМунайГаз»»). Not a
# placeholder or a redaction mark: "ТОО «[PERSON_001]»" in an output is no new name.
_IN = r"[^«»\"“”„\r\n\[\]█]"
_QUOTED = (
    rf"(?:«(?P<n1>{_IN}{{1,80}}?(?:«{_IN}{{1,60}}»{_IN}{{0,40}}?)?)»"
    rf"|\"(?P<n2>{_IN}{{1,80}}?(?:«{_IN}{{1,60}}»{_IN}{{0,40}}?)?)\""
    rf"|“(?P<n3>{_IN}{{1,80}}?)”"
    rf"|„(?P<n4>{_IN}{{1,80}}?)[“”])"
)
_NAME_GROUPS = ("n1", "n2", "n3", "n4", "bare")

# Abbreviated forms. Unquoted names follow only those that are never anything else.
_STRONG_BEFORE = (
    "ТОО",
    "ЖШС",
    "АО",
    "АҚ",
    "ОАО",
    "ЗАО",
    "ПАО",
    "ООО",
    "НАО",
    "КЕАҚ",
    "LLP",
    "JSC",
    "PJSC",
    "OJSC",
    "CJSC",
)
_QUOTED_BEFORE = (
    *_STRONG_BEFORE,
    "ИП",
    "ЖК",
    "IE",
    "ГУ",
    "КГУ",
    "РГУ",
    "ГККП",
    "КГКП",
    "КГП",
    "ГКП",
    "РГП",
    "РГКП",
    "МУП",
    "ГУП",
    "ФГУП",
    "ОФ",
    "ОО",
    "ОЮЛ",
    "ЧУ",
    "ПК",
    "ПТ",
    "КТ",
    "АНО",
    "НКО",
    "НП",
    "ММ",
    "КММ",
    "РММ",
    "РМК",
    "МКК",
    "ӨК",
    "ҚҚ",
    "ҚБ",
    "LLC",
    "Ltd",
)
# "ГКП на ПХВ «…»", "РГП на ПХВ": a state enterprise's right of economic management.
_PHV = rf"(?:{_SP}+на{_SP}+(?:ПХВ|праве{_SP}+хозяйственного{_SP}+ведения))?"
_AFTER_KK = ("ЖШС", "АҚ", "КЕАҚ", "ЖК", "ММ", "КММ", "РММ", "РМК", "МКК", "ӨК", "ҚҚ", "ҚБ")
# Full forms, in any case and inflection.
_FULL_RU = (
    r"товарищест\p{L}*\s+с\s+ограниченной\s+ответственностью",
    r"обществ\p{L}*\s+с\s+ограниченной\s+ответственностью",
    r"(?:публичн\p{L}*\s+|закрыт\p{L}*\s+|открыт\p{L}*\s+|некоммерческ\p{L}*\s+)?"
    r"акционерн\p{L}*\s+обществ\p{L}*",
    r"индивидуальн\p{L}*\s+предпринимател\p{L}*",
    r"государственн\p{L}*\s+учреждени\p{L}*",
    r"(?:республиканск|коммунальн|государственн)\p{L}*\s+(?:государственн\p{L}*\s+)?"
    r"(?:казенн\p{L}*\s+)?предприяти\p{L}*",
    r"общественн\p{L}*\s+(?:фонд\p{L}*|объединени\p{L}*)",
    r"частн\p{L}*\s+учреждени\p{L}*",
    r"производственн\p{L}*\s+кооператив\p{L}*",
    r"некоммерческ\p{L}*\s+организаци\p{L}*",
)
_FULL_KK = (
    r"жауапкершілігі\s+шектеулі\s+серіктест\p{L}*",
    r"(?:коммерциялық\s+емес\s+)?акционерлік\s+қоғам\p{L}*",
    r"жеке\s+кәсіпкер\p{L}*",
    r"(?:коммуналдық\s+|республикалық\s+)?мемлекеттік\s+(?:мекеме\p{L}*|кәсіпорн?\p{L}*)",
    r"қоғамдық\s+(?:қор\p{L}*|бірлест\p{L}*)",
)
_FULL_EN = (
    r"limited\s+liability\s+(?:partnership|company)",
    r"joint[\s-]stock\s+company",
)
_FULL = "|".join((*_FULL_RU, *_FULL_KK, *_FULL_EN))
# English and European forms after the name.
_AFTER_EN = (
    r"LLP",
    r"LLC",
    r"L\.L\.C\.",
    r"Ltd\.?",
    r"Limited",
    r"Inc\.?",
    r"Incorporated",
    r"Corp\.?",
    r"Corporation",
    r"PLC",
    r"plc",
    r"GmbH",
    r"AG",
    r"SE",
    r"S\.A\.",
    r"SA",
    r"SAS",
    r"S\.A\.S\.",
    r"B\.V\.",
    r"BV",
    r"N\.V\.",
    r"NV",
    r"S\.L\.",
    r"SRL",
    r"S\.r\.l\.",
    r"S\.p\.A\.",
    r"LP",
    r"L\.P\.",
    r"JSC",
    r"PJSC",
    r"Pte\.?\s+Ltd\.?",
    r"Pty\.?\s+Ltd\.?",
    r"Co\.,?\s+Ltd\.?",
    r"&\s+Co\.",
    r"Oy",
    r"AB",
    r"A/S",
    r"ApS",
)
_AFTER_EN_PATTERN = "|".join(_AFTER_EN)


def _alternatives(forms: Iterable[str]) -> str:
    return "|".join(regex.escape(f) for f in sorted(set(forms), key=len, reverse=True))


# Identifiers and words that follow an organization and are not part of its name.
_NOT_NAME = (
    r"(?:БИН|ИИН|БСН|ЖСН|BIN|IIN|ИИК|БИК|БСК|РНН|ОКПО|КБе|КНП|IBAN|БИН/ИИН|ИНН|ОГРН|КПП|"
    r"Tax|VAT|Reg|ID)(?![\p{L}])"
)
# Words that do not start a name before an English form: a sentence's first word, a
# party of a contract, a preposition ("Contractor Acme Ltd", "between Acme Ltd").
_NOT_START = (
    r"(?i:the|a|an|and|or|between|by|with|from|to|for|of|at|in|on|as|is|was|this|that|"
    r"contractor|customer|client|supplier|buyer|seller|tenant|landlord|lessor|lessee|"
    r"party|parties|employer|employee|company|vendor|purchaser|licensor|licensee|"
    r"borrower|lender|agent|principal|yesterday|today|dear|mr|mrs|ms|dr|"
    r"и|в|на|с|по|от|для|между|заказчик|исполнитель|поставщик|покупатель|продавец|"
    r"арендатор|арендодатель|компания|клиент|сторона|банк)(?![\p{L}])"
)
# A legal form is never a word of a name: "ТОО Альфа и ТОО «Бета»" are two organizations.
_FORM_WORD = (
    rf"(?:{_alternatives((*_QUOTED_BEFORE, *_AFTER_KK))})(?![\p{{L}}\d])"
    rf"|(?:{_AFTER_EN_PATTERN})(?:(?<=\.)|(?![\p{{L}}\d]))"
)
_TOKEN = (
    rf"(?!{_NOT_NAME})(?!{_FORM_WORD})(?:\p{{Lu}}[\p{{L}}\p{{M}}\d'’.-]*+|\d++[\p{{L}}\d-]*+)"
    r"(?<![.-])"
)
_JOIN = rf"(?:{_SP}+(?:&|and|of|и|мен|und|et|de){_SP}+|{_SP}+)"
_BARE_AFTER_FORM = rf"(?P<bare>{_TOKEN}(?:{_JOIN}{_TOKEN}){{0,3}})"
_BARE_BEFORE_FORM = rf"(?P<bare>(?!{_NOT_START}){_TOKEN}(?:{_JOIN}{_TOKEN}){{0,4}})"
_B = r"(?<![\p{L}\d])"
# The start of a name: not inside a word, nor in a chain of words with hyphens or dots
# ("А-Б-В"), where every word would be tried as a start.
_NAME_START = r"(?<![\p{L}\p{M}\d'’.-])"
_E = r"(?![\p{L}\d])"

_PATTERNS = tuple(
    regex.compile(pattern, regex.VERSION1)
    for pattern in (
        # a form (abbreviated or full), then the quoted name
        rf"{_B}(?P<form>(?:{_alternatives(_QUOTED_BEFORE)}){_PHV}|(?i:{_FULL}))"
        rf"(?:{_SP}+\p{{Lu}}{{2,5}})?{_SP}*{_QUOTED}",
        # the quoted name, then the form: Kazakh, and "Gamma" LLP
        rf"{_QUOTED}{_SP}*(?P<form>(?:{_alternatives(_AFTER_KK)}|LLP|LLC|JSC|Ltd\.?)"
        rf"{_E}|(?i:{'|'.join(_FULL_KK)}))",
        # a form that is never anything else, then a capitalised name
        rf"{_B}(?P<form>{_alternatives(_STRONG_BEFORE)}){_SP}+{_BARE_AFTER_FORM}",
        # a capitalised name, then an English or European form
        rf"{_NAME_START}{_BARE_BEFORE_FORM},?{_SP}+(?P<form>{_AFTER_EN_PATTERN})"
        r"(?:(?<=\.)|(?![\p{L}\d]))",
        # a line that is a name, a comma and a form, as job sites and registries write
        # it ("Центр цифровых решений, ТОО"): the name may have lower-case words. After a
        # label the name begins behind its colon ("Работодатель: Ромашка, ТОО").
        rf"(?:(?:^|(?<=\n)){_SP}*|(?<=:{_SP}+))(?!{_NOT_START})(?!{_NOT_NAME})"
        rf"(?P<bare>\p{{Lu}}[^\r\n,:«»\"“”„\[\]█]{{1,80}}?),{_SP}*"
        rf"(?P<form>{_alternatives(_STRONG_BEFORE)}){_SP}*(?=\r?\n|$)",
    )
)


_FORM_ONLY = regex.compile(
    rf"(?:{_alternatives((*_QUOTED_BEFORE, *_AFTER_KK))}|{_AFTER_EN_PATTERN}|(?i:{_FULL}))",
    regex.VERSION1,
)
# The dot of "Ltd." that ends a sentence: at the end of a line or before a capital.
_SENTENCE_END = regex.compile(r"(?:[^\S\r\n]*(?:[\r\n]|$)|[^\S\r\n]+\p{Lu})", regex.VERSION1)


def is_legal_form(value: str) -> bool:
    """Whether ``value`` is a legal form and nothing else ("ТОО", "АО", "LLC")."""
    return _FORM_ONLY.fullmatch(value.strip()) is not None


@dataclass(frozen=True, slots=True)
class FoundOrganization:
    start: int
    end: int
    name: str  # without its form and quotes
    form: str
    quoted: bool


def find_organizations(text: str, *, quoted_only: bool = False) -> list[FoundOrganization]:
    """The organizations of ``text``, without overlaps: the earliest first, and of two at
    one place the longer. ``quoted_only``: only those with a quoted name."""
    found: list[FoundOrganization] = []
    for pattern in _PATTERNS:
        for match in pattern.finditer(text):
            group = next(g for g in _NAME_GROUPS if g in match.re.groupindex and match.group(g))
            name = match.group(group).strip()
            if not any(c.isalpha() for c in name) or (quoted_only and group == "bare"):
                continue
            end, form = match.end(), match.group("form")
            # "… with Redwood Harbor Ltd." ends the sentence: its dot is the sentence's.
            if (
                group == "bare"
                and form.endswith(".")
                and "." not in form[:-1]
                and _SENTENCE_END.match(text, end)
            ):
                end, form = end - 1, form[:-1]
            found.append(FoundOrganization(match.start(), end, name, form, group != "bare"))
    found.sort(key=lambda f: (f.start, -(f.end - f.start)))
    chosen: list[FoundOrganization] = []
    for organization in found:
        if not chosen or organization.start >= chosen[-1].end:
            chosen.append(organization)
    return chosen


class OrganizationRecognizer(DeterministicRecognizer):
    ENTITY = ORGANIZATION
    CONTEXT: ClassVar[tuple[str, ...]] = ()
    # A legal form with a quoted name; with a name of capitalised words, a little less.
    SCORE: ClassVar[float] = 0.85
    BARE_SCORE: ClassVar[float] = 0.75

    def __init__(self, supported_language: str = "en", *, quoted_only: bool = False) -> None:
        """``quoted_only`` is for verification, which scans an output whose text nodes
        are joined: only a legal form with a quoted name."""
        self.quoted_only = quoted_only
        super().__init__(supported_language=supported_language)

    def find(self, text: str) -> Iterable[Candidate]:
        for organization in find_organizations(text, quoted_only=self.quoted_only):
            if organization.quoted:
                yield Candidate(
                    organization.start,
                    organization.end,
                    self.SCORE,
                    True,
                    "organization: legal form and quoted name",
                )
            else:
                yield Candidate(
                    organization.start,
                    organization.end,
                    self.BARE_SCORE,
                    False,
                    "organization: legal form and name",
                )


# --- placeholder key -----------------------------------------------------------------

# Forms that are one legal form in several languages.
_FAMILIES: tuple[tuple[str, regex.Pattern[str]], ...] = tuple(
    (family, regex.compile(pattern, regex.IGNORECASE | regex.VERSION1))
    for family, pattern in (
        (
            "llp",
            r"тоо|жшс|llp|товарищест\p{L}*\s+с\s+ограниченной\s+ответственностью|"
            r"жауапкершілігі\s+шектеулі\s+серіктест\p{L}*|limited\s+liability\s+partnership",
        ),
        (
            "nao",
            r"нао|кеақ|некоммерческ\p{L}*\s+акционерн\p{L}*\s+обществ\p{L}*|"
            r"коммерциялық\s+емес\s+акционерлік\s+қоғам\p{L}*",
        ),
        ("pjsc", r"пао|pjsc|публичн\p{L}*\s+акционерн\p{L}*\s+обществ\p{L}*"),
        (
            "jsc",
            r"ао|ақ|jsc|акционерн\p{L}*\s+обществ\p{L}*|акционерлік\s+қоғам\p{L}*|"
            r"joint[\s-]stock\s+company",
        ),
        ("ooo", r"ооо|обществ\p{L}*\s+с\s+ограниченной\s+ответственностью"),
        ("ie", r"ип|жк|ie|индивидуальн\p{L}*\s+предпринимател\p{L}*|жеке\s+кәсіпкер\p{L}*"),
        ("llc", r"llc|l\.l\.c\.|limited\s+liability\s+company"),
        ("ltd", r"ltd\.?|limited"),
        ("inc", r"inc\.?|incorporated"),
        ("corp", r"corp\.?|corporation"),
    )
)
_QUOTES = str.maketrans("", "", '«»"“”„')


def _family(form: str) -> str:
    form = " ".join(form.split())
    for family, pattern in _FAMILIES:
        if pattern.fullmatch(form):
            return family
    return form.casefold().replace(".", "").replace(" ", "")


def _name_key(name: str) -> str:
    name = unicodedata.normalize("NFKC", name).translate(_QUOTES)
    return " ".join(name.casefold().replace("ё", "е").split())


def organization_key(text: str) -> str:
    """``family|name``: "ТОО «Альфа»", "«Альфа» ЖШС", "ЖШС "Альфа"" are ``llp|альфа``. A
    text without a legal form (a name found elsewhere in the document, a cell under a
    "Компания" header) is ``|name``; placeholders link it to the one organization of
    that name (:mod:`engine.core.anonymization.placeholders`)."""
    found = find_organizations(text)
    if len(found) == 1 and found[0].start <= 1 and found[0].end >= len(text.rstrip()) - 1:
        return f"{_family(found[0].form)}|{_name_key(found[0].name)}"
    return f"|{_name_key(text)}"


def same_organization(first_key: str, second_key: str) -> bool:
    """Two keys of one organization: equal, or one without a form and the same name."""
    if first_key == second_key:
        return True
    first_form, _, first_name = first_key.partition("|")
    second_form, _, second_name = second_key.partition("|")
    return first_name == second_name and not (first_form and second_form)


def organization_name(text: str) -> str | None:
    """The name of an organization value without its form, as written, or ``None``."""
    found = find_organizations(text)
    return found[0].name if len(found) == 1 else None
