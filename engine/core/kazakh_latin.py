"""Kazakh in the Latin alphabet: telling it apart, and transliterating it both ways.

Two versions are read (Phase 4, step 4; ADR 0016):

* **2021** (the latest): ä ğ ñ ö ū ü ş, ``q`` for қ, ``j`` for ж, ``y`` for ы, ``ı`` for
  і, ``i`` for both и and й, ``h`` for х and һ, ``tş`` for ч;
* **2018** (with acute accents): á ǵ ń ó ú ý, ``ý`` for у, ``u`` for ұ, ``i`` for і,
  ``ı`` for и and й, ``sh`` and ``ch``.

They disagree on ``i`` / ``ı`` and on ``u``: a text is read by the version its letters
show (an acute letter is 2018, a 2021 letter is 2021), and by 2021 when they show
neither. Text typed without the special letters ("i" for "ı", "s" for "ş") is read as
well as it can be: the result feeds detection, it is never shown or exported.

:func:`to_cyrillic` gives the Cyrillic text with, for every Cyrillic character, the
offset of the Latin text it came from, so spans found in the Cyrillic text map back.
:func:`to_latin` goes the other way, for test data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import regex

__all__ = [
    "Transliteration",
    "is_kazakh_latin",
    "is_latin_script",
    "kazakh_latin_version",
    "to_cyrillic",
    "to_latin",
]

Version = Literal["2021", "2018"]

_MARKS_2021 = frozenset("äğñöūüşÄĞÑÖŪÜŞİı")
_MARKS_2018 = frozenset("áǵńóúýÁǴŃÓÚÝ")
# Frequent Kazakh words in Latin letters that English does not have.
_FUNCTION_WORDS = frozenset(
    {
        "jäne", "jáne", "men", "ben", "pen", "boiynşa", "boıynsha", "boyınşa", "turaly",
        "osy", "dep", "bul", "üşin", "úshin", "ushin", "bar", "joq", "emes", "keşe",
        "qazaqstan", "respublikasy", "qala", "qalasy", "köşesi", "kóshesi", "dañğyly",
        "dańǵyly", "üi", "úı", "päter", "páter",
    }
)  # fmt: skip
_LATIN_WORD = regex.compile(r"[\p{Latin}]+")
# A word with "q" not followed by "u" is not English ("quality", "request" are).
_Q_WORD = regex.compile(r"q(?!u)", regex.IGNORECASE)
# Share of Kazakh-marked words among lower-case Latin words above which text is Kazakh.
KAZAKH_WORD_RATIO = 0.2


def _marked(word: str) -> bool:
    lower = word.lower()
    return (
        bool(_MARKS_2021.intersection(word) or _MARKS_2018.intersection(word))
        or lower in _FUNCTION_WORDS
        or bool(_Q_WORD.search(lower))
    )


def is_kazakh_latin(text: str) -> bool:
    """Is ``text``, written in Latin letters, Kazakh rather than English?

    Kazakh if enough lower-case words carry a Kazakh letter (ä ğ ñ ö ū ü ş ı, á ǵ ń ó ú
    ý, a ``q`` that is not ``qu``) or are Kazakh function words ("jäne", "boiynşa").
    Capitalised words count too when they carry a Kazakh letter: a list of names
    ("Särsenbaev Asqar") has no lower-case words.
    """
    words = _LATIN_WORD.findall(text)
    if not words:
        return False
    lower = [w for w in words if w[0].islower()]
    if lower:
        marked = sum(_marked(w) for w in lower)
        capitalised = sum(1 for w in words if w[0].isupper() and _marked(w))
        return (marked + capitalised) / (len(lower) + capitalised) >= KAZAKH_WORD_RATIO
    return sum(_marked(w) for w in words) >= max(1, len(words) // 3)


# Letters of one version only: "ı" is in both (і in 2021, и in 2018), so it says nothing.
_ONLY_2021 = frozenset("äğñöūüşÄĞÑÖŪÜŞİ")
_DIGRAPHS_2018 = regex.compile(r"sh|ch", regex.IGNORECASE)


def is_latin_script(text: str) -> bool:
    """Latin letters dominate: more than twice the Cyrillic ones, as the language
    detector counts them (Latin brand names inside Cyrillic text do not)."""
    latin = cyrillic = 0
    for char in text:
        if char.isalpha():
            if "\u0400" <= char <= "\u04ff":
                cyrillic += 1
            elif regex.match(r"\p{Latin}", char):
                latin += 1
    return latin > 2 * cyrillic


def kazakh_latin_version(text: str) -> Version:
    """The version ``text`` is written in: 2018 if it has more signs of 2018 (acute
    letters, "sh", "ch") than letters of 2021 only, else 2021."""
    older = sum(c in _MARKS_2018 for c in text) + len(_DIGRAPHS_2018.findall(text))
    latest = sum(c in _ONLY_2021 for c in text)
    return "2018" if older > latest else "2021"


@dataclass(frozen=True, slots=True)
class Transliteration:
    """``text`` and, for each of its characters, the offset in the source it came
    from; ``offsets`` has one more entry, the source's length."""

    text: str
    offsets: tuple[int, ...]

    def source_span(self, start: int, end: int) -> tuple[int, int]:
        """The span of the source that ``text[start:end]`` came from."""
        if end <= start:
            return self.offsets[start], self.offsets[start]
        # The end: where the source of the last character ends, i.e. the next
        # character's source offset (a digraph "sh" is two source characters).
        return self.offsets[start], self.offsets[end]


