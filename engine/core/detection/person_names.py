"""Person names in their grammatical forms: who a name is, and how else it is written.

Rules, not a dictionary (Phase 4, step 3; the owner chose rules over pymorphy3 and its
CC BY-SA dictionary). Names decline regularly enough for documents:

* Russian surnames in -ов / -ев / -ин / -ын, -ский / -цкий, their feminine forms, other
  surnames ending in a consonant (a man's declines, a woman's does not), -ко / -их / -ых
  (never decline);
* Russian first names by their ending (a consonant, -й, -ий, -ь, -а, -я, -ия, -ья), with
  the fleeting vowels of Павел, Лев, Пётр; a woman's name ending in a consonant
  (Айгерим, Асем) does not decline;
* patronymics in -ович / -евич / -ич and -овна / -евна / -ична, and Kazakh ones in
  -ұлы / -қызы;
* Kazakh case endings on the last word of a name ("Сәрсенбаевтың", "Асқарға").

:func:`readings` turns the text of one name into its possible readings: surname, first
name and patronymic in the nominative, initials, sex. The words of a Russian name agree
in case and sex, which removes most ambiguity: "Сапарова Ержана Болатовича" is a man in
the genitive; "Есенова Ақмарал Жәнібекқызы" a woman. :func:`same_person` compares two
readings; :func:`other_forms` lists the forms of a name to look for elsewhere.

Kazakh letters are folded to their Russian counterparts in the keys (Сәрсенбаев and
Сарсенбаев compare equal); other transliteration is step 4.
"""

from __future__ import annotations

import functools
import itertools
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

import regex

from engine.core.kazakh_latin import (
    is_kazakh_latin,
    is_latin_script,
    kazakh_latin_version,
    to_cyrillic,
    to_latin,
)

__all__ = [
    "NameReading",
    "compatible",
    "kazakh_forms",
    "other_forms",
    "readings",
    "same_person",
    "skeleton",
    "surname_forms",
]

Sex = Literal["m", "f"]
CASES = ("nom", "gen", "dat", "acc", "ins", "prep")

# A paradigm: (nominative ending, sex or None for either, endings by case in CASES order).
Paradigm = tuple[str, Sex | None, tuple[str, ...]]


def _paradigm(nominative: str, sex: Sex, stem: str, endings: str) -> Paradigm:
    """``endings``: the case endings after ``stem``, in CASES order; ``-`` for none."""
    return nominative, sex, tuple(stem + e.strip("-") for e in endings.split())


_SURNAMES: tuple[Paradigm, ...] = (
    *(_paradigm(s, "m", s, "- а у а ым е") for s in ("ов", "ев", "ёв", "ин", "ын")),
    *(_paradigm(s + "а", "f", s, "а ой ой у ой ой") for s in ("ов", "ев", "ёв", "ин", "ын")),
    *(_paradigm(s + "ий", "m", s, "ий ого ому ого им ом") for s in ("ск", "цк")),
    *(_paradigm(s + "ая", "f", s, "ая ой ой ую ой ой") for s in ("ск", "цк")),
)
_INDECLINABLE_SURNAME = regex.compile(r"(?:ко|их|ых|аго|яго|ово|ди|ли|ни|ри|ти)$")

_HARD_MALE: Paradigm = ("", "m", ("", "а", "у", "а", "ом", "е"))
_HUSHING_MALE: Paradigm = ("", "m", ("", "а", "у", "а", "ем", "е"))
_SOFT_MALE: tuple[Paradigm, ...] = (
    ("ий", "m", ("ий", "ия", "ию", "ия", "ием", "ии")),
    ("й", "m", ("й", "я", "ю", "я", "ем", "е")),
    ("ь", "m", ("ь", "я", "ю", "я", "ем", "е")),
)
_FEMININE: tuple[Paradigm, ...] = (
    ("ия", "f", ("ия", "ии", "ии", "ию", "ией", "ии")),
    ("ья", "f", ("ья", "ьи", "ье", "ью", "ьей", "ье")),
    ("я", "f", ("я", "и", "е", "ю", "ей", "е")),
)
# -а: "ы" in the genitive, "и" after г к х ж ш ч щ; "ой", "ей" after ж ш ч щ ц.
_A_HARD: Paradigm = ("а", None, ("а", "ы", "е", "у", "ой", "е"))
_A_SOFT: Paradigm = ("а", None, ("а", "и", "е", "у", "ой", "е"))
_A_HUSHING: Paradigm = ("а", None, ("а", "и", "е", "у", "ей", "е"))
_MALE_IN_A = frozenset(
    {"никита", "илья", "фома", "кузьма", "лука", "савва", "данила", "гаврила", "мустафа"}
)
# Fleeting vowels: the stem of the other cases.
_FLEETING = {"павел": "павл", "лев": "льв", "пётр": "петр", "петр": "петр"}

