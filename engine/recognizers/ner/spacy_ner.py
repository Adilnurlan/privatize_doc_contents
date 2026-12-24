"""Person names and organizations from a spaCy NER pipeline (English, Russian).

The spaCy pipeline itself runs inside Presidio's NLP engine; this recognizer turns the
entities in the resulting ``NlpArtifacts`` into results and refines their boundaries:
spaCy often glues neighbouring words to a name (see :func:`refine_person_span`).
Organizations are only suggestions for review (see the analyzer).
"""

from __future__ import annotations

from typing import Any, ClassVar

import regex
from presidio_analyzer import AnalysisExplanation, LocalRecognizer, RecognizerResult

from engine.core.detection.entity_types import MODEL_ORGANIZATION, PERSON
from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.address import COUNTRIES, KNOWN_CITIES
from engine.recognizers.common.organization import is_legal_form

__all__ = [
    "SpacyNerRecognizer",
    "latin_name_forms",
    "refine_organization_span",
    "refine_person_span",
    "trim_span",
]

# Characters NER models sometimes glue to the edge of a name.
_EDGE = " \t\r\n.,;:!?\"'«»“”„()[]{}<>—–-/\\|*"


def trim_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start] in _EDGE:
        start += 1
    while end > start and text[end - 1] in _EDGE:
        # Keep the dot of a trailing initial: "Иванов И.И."
        if text[end - 1] == "." and end - 2 >= start and text[end - 2].isupper():
            break
        end -= 1
    return start, end


# Forms of address that are not part of the name.
_SALUTATION = regex.compile(
    r"^(?:dear|hi|hello|mr|mrs|ms|miss|dr|prof|sir|madam|уважаемый|уважаемая|уважаемые|"
    r"дорогой|дорогая|господин|госпожа|г-н|г-жа|құрметті|қадірлі)\.?\s+",
    regex.IGNORECASE,
)
_INITIAL = r"\p{Lu}\."
# "Лебедева Е.А. Представитель" -> keep "Лебедева Е.А.": a word after a surname and its
# initials is not part of the name.
_AFTER_INITIALS = regex.compile(rf"^(\p{{Lu}}[\p{{L}}-]+\s+{_INITIAL}(?:\s?{_INITIAL})?)\s+\S")
_SINGLE_INITIAL = regex.compile(rf"^\p{{Lu}}[\p{{L}}-]+\s+{_INITIAL}$")
_SURNAME_LIKE = regex.compile(
    r"(?:ов|ев|ёв|ин|ын|ова|ева|ёва|ина|ына|ский|цкий|ская|цкая|енко|ук|юк|ич|ұлы|улы|қызы|"
    r"кызы|бек|бай|son|sen|ez|er|ton|ley)$",
    regex.IGNORECASE,
)

# A party of a contract or a lawsuit, capitalised as a defined term ("Исполнитель
# подписал акт"): no person's name, in any of its cases.
_ROLE = regex.compile(
    r"(?:заказчик|исполнител|поставщик|покупател|продав[её]?ц|подрядчик|арендатор|"
    r"арендодател|истц|истец|ответчик|сторон|орындаушы|жеткізуші|сатушы|мердігер|"
    r"contractor|customer|supplier|buyer|seller|tenant|landlord|plaintiff|defendant|"
    r"party|parties)"
    r"(?:а|у|ом|ем|е|и|ы|ам|ами|ах|ов|ей|ь|я|ю|ям|ями|ях|ға|ге|ны|ні|ның|нің|ы|сы|s)?",
    regex.IGNORECASE,
)

# A city or a country is no person's name ("Проживает: Алматы" was tagged PERSON),
# except those that are names too (Georgia, Paris, Jack London, Орал).
_NAME_LIKE_PLACES = frozenset(
    ("georgia", "india", "china", "france", "paris", "london", "berlin", "орал", "oral")
)
_PLACES = frozenset(p.casefold() for p in (*KNOWN_CITIES, *COUNTRIES)) - _NAME_LIKE_PLACES