# Latin -> Cyrillic, longest first. Lower case; case is restored per character.
_COMMON = {
    "shch": "щ", "ştş": "щ", "sh": "ш", "ch": "ч", "tş": "ч", "zh": "ж", "kh": "х",
    "a": "а", "b": "б", "c": "ц", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х",
    "j": "ж", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "қ",
    "r": "р", "s": "с", "t": "т", "v": "в", "w": "у", "x": "кс", "y": "ы", "z": "з",
    "ş": "ш", "ä": "ә", "á": "ә", "ğ": "ғ", "ǵ": "ғ", "ñ": "ң", "ń": "ң", "ö": "ө",
    "ó": "ө", "ü": "ү", "ú": "ү", "ū": "ұ", "ý": "у", "é": "е",
}  # fmt: skip
_BY_VERSION: dict[str, dict[str, str]] = {
    # "i" is и (й by position), "ı" is і, "u" is у
    "2021": {"i": "и", "ı": "і", "u": "у", "İ": "и"},
    # "ı" is и (й by position), "i" is і, "u" is ұ
    "2018": {"i": "і", "ı": "и", "u": "ұ", "İ": "и"},
}
_KEYS = sorted({*_COMMON, "i", "ı", "u", "İ"}, key=len, reverse=True)
_VOWELS = frozenset("аәеёиоөуұүыіэюяй") - {"й"}
_LETTER_AFTER_I = {"а": "я", "у": "ю", "о": "ё"}


def to_cyrillic(text: str, version: Version | None = None) -> Transliteration:
    """Kazakh Latin ``text`` in Cyrillic letters, with the offsets back to ``text``.

    Characters that are not Latin letters are kept, and so are e-mail addresses, links
    and codes mixing letters and digits. An ``и`` after a vowel and before a
    non-vowel is ``й`` ("Qairat" -> "Қайрат"); ``и`` + ``а`` / ``у`` after a vowel or
    at the start of a word is ``я`` / ``ю`` ("Daniiar" -> "Данияр").
    """
    version = version or kazakh_latin_version(text)
    table = {**_COMMON, **_BY_VERSION[version]}
    kept = _kept_as_is(text)
    out: list[str] = []
    offsets: list[int] = []
    position = 0
    while position < len(text):
        char = text[position]
        if kept[position] or not char.isalpha() or not regex.match(r"\p{Latin}", char):
            out.append(char)
            offsets.append(position)
            position += 1
            continue
        if char == "I" and version == "2021":  # the capital of ı (і); И is İ
            out.append("І")
            offsets.append(position)
            position += 1
            continue
        for key in _KEYS:
            chunk = text[position : position + len(key)]
            if chunk == key or chunk.lower() == key or (key == "İ" and chunk == "İ"):
                cyrillic = table[key]
                upper = chunk[0].isupper()
                whole_upper = upper and (len(chunk) > 1 and chunk[1:].isupper())
                for index, letter in enumerate(cyrillic):
                    out.append(letter.upper() if (upper and index == 0) or whole_upper else letter)
                    offsets.append(position)
                position += len(chunk)
                break
        else:
            out.append(char)
            offsets.append(position)
            position += 1
    _fix_iotated(out)
    # A vowel merged into я / ю / ё is "": its offset goes with it.
    pairs = [(letter, offset) for letter, offset in zip(out, offsets, strict=True) if letter]
    return Transliteration(
        "".join(letter for letter, _ in pairs), (*(offset for _, offset in pairs), len(text))
    )


# Kept in Latin letters: e-mail addresses and links, and codes of letters and digits
# ("KZ43", "996U", "A12B3C4"), which are no Kazakh words.
_AS_IS = regex.compile(r"\S*@\S+|\S*://\S+|www\.\S+|[\p{L}\d]*(?:\p{L}\d|\d\p{L})[\p{L}\d]*")