_PATRONYMICS: tuple[Paradigm, ...] = (
    ("ич", "m", ("ич", "ича", "ичу", "ича", "ичем", "иче")),
    ("на", "f", ("на", "ны", "не", "ну", "ной", "не")),
)
# A patronymic in any case: Сергеевич, -а, -у, -ем, -е; Сергеевна, -ы, -е, -у, -ой.
_PATRONYMIC_FORM = regex.compile(r"(?:(?:ов|ев|ь)?ич(?:а|у|ем|е)?|(?:ов|ев|ич)н(?:а|ы|е|у|ой))$")
_PATRONYMIC_LEMMA = regex.compile(r"(?:ович|евич|ич|овна|евна|ична)$")
# What a patronymic is compared by: the father's name ("Асхатович", "Асхатовна",
# "Асхатұлы" -> "асхат"), folded.
_FATHER = regex.compile(r"(?:ович|евич|овна|евна|инична|ична|ич|улы|кызы)$")
_KAZAKH_PATRONYMIC = regex.compile(r"^(\p{L}{2,}?)(ұлы|улы|қызы|кызы)$")

# Kazakh case endings, longest first; the remainder is the nominative.
_KAZAKH_ENDINGS = tuple(
    sorted(
        {
            "ның", "нің", "дың", "дің", "тың", "тің", "ға", "ге", "қа", "ке", "на", "не",
            "ны", "ні", "ды", "ді", "ты", "ті", "да", "де", "та", "те", "нда", "нде", "дан",
            "ден", "тан", "тен", "нан", "нен", "ндан", "нден", "мен", "бен", "пен", "ын", "ін",
            "н",
        },
        key=len,
        reverse=True,
    )
)  # fmt: skip
_KAZAKH_ONLY = frozenset("әғқңөұүһі")
_FRONT_VOWELS = frozenset("әеөүіи")
_BACK_VOWELS = frozenset("аоұыуяё")
_VOWELS = _FRONT_VOWELS | _BACK_VOWELS | frozenset("э")
_NASALS = frozenset("мнң")
_SONORANTS = frozenset("лрйуwжз")
_KAZAKH_LETTERS = str.maketrans("әғқңөұүһі", "агкноуухи")

_INITIAL = regex.compile(r"\p{Lu}\.")
_INITIALS = regex.compile(r"^(?:\p{Lu}\.\s?)+$")
_WORD = regex.compile(r"\p{L}[\p{L}'’-]*")
_POSSESSIVE = regex.compile(r"['’]s$")


