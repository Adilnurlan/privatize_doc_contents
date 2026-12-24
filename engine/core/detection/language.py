"""Language detection and language-homogeneous segmentation.

Documents mix English, Russian and Kazakh, sometimes inside one paragraph. NER models are
language specific, so each block is split into sentences, every sentence gets a language,
and consecutive sentences with the same language are merged into a *run*. NER runs once
per run, with that run's model.

Detection is a deterministic script heuristic (no model, no network):

* Latin letters clearly dominate (more than twice the Cyrillic letters) -> English.
  Kazakhstani documents are full of Latin brand names and codes inside Russian or
  Kazakh sentences ("Банк: АО «Kaspi Bank», БИК CASPKZKA"); those stay Cyrillic;
* Cyrillic: Kazakh if enough *lower-case* words are Kazakh-marked (contain one of
  ә ғ қ ң ө ұ ү һ і, or are a Kazakh function word such as ``деп``, ``мен``); otherwise
  Russian. Capitalised words are left out on purpose: they are mostly names, and a
  Kazakh name in a Russian sentence must not make the sentence Kazakh. The exception is
  a capitalised word with a Kazakh case ending (genitive ``-ның/-нің/-дың/-дің/-тың/-тің``,
  dative ``-ға/-қа``): Russian grammar never produces those, so "Сәрсенбаевтың" counts
  as a Kazakh-marked word while "Сәрсенбаев" does not.

* Latin: Kazakh if enough words carry a letter of the Kazakh Latin alphabets
  (ä ğ ñ ö ū ü ş ı, á ǵ ń ó ú ý, a ``q`` not in ``qu``) or are Kazakh function words
  (:func:`engine.core.kazakh_latin.is_kazakh_latin`); otherwise English. The analyzer
  reads a Kazakh run in Latin letters through its Cyrillic transliteration. A Latin
  sentence with no frequent English word either is classified by its neighbours.

The thresholds are first estimates, to be tuned on the benchmark corpus.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import regex

from engine.core.document_ir.models import Language
from engine.core.kazakh_latin import is_kazakh_latin

__all__ = [
    "KAZAKH_LETTERS",
    "LanguageDetector",
    "LanguageRun",
    "ScriptLanguageDetector",
    "language_runs",
    "split_sentences",
]

KAZAKH_LETTERS = frozenset("әғқңөұүһіӘҒҚҢӨҰҮҺІ")

# Latin letters must outnumber Cyrillic ones by this factor for text to count as English.
ENGLISH_DOMINANCE = 2.0
# Share of Kazakh-marked words among lower-case Cyrillic words above which text is Kazakh.
KAZAKH_WORD_RATIO = 0.2
# Used only when there are no lower-case words (all caps, a list of names).
KAZAKH_LETTER_RATIO = 0.03
# Frequent Kazakh words without Kazakh-specific letters and not used in Russian.
KAZAKH_FUNCTION_WORDS = frozenset({"деп", "мен", "бен", "пен", "осы", "бойынша", "туралы"})
_CYRILLIC_WORD = regex.compile(r"[\u0400-\u04ff]+")
# Kazakh case endings with Kazakh-only letters, after a stem of at least three letters.
_KAZAKH_CASE_ENDING = regex.compile(r"\p{L}{3,}(?:[ндт][ыі]ң|[ғқ]а)")
# Frequent English words: a Latin sentence without any, and without Kazakh letters, is
# classified by its neighbours (a line of labels and values).
_ENGLISH_WORD = regex.compile(
    r"\b(?:the|and|of|to|in|for|with|by|is|are|was|were|be|on|at|from|as|this|that|"
    r"please|dear|our|your|we|you|it|or|not|has|have|will|an|a|i)\b",
    regex.IGNORECASE,
)
# A sentence this short cannot be classified reliably; it joins its neighbour's run.
MIN_LETTERS = 12


class LanguageDetector(Protocol):
    def detect(self, text: str) -> Language: ...


class ScriptLanguageDetector:
    def detect(self, text: str) -> Language:
        latin = cyrillic = kazakh = 0
        for char in text:
            if not char.isalpha():
                continue
            if char in KAZAKH_LETTERS:
                kazakh += 1
                cyrillic += 1
            elif "\u0400" <= char <= "\u04ff":
                cyrillic += 1
            elif char.isascii() or "\u00c0" <= char <= "\u024f":
                latin += 1
        if latin == cyrillic == 0:
            return Language.UNKNOWN
        if latin > ENGLISH_DOMINANCE * cyrillic:
            # Kazakh in the Latin alphabet (2021 or 2018): Kazakh letters or words.
            return Language.KK if is_kazakh_latin(text) else Language.EN
        words = _CYRILLIC_WORD.findall(text)
        lower_words = [w for w in words if w[0].islower()]
        inflected = [w for w in words if w[0].isupper() and _KAZAKH_CASE_ENDING.fullmatch(w)]
        if lower_words:
            marked = len(inflected) + sum(
                1
                for w in lower_words
                if KAZAKH_LETTERS.intersection(w) or w in KAZAKH_FUNCTION_WORDS
            )
            ratio = marked / (len(lower_words) + len(inflected))
            return Language.KK if ratio >= KAZAKH_WORD_RATIO else Language.RU
        if kazakh >= 2 and kazakh / cyrillic >= KAZAKH_LETTER_RATIO:
            return Language.KK
        return Language.RU


# Sentence end: . ! ? … followed by whitespace and an upper-case letter or a quote/bracket.
# Not after a single letter ("И. Иванов", "J. Smith") or a common abbreviation.
_ABBREVIATIONS = (
    "г",
    "гг",
    "ул",
    "д",
    "кв",
    "им",
    "т",
    "тел",
    "см",
    "стр",
    "пр",
    "обл",
    "р",
    # address markers: "ул. Абая, мкр. Самал", "Алматы қ., Абай даңғ. 10"
    "мкр",
    "корп",
    "оф",
    "пом",
    "пер",
    "наб",
    "просп",
    "пл",
    "б-р",
    "р-н",
    "пр-т",
    "пр-кт",
    "пос",
    "каб",
    "комн",
    "лит",
    "уч",
    "эт",
    "көш",
    "даң",
    "даңғ",
    "ауд",
    "ave",
    "rd",
    "blvd",
    "apt",
    "ste",
    "bldg",
    "str",
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "st",
    "no",
    "tel",
    "vs",
    "etc",
)
_SENTENCE_END = regex.compile(
    r"(?<!(?:^|[\s(«\"'.])\p{L})"  # not right after a single letter (initial, "Ж.Б.")
    r"(?<!(?:^|[\s(«\"'])(?i:" + "|".join(_ABBREVIATIONS) + r"))"
    r"[.!?…]+[»\"')\]]*"
    # A capital letter must follow: case is ignored only in the abbreviations (with the
    # whole pattern case-insensitive, \p{Lu} matched small letters too, and "Inc. as"
    # was cut in two).
    r"(?=\s+[\p{Lu}«\"'(\[])",
    regex.VERSION1,
)


# A blank line ends a paragraph, punctuation or not ("Dear Anna,\n\nВысылаю ..."). A
# single line break does not: in PDF text it is where a line wrapped.
_PARAGRAPH_BREAK = regex.compile(r"\n[ \t\r]*\n\s*")


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Conservative sentence spans ``(start, end)`` covering ``text`` without gaps."""
    cuts = {m.end() for m in _SENTENCE_END.finditer(text)}
    cuts.update(m.end() for m in _PARAGRAPH_BREAK.finditer(text))
    spans: list[tuple[int, int]] = []
    start = 0
    for cut in sorted(cuts):
        if start < cut < len(text):
            spans.append((start, cut))
            start = cut
    spans.append((start, len(text)))
    return [(s, e) for s, e in spans if text[s:e].strip()] or [(0, len(text))]