def _kept_as_is(text: str) -> list[bool]:
    kept = [False] * len(text)
    for match in _AS_IS.finditer(text):
        for index in range(match.start(), match.end()):
            kept[index] = True
    return kept


def _fix_iotated(letters: list[str]) -> None:
    """Letters of an "i" or "y" that stand for й, я, ю, ё (in place, one character for
    one; a dropped vowel becomes "", so offsets stay aligned).

    Kazakh has no vowel right after another: after a vowel, и / і (from "i", "ı") and ы
    (from a passport-style "y") are й ("Qairat", "boiynşa", "Kayrat"); before а / у / о at
    the start of a word or after a vowel they are я / ю / ё ("Daniiar", "Daniyar",
    "İana"). у / ұ / ү are not vowels for ы and і: "auyl" is ауыл, "säuır" сәуір.
    """
    for index, letter in enumerate(letters):
        lower = letter.lower()
        if lower not in ("и", "і", "ы"):
            continue
        before = next((c.lower() for c in reversed(letters[:index]) if c), " ")
        after = letters[index + 1].lower() if index + 1 < len(letters) else " "
        # у / ұ / ү are half consonants before ы and і: "auyl" is ауыл, "säuır" сәуір.
        vowels = _VOWELS if lower == "и" else _VOWELS - set("уұүыі")
        after_vowel = before in vowels
        if after in _LETTER_AFTER_I and (after_vowel or not before.isalpha()):
            replacement = _LETTER_AFTER_I[after]
            letters[index] = replacement.upper() if letter.isupper() else replacement
            letters[index + 1] = ""
        elif after_vowel:
            letters[index] = "Й" if letter.isupper() else "й"


# Cyrillic -> Latin, for test data.
_TO_LATIN: dict[str, dict[str, str]] = {
    "2021": {
        "а": "a", "ә": "ä", "б": "b", "в": "v", "г": "g", "ғ": "ğ", "д": "d", "е": "e",
        "ё": "io", "ж": "j", "з": "z", "и": "i", "й": "i", "к": "k", "қ": "q", "л": "l",
        "м": "m", "н": "n", "ң": "ñ", "о": "o", "ө": "ö", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "u", "ұ": "ū", "ү": "ü", "ф": "f", "х": "h", "һ": "h", "ц": "ts",
        "ч": "tş", "ш": "ş", "щ": "ştş", "ъ": "", "ы": "y", "і": "ı", "ь": "", "э": "e",
        "ю": "iu", "я": "ia",
    },
    "2018": {
        "а": "a", "ә": "á", "б": "b", "в": "v", "г": "g", "ғ": "ǵ", "д": "d", "е": "e",
        "ё": "ıo", "ж": "j", "з": "z", "и": "ı", "й": "ı", "к": "k", "қ": "q", "л": "l",
        "м": "m", "н": "n", "ң": "ń", "о": "o", "ө": "ó", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "ý", "ұ": "u", "ү": "ú", "ф": "f", "х": "h", "һ": "h", "ц": "s",
        "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "і": "i", "ь": "", "э": "e",
        "ю": "ıý", "я": "ıa",
    },
}  # fmt: skip
_UPPER_2021 = {"и": "İ", "й": "İ", "і": "I", "ё": "İo", "ю": "İu", "я": "İa"}
_UPPER_2018 = {"и": "I", "й": "I", "і": "I", "ё": "Io", "ю": "Iý", "я": "Ia"}


def to_latin(text: str, version: Version = "2021") -> Transliteration:
    """Cyrillic ``text`` in the Latin alphabet of ``version``, with the offsets back to
    ``text``. Other characters are kept."""
    table = _TO_LATIN[version]
    upper_forms = _UPPER_2021 if version == "2021" else _UPPER_2018
    out: list[str] = []
    offsets: list[int] = []
    for position, char in enumerate(text):
        lower = char.lower()
        latin = table.get(lower)
        if latin is None:
            out.append(char)
            offsets.append(position)
            continue
        if char.isupper():
            after = text[position + 1] if position + 1 < len(text) else ""
            before = text[position - 1] if position else ""
            # A word in capitals: "ӨТІНІШ" -> "ÖTINIŞ", "ӨТІНІШ" -> "ÓTINISH".
            whole = after.isupper() or (before.isupper() and not after.islower())
            latin = upper_forms.get(lower, latin.capitalize())
            if whole:
                latin = latin.upper()
        for letter in latin:
            out.append(letter)
            offsets.append(position)
    return Transliteration("".join(out), (*offsets, len(text)))