def refine_person_span(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Clean up a PERSON span from a statistical model. May split it or drop it.

    * A name does not cross a line break. The part before the first break is kept; later
      parts are kept only if they have more than one word (a single word after a break
      is usually the next line's first word: "Абдрахманов Р.С.\nСлушали").
    * Salutations and titles are removed ("Dear Anna Petrova" -> "Anna Petrova").
    * Anything after "Surname I.O." is removed.
    * "Word X." with one initial is kept only if Word looks like a surname
      ("Раздел Б." is dropped).
    * A single word that names a party ("Исполнитель", "Заказчика") is dropped, and so
      is a city or a country ("Алматы").
    """
    result: list[tuple[int, int]] = []
    for index, line in enumerate(regex.finditer(r"[^\r\n]+", text[start:end])):
        piece_start, piece_end = trim_span(text, start + line.start(), start + line.end())
        value = text[piece_start:piece_end]
        if len(value) < 2 or (index > 0 and " " not in value):
            continue
        salutation = _SALUTATION.match(value)
        if salutation:
            piece_start += salutation.end()
            value = text[piece_start:piece_end]
        after = _AFTER_INITIALS.match(value)
        if after:
            piece_end = piece_start + len(after.group(1))
            value = text[piece_start:piece_end]
        if _SINGLE_INITIAL.match(value) and not _SURNAME_LIKE.search(value.split()[0]):
            continue
        letters = sum(c.isalpha() for c in value)
        if letters < 2 or regex.fullmatch(rf"(?:{_INITIAL}\s?)+", value):
            continue
        if _ROLE.fullmatch(value) or value.casefold() in _PLACES:
            continue
        possessive = _POSSESSIVE.search(value)
        if possessive is not None and possessive.start() > 1:
            piece_end -= len(possessive.group())
        result.append((piece_start, piece_end))
    return result


# "Turner's", "Turner’s": the possessive ending is not part of the name.
_POSSESSIVE = regex.compile(r"['’]s$")
# A one-word name at the start of a line after "Surname, " ("Roberts, Mark"), and a
# one-word name at the start of a line before ", Given" (both found as names).
_SURNAME_FIRST = regex.compile(r"(?:^|\n)[ \t]*(\p{Lu}\p{Ll}+(?:-\p{Lu}\p{Ll}+)?),[ \t]$")
_GIVEN_AFTER = regex.compile(r"[ \t]*(?:,|\(|$|\n)")
# Initials next to a found Latin name: "E. Williams", "Sophie B." + "Martin".
_INITIAL_BEFORE = regex.compile(r"(?:^|[^\p{L}.])(\p{Lu}\.[ \t]?(?:\p{Lu}\.[ \t]?)?)$")
_MIDDLE_AFTER = regex.compile(r"^[ \t](\p{Lu}\.[ \t]\p{Lu}\p{Ll}+(?:-\p{Lu}\p{Ll}+)?)(?![\p{L}])")


def latin_name_forms(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """English name forms a model cuts short, for names in Latin letters: an initial
    before the name ("E. Williams"), a middle initial and surname after a given name
    ("Sophie" + " B. Martin"), the surname before a comma ("Roberts, Mark" in a list of
    references). Two found names "Roberts" and "Mark" there become one."""
    grown: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        value = text[start:end]
        if not value.isascii() or not value[:1].isalpha():
            grown.append((start, end))
            continue
        before = _INITIAL_BEFORE.search(text, 0, start)
        if before is not None:
            start = before.start(1)
        after = _MIDDLE_AFTER.match(text[end:])
        if after is not None and " " not in value:
            end += after.end(1)
        if " " not in text[start:end].strip():
            first = _SURNAME_FIRST.search(text, 0, start)
            if first is not None and _GIVEN_AFTER.match(text, end):
                start = first.start(1)
                # The surname, if found as a name of its own, is part of this one now.
                while grown and start <= grown[-1][0]:
                    grown.pop()
        if (
            grown
            and grown[-1][1] <= start
            and regex.fullmatch(r",[ \t]", text[grown[-1][1] : start])
        ):
            # "Roberts" + ", " + "Mark" at the start of a line: one name, surname first.
            previous_start = grown[-1][0]
            line_start = text.rfind("\n", 0, previous_start) + 1
            if (
                not text[line_start:previous_start].strip()
                and " " not in text[previous_start:end].replace(", ", ",")
                and _GIVEN_AFTER.match(text, end)
            ):
                grown[-1] = (previous_start, end)
                continue
        grown.append((start, end))
    return grown


def refine_organization_span(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """An organization from a model: each line of it, trimmed, with two letters or more,
    and more than a legal form ("Участник ТОО вправе" names no organization)."""
    result: list[tuple[int, int]] = []
    for line in regex.finditer(r"[^\r\n]+", text[start:end]):
        piece_start, piece_end = trim_span(text, start + line.start(), start + line.end())
        value = text[piece_start:piece_end]
        if sum(c.isalpha() for c in value) >= 2 and not is_legal_form(value):
            result.append((piece_start, piece_end))
    return result


def refine_span(entity_type: str, text: str, start: int, end: int) -> list[tuple[int, int]]:
    if entity_type == MODEL_ORGANIZATION:
        return refine_organization_span(text, start, end)
    return refine_person_span(text, start, end)


class SpacyNerRecognizer(LocalRecognizer):
    name: str
    ENTITIES: ClassVar[tuple[str, ...]] = (PERSON, MODEL_ORGANIZATION)

    def __init__(self, supported_language: str, model: str, score: float = 0.85) -> None:
        self.model = model
        self.score = score
        super().__init__(
            supported_entities=list(self.ENTITIES),
            supported_language=supported_language,
            name=f"spacy:{model}",
        )

    def load(self) -> None:
        pass

    def analyze(
        self, text: str, entities: list[str] | None, nlp_artifacts: Any = None
    ) -> list[RecognizerResult]:
        if nlp_artifacts is None:
            return []
        results: list[RecognizerResult] = []
        people: list[tuple[int, int]] = []
        for entity in nlp_artifacts.entities:
            label = entity.label_
            if label not in self.ENTITIES or (entities and label not in entities):
                continue
            for start, end in refine_span(label, text, entity.start_char, entity.end_char):
                if label == PERSON:
                    people.append((start, end))
                else:
                    results.append(self._result(label, start, end))
        for start, end in latin_name_forms(text, people):
            results.append(self._result(PERSON, start, end))
        return results

    def _result(self, label: str, start: int, end: int) -> RecognizerResult:
        return RecognizerResult(
            entity_type=label,
            start=start,
            end=end,
            score=self.score,
            analysis_explanation=AnalysisExplanation(
                recognizer=self.name,
                original_score=self.score,
                textual_explanation=f"ner: {label} from {self.model}",
            ),
            recognition_metadata={
                RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY: True,
                DETECTION_METHOD_KEY: DetectionMethod.NER.value,
            },
        )