@dataclass(frozen=True, slots=True)
class LanguageRun:
    start: int
    end: int
    language: Language


def language_runs(
    text: str, detector: LanguageDetector | None = None, default: Language = Language.RU
) -> list[LanguageRun]:
    """Split ``text`` into consecutive runs of one language each, covering all of it."""
    detector = detector or ScriptLanguageDetector()
    labelled: list[tuple[int, int, Language | None]] = []
    for start, end in split_sentences(text):
        chunk = text[start:end]
        letters = sum(c.isalpha() for c in chunk)
        language = detector.detect(chunk) if letters >= MIN_LETTERS else None
        if language is Language.EN and not _ENGLISH_WORD.search(chunk):
            # Latin letters with neither English words nor Kazakh letters ("tel.: …,
            # el. poshta: …, JSK KZ57 …"): the language of the sentences around it.
            language = None
        labelled.append((start, end, language))

    known = [lang for _, _, lang in labelled if lang not in (None, Language.UNKNOWN)]
    if not known:
        whole = detector.detect(text)
        return [LanguageRun(0, len(text), whole if whole is not Language.UNKNOWN else default)]

    # Short or unknown sentences take the language of the previous sentence; at the start
    # of the block, the language of the first classified sentence.
    runs: list[LanguageRun] = []
    current = known[0]
    for start, _end, language in labelled:
        if language not in (None, Language.UNKNOWN):
            current = language
        if runs and runs[-1].language is current:
            continue
        if runs:
            runs[-1] = LanguageRun(runs[-1].start, start, runs[-1].language)
        runs.append(LanguageRun(start, len(text), current))
    # Runs cover the whole text, including leading whitespace.
    runs[0] = LanguageRun(0, runs[0].end, runs[0].language)
    return runs