def fold(text: str) -> str:
    """The form names are compared in: case-folded, ё -> е, Kazakh letters folded."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return text.translate(_KAZAKH_LETTERS)


@dataclass(frozen=True, slots=True)
class NameReading:
    """One way to read a name. Lemmas are :func:`fold` ed nominatives."""

    surname: str | None = None
    given: str | None = None
    given_initial: str | None = None
    patronymic: str | None = None  # the father's name it is made of: "асхат"
    patronymic_initial: str | None = None
    sex: Sex | None = None
    case: str | None = None  # Russian case the words agree in; None if unknown

    @property
    def complete(self) -> bool:
        """A surname with a first name or its initial: enough to tell people apart."""
        return self.surname is not None and (
            self.given is not None or self.given_initial is not None
        )


@dataclass(frozen=True, slots=True)
class _Analysis:
    lemma: str  # original letters, nominative
    sex: Sex | None
    case: str | None  # None: any case (indeclinable, or a Kazakh form)
    paradigm: Paradigm | None  # to inflect it again; None: does not decline


def _analyses(word: str, paradigms: Iterable[Paradigm]) -> list[_Analysis]:
    lower = word.lower()
    found = []
    for paradigm in paradigms:
        nominative, sex, endings = paradigm
        for case, ending in zip(CASES, endings, strict=True):
            if ending and not lower.endswith(ending):
                continue
            stem = word[: len(word) - len(ending)] if ending else word
            if len(stem) < 2:
                continue
            lemma = stem + nominative
            found.append(_Analysis(lemma, sex, case, paradigm))
    return found


def _given_paradigms(lemma: str) -> list[Paradigm]:
    lower = lemma.lower()
    if lower.endswith("ия"):
        return [_FEMININE[0]]
    if lower.endswith("ья"):
        return [("ья", "m" if lower in _MALE_IN_A else "f", _FEMININE[1][2])]
    if lower.endswith("я"):
        return [("я", "m" if lower in _MALE_IN_A else "f", _FEMININE[2][2])]
    if lower.endswith("а"):
        stem_end = lower[-2:-1]
        base = _A_HUSHING if stem_end in "жшчщц" else _A_SOFT if stem_end in "гкх" else _A_HARD
        return [(base[0], "m" if lower in _MALE_IN_A else "f", base[2])]
    if lower.endswith("ий"):
        return [_SOFT_MALE[0]]
    if lower.endswith("й"):
        return [_SOFT_MALE[1]]
    if lower.endswith("ь"):
        return [_SOFT_MALE[2]]
    if lower[-1:] in "жшчщц":
        return [_HUSHING_MALE]
    return [_HARD_MALE]


def _given_analyses(word: str) -> list[_Analysis]:
    """A first name: every nominative it can be a form of, and the case."""
    found: list[_Analysis] = []
    lower = word.lower()
    for nominative, stem in _FLEETING.items():
        for case, ending in zip(CASES, _HARD_MALE[2], strict=True):
            form = (stem if case != "nom" else nominative) + ending
            if lower == form:
                lemma = word[0] + nominative[1:]
                found.append(_Analysis(lemma, "m", case, _HARD_MALE))
    # Candidates: the word as a nominative, and every ending stripped.
    candidates = {word}
    for _, _, endings in (*_SOFT_MALE, *_FEMININE, _A_HARD, _A_SOFT, _A_HUSHING, _HARD_MALE):
        for ending in endings:
            if ending and lower.endswith(ending) and len(word) - len(ending) >= 2:
                stem = word[: len(word) - len(ending)]
                for nominative in ("", "а", "я", "ия", "ья", "й", "ий", "ь"):
                    candidates.add(stem + nominative)
    # Not names: the stems of Павел, Лев (Павл, Льв, Льва).
    fleeting = {stem for stem in _FLEETING.values() if stem != "петр"}
    candidates = {c for c in candidates if c.lower() not in fleeting | {"льва", "львя"}}
    for lemma in candidates:
        for paradigm in _given_paradigms(lemma):
            for analysis in _analyses(word, [paradigm]):
                if analysis.lemma.lower() == lemma.lower():
                    found.append(analysis)
    # A woman's name ending in a consonant, -ь, -е, -и or -о does not decline (Айгерим,
    # Айгуль, Сауле). -у, -ы, -ю, -ии, -ьи are case endings of names that do.
    if lower[-1:] not in "аяйуыю" and not lower.endswith(("ии", "ьи")):
        found.append(_Analysis(word, "f", None, None))
    return found


def _surname_analyses(word: str) -> list[_Analysis]:
    lower = word.lower()
    if _INDECLINABLE_SURNAME.search(lower):
        return [_Analysis(word, None, None, None)]
    found = _analyses(word, _SURNAMES)
    if found:
        return found
    # Another surname: a man's declines like a noun (Ким, Кима; Цой, Цоя), a woman's not.
    found = [a for a in _given_analyses(word) if a.sex == "m" or a.paradigm is None]
    return [*found, _Analysis(word, "f", None, None)]


def _patronymic_analyses(word: str) -> list[_Analysis]:
    kazakh = _kazakh_patronymic(word)
    if kazakh is not None:
        return [kazakh]
    return [a for a in _analyses(word, _PATRONYMICS) if _PATRONYMIC_LEMMA.search(a.lemma.lower())]


def _kazakh_patronymic(word: str) -> _Analysis | None:
    lower = word.lower()
    for ending in ("", *_KAZAKH_ENDINGS):
        base = lower[: len(lower) - len(ending)] if ending else lower
        match = _KAZAKH_PATRONYMIC.match(base)
        if match:
            sex: Sex = "f" if match.group(2) in ("қызы", "кызы") else "m"
            return _Analysis(word[: len(base)], sex, None, None)
    return None


def kazakh_forms(word: str) -> set[str]:
    """The word with each Kazakh case ending, by vowel harmony and its last sound:
    genitive, dative, accusative, locative, ablative, instrumental ("Сәрсенбаевтың",
    "Асқарға", "Ержанмен")."""
    lower = word.lower()
    # A Russian -ев suffix does not count: "Сәрсенбаевтың", but "Әлиевке".
    root = lower[:-2] if lower.endswith("ев") else lower
    vowels = [c for c in root if c in _FRONT_VOWELS or c in _BACK_VOWELS]
    back = not vowels or vowels[-1] in _BACK_VOWELS
    last = lower[-1:]
    vowel = last in _VOWELS and last != "у"
    nasal, sonorant = last in _NASALS, last in _SONORANTS
    voiced = vowel or nasal or sonorant

    def harmony(back_ending: str, front_ending: str) -> str:
        return back_ending if back else front_ending

    gen = ("н" if vowel or nasal else "д" if sonorant else "т") + harmony("ың", "ің")
    dat = harmony("ға", "ге") if voiced else harmony("қа", "ке")
    acc = ("н" if vowel else "д" if nasal or sonorant else "т") + harmony("ы", "і")
    loc = ("д" if voiced else "т") + harmony("а", "е")
    abl = ("н" if nasal else "д" if vowel or sonorant else "т") + harmony("ан", "ен")
    ins = "бен" if last in "жз" else "мен" if voiced else "пен"
    return {word + ending for ending in (gen, dat, acc, loc, abl, ins)}


def _kazakh_split(word: str) -> list[tuple[str, str]]:
    """(stem, ending) for each Kazakh case ending the word may have."""
    lower = word.lower()
    return [
        (word[: len(word) - len(ending)], ending)
        for ending in _KAZAKH_ENDINGS
        if lower.endswith(ending) and len(word) - len(ending) >= 3
    ]


def _kazakh_stripped(word: str) -> list[str]:
    """The word without a Kazakh case ending, for each ending it may have."""
    return [stem for stem, _ in _kazakh_split(word)]


def _is_patronymic(word: str) -> bool:
    lower = word.lower()
    if _kazakh_patronymic(word) is not None:
        return True
    return bool(_PATRONYMIC_FORM.search(lower))


def _role_analyses(word: str, role: str, last: bool) -> list[_Analysis]:
    analyse = {
        "surname": _surname_analyses,
        "given": _given_analyses,
        "patronymic": _patronymic_analyses,
    }[role]
    found = analyse(word)
    if not last or role == "patronymic":
        return found
    # Kazakh: the ending goes on the last word only, and the words before it stay in
    # the nominative ("Нұрланова Балжанға" is a woman).
    kazakh: list[_Analysis] = []
    unambiguous = False
    for stem, ending in _kazakh_split(word):
        for analysis in analyse(stem):
            if analysis.case not in ("nom", None):
                continue
            kazakh_letter = bool(set(ending) & _KAZAKH_ONLY)
            if role == "surname" and analysis.paradigm not in _SURNAMES and not kazakh_letter:
                # Kazakh surnames are -ов / -ев / -ин; "Калинина" is not Калини, but
                # "Кимнің" is Ким.
                continue
            kazakh.append(_Analysis(analysis.lemma, analysis.sex, "nom", analysis.paradigm))
            # A Kazakh letter in the ending, or a surname stem: no Russian form is left.
            # (Not any Kazakh letter: "Ақерке" is a name, not Ақер with an ending.)
            unambiguous |= role == "surname" or kazakh_letter
    if unambiguous:
        found = [a for a in found if a.paradigm in _SURNAMES]
    return found + kazakh


def _layouts(words: list[str], initials: list[str], before: bool, comma: bool) -> list[list[str]]:
    """The roles the words can have, in order."""
    if comma and len(words) == 2:
        return [["surname", "given"]]  # "Bennett, Laura"
    if initials:
        if len(words) == 1:
            return [["surname"]]
        if len(words) == 2:
            return [["given", "surname"]]  # "Robert J. Miller"
        return []
    patronymic = [_is_patronymic(w) for w in words]
    if len(words) == 3:
        if patronymic[2]:
            return [["surname", "given", "patronymic"], ["given", "surname", "patronymic"]]
        if patronymic[1]:
            return [["given", "patronymic", "surname"]]
        return [["given", "given", "surname"]]  # "Mary Ann Smith"
    if len(words) == 2:
        if patronymic[1]:
            return [["given", "patronymic"]]
        return [["surname", "given"], ["given", "surname"]]
    if len(words) == 1:
        return [["surname"], ["given"]]
    return []


def _surname_shape(word: str) -> int:
    """2: a form of an -ов / -ев / -ский / -цкий surname; 1: of an -ин / -ын one (also
    first names: Валентин, Марина); 0: neither."""
    best = 0
    lower = word.lower()
    for stripped in (lower, *(w.lower() for w in _kazakh_stripped(word))):
        for nominative, _, endings in _SURNAMES:
            if any(stripped.endswith(e) for e in endings):
                best = max(best, 1 if nominative.startswith(("ин", "ын")) else 2)
    return best


def _likely_layouts(
    words: list[str], initials: list[str], before: bool, comma: bool
) -> list[list[str]]:
    """The layouts whose surname slot holds the most surname-shaped words."""
    layouts = _layouts(words, initials, before, comma)
    if len(layouts) < 2:
        return layouts

    def score(layout: list[str]) -> int:
        signs = {"surname": 1, "given": -1}
        return sum(
            signs.get(role, 0) * _surname_shape(word)
            for word, role in zip(words, layout, strict=True)
        )

    best = max(score(layout) for layout in layouts)
    return [layout for layout in layouts if score(layout) == best]


def readings(text: str) -> list[NameReading]:
    """Every consistent reading of the name ``text``; empty if it is not shaped like one.

    A Kazakh name in Latin letters ("Zarına Toqtarovanyń") is read in its Cyrillic
    transliteration, endings and all; another Latin name as it is.
    """
    text = _in_cyrillic(_POSSESSIVE.sub("", text.strip()))
    comma = "," in text
    initials = [m.group()[0] for m in _INITIAL.finditer(text)]
    without = _INITIAL.sub(" ", text)
    words = _WORD.findall(without)
    if not words or len(words) > 3 or any(not w[0].isupper() for w in words):
        return []
    before = bool(initials) and text.lstrip()[:2] == initials[0] + "."
    result: set[NameReading] = set()
    for layout in _likely_layouts(words, initials, before, comma):
        per_word = [
            _role_analyses(word, role, last=index == len(words) - 1)
            for index, (word, role) in enumerate(zip(words, layout, strict=True))
        ]
        for combination in itertools.product(*per_word):
            reading = _combine(layout, combination, initials)
            if reading is not None:
                result.add(reading)
    return sorted(result, key=_reading_order)


def _combine(
    layout: list[str], analyses: tuple[_Analysis, ...], initials: list[str]
) -> NameReading | None:
    sexes = {a.sex for a in analyses if a.sex is not None}
    cases = {a.case for a in analyses if a.case is not None}
    if len(sexes) > 1 or len(cases) > 1:
        return None  # the words of a name agree in sex and case
    parts: dict[str, str] = {}
    for role, analysis in zip(layout, analyses, strict=True):
        if role in parts:  # "Mary Ann": the first given name identifies
            continue
        parts[role] = fold(analysis.lemma)
    given_initial = initials[0].casefold() if initials else None
    patronymic_initial = initials[1].casefold() if len(initials) > 1 else None
    if "patronymic" in parts:
        patronymic_initial = parts["patronymic"][0]
    if "given" in parts:
        given_initial = parts["given"][0]
    return NameReading(
        surname=parts.get("surname"),
        given=parts.get("given"),
        given_initial=fold(given_initial) if given_initial else None,
        patronymic=_FATHER.sub("", parts["patronymic"]) if "patronymic" in parts else None,
        patronymic_initial=fold(patronymic_initial) if patronymic_initial else None,
        sex=next(iter(sexes)) if sexes else None,
        case=next(iter(cases)) if cases else None,
    )


def _reading_order(reading: NameReading) -> tuple[str, ...]:
    return tuple(str(getattr(reading, name) or "") for name in NameReading.__slots__)


def compatible(a: NameReading, b: NameReading) -> bool:
    """Nothing in ``a`` and ``b`` disagrees: surname, sex, first name, patronymic and
    their initials, where both have them. Names compare by :func:`skeleton`: one name in
    Kazakh, Russian and Latin spelling is one."""
    if a.sex and b.sex and a.sex != b.sex:
        return False
    pairs = (
        (a.surname, b.surname),
        (a.given, b.given),
        (a.given_initial, b.given_initial),
        (a.patronymic, b.patronymic),
        (a.patronymic_initial, b.patronymic_initial),
    )
    return all(x is None or y is None or skeleton(x) == skeleton(y) for x, y in pairs)


def same_person(a: NameReading, b: NameReading) -> bool:
    """Could ``a`` and ``b`` name the same person? Nothing in them may disagree, and they
    share a surname or a first name."""
    if not compatible(a, b):
        return False
    shared_surname = a.surname is not None and b.surname is not None
    shared_given = a.given is not None and b.given is not None
    return shared_surname or shared_given


# --- Spellings ------------------------------------------------------------------------

# Cyrillic, after fold(): the sound each letter stands for, in plain Latin letters.
_SKELETON_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z",
    "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "iu", "я": "ia",
}  # fmt: skip
# Latin letters of the Kazakh alphabets and of passports, to the same plain letters.
_SKELETON_LATIN = {
    "ä": "a", "á": "a", "ğ": "g", "ǵ": "g", "ñ": "n", "ń": "n", "ö": "o", "ó": "o",
    "ū": "u", "ü": "u", "ú": "u", "ý": "u", "ş": "sh", "ı": "i", "é": "e", "j": "zh",
    "q": "k", "y": "i", "c": "ts", "x": "ks", "w": "u",
}  # fmt: skip
_SKELETON_RULES = (
    (regex.compile(r"tsh"), "ch"),  # 2021 "tş"
    (regex.compile(r"(?<![kzsc])h"), "kh"),  # 2021 "h" for х
    (regex.compile(r"i+e"), "e"),  # "Yerlan", "Sarsenbayev", "Grigoryev": е, ье
    (regex.compile(r"i+"), "i"),  # "Daniiar", "Daniyar", "Данияр"
    (regex.compile(r"ui(?=[^aeiou])"), "u"),  # "Бауыржан", "Bauyrzhan", "Бауржан"
)


@functools.lru_cache(maxsize=4096)
def skeleton(value: str) -> str:
    """The plain-letter skeleton a name is compared by, whatever its alphabet:
    "Сәрсенбаев", "Сарсенбаев", "Särsenbaev" and "Sarsenbayev" share "sarsenbaev";
    "Рахымов" and "Rakhimov", "Бауыржан" and "Baurzhan", "Гүлнара" and "Гульнара" too.
    It is looser than the spellings, never used to write anything."""
    lower = regex.sub(r"\p{Mn}", "", fold(value))  # "İ" folds to "i" and a dot
    out = []
    for char in lower:
        out.append(_SKELETON_CYRILLIC.get(char, _SKELETON_LATIN.get(char, char)))
    result = "".join(out)
    for pattern, replacement in _SKELETON_RULES:
        result = pattern.sub(replacement, result)
    return result


def _in_cyrillic(text: str) -> str:
    """A Kazakh or Russian name in Latin letters, in Cyrillic; any other text as it is.

    Kazakh Latin letters tell a Kazakh name ("Särsenbaev Asqar"); a passport spelling
    ("Zhanibek Aliev", "Kenjebaev Ashat Maratuly") is told by the shape of its
    surname or patronymic in Cyrillic. "Laura Bennett" stays as it is.
    """
    if not is_latin_script(text):
        return text
    cyrillic = to_cyrillic(text).text
    if is_kazakh_latin(text):
        return cyrillic
    words = _WORD.findall(_INITIAL.sub(" ", cyrillic))
    if any(_PASSPORT_SHAPE.search(w.lower()) for w in words):
        return cyrillic
    return text


# A surname or patronymic in the nominative, as passports write them: "Aliev",
# "Kenzhebaeva", "Maratuly", "Sergeevich". Not "Steven" (Стевен).
_PASSPORT_SHAPE = regex.compile(
    r"\p{L}{2,}(?:ов|ев|ёв|ова|ева|ёва|ский|цкий|ская|цкая|улы|ұлы|кызы|қызы|ович|евич|"
    r"овна|евна|ична)$"
)


# --- Forms to look for ---------------------------------------------------------------


_CYRILLIC = regex.compile(r"\p{Cyrillic}")


def _complete_analyses(text: str) -> list[tuple[list[str], tuple[_Analysis, ...]]]:
    """The consistent analyses of a name with a surname and a first name."""
    if not any(r.complete and r.given is not None for r in readings(text)):
        return []
    words = _WORD.findall(_INITIAL.sub(" ", _POSSESSIVE.sub("", text.strip())))
    if len(words) < 2:
        return []
    found = []
    for layout in _likely_layouts(words, [], False, "," in text):
        per_word = [
            _role_analyses(word, role, last=index == len(words) - 1)
            for index, (word, role) in enumerate(zip(words, layout, strict=True))
        ]
        for combination in itertools.product(*per_word):
            if _combine(layout, combination, []) is not None:
                found.append((layout, combination))
    return found


def other_forms(text: str) -> set[str]:
    """Other ways the name ``text`` is written in a document: its cases, with initials.

    Only for a name with a surname and a first name (and maybe a patronymic): a shorter
    name has too many readings to spread its forms safely. A name in Latin letters does
    not decline; only its initials forms are given ("L. Bennett").
    """
    forms: set[str] = set()
    if _in_cyrillic(text) != text:  # Kazakh in Latin letters: the forms, written back
        version = kazakh_latin_version(text)
        forms = {to_latin(f, version).text for f in other_forms(_in_cyrillic(text))}
        forms.discard(text)
        return forms
    if not _CYRILLIC.search(text):
        words = _WORD.findall(_POSSESSIVE.sub("", text.strip()))
        if len(words) == 2 and "," not in text and not _INITIAL.search(text):
            forms.add(f"{words[0][0]}. {words[1]}")
        return forms
    for layout, combination in _complete_analyses(text):
        forms |= _inflect(layout, combination)
    forms.discard(text)
    return forms


def surname_forms(text: str) -> set[str]:
    """The surname of the name ``text`` in its other cases, alone: "Сапарову",
    "Сапаровым", "Сапаровтың" after "Сапаров Ержан". Only -ов / -ев / -ин / -ын /
    -ский / -цкий surnames, which are seldom anything else."""
    forms: set[str] = set()
    if _in_cyrillic(text) != text:
        version = kazakh_latin_version(text)
        return {to_latin(f, version).text for f in surname_forms(_in_cyrillic(text))}
    if not _CYRILLIC.search(text):
        return forms
    for layout, combination in _complete_analyses(text):
        for role, analysis in zip(layout, combination, strict=True):
            if role != "surname" or analysis.paradigm not in _SURNAMES:
                continue
            forms.update(_form(analysis, case) for case in CASES)
            forms |= kazakh_forms(_form(analysis, "nom"))
    return forms


def _form(analysis: _Analysis, case: str) -> str:
    if analysis.paradigm is None:
        return analysis.lemma
    nominative, _, endings = analysis.paradigm
    lemma = analysis.lemma
    stem = lemma[: len(lemma) - len(nominative)] if nominative else lemma
    lower = lemma.lower()
    if lower in _FLEETING and case != "nom":
        stem = lemma[0] + _FLEETING[lower][1:]
    return stem + endings[CASES.index(case)]


def _inflect(layout: list[str], analyses: tuple[_Analysis, ...]) -> set[str]:
    roles: dict[str, _Analysis] = {}
    for role, analysis in zip(layout, analyses, strict=True):
        roles.setdefault(role, analysis)
    surname, given = roles.get("surname"), roles.get("given")
    patronymic = roles.get("patronymic")
    if surname is None or given is None:
        return set()
    forms: set[str] = set()
    for case in CASES:
        s, g = _form(surname, case), _form(given, case)
        p = _form(patronymic, case) if patronymic else None
        initials = g[0] + "." + (p[0] + "." if p else "")
        spaced = g[0] + "." + (" " + p[0] + "." if p else "")
        full = [f"{s} {g} {p}", f"{g} {p} {s}"] if p else [f"{s} {g}", f"{g} {s}"]
        forms.update(full)
        forms.update({f"{s} {initials}", f"{initials} {s}", f"{spaced} {s}", f"{g[0]}. {s}"})
    # Kazakh: the ending on the last word ("Асқар Сәрсенбаевтың", "Сәрсенбаев Асқарға").
    s, g = _form(surname, "nom"), _form(given, "nom")
    p = _form(patronymic, "nom") if patronymic else None
    for base in [f"{g} {p} {s}", f"{s} {g} {p}"] if p else [f"{g} {s}", f"{s} {g}"]:
        forms |= kazakh_forms(base)
    return forms
