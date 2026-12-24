"""Forms of names in Latin letters the English spaCy model misses (Phase 4, step 8).

* A middle initial: ``Sophie B. Martin``, ``James K. Allen`` (14 of 25 such forms were
  missed). Two capitalised words around one initial are a name unless the first word
  labels a part of a document or a thing ("Section B. Terms", "Appendix A. Rates",
  "Vitamin B. Sources"): those words are listed.
* A name after a greeting at the start of a line: ``Hi Andrew,``, ``Dear Kate King,``.
  Greetings of a group or a role ("Dear Sir", "Hi team", "Dear Customer") are listed.
* Kazakh and Russian names in Latin letters: ``Marat Kasymov``, ``Zarina Iskakova``,
  ``Yuliya Vasileva``: a capitalised given name and a surname with a Kazakh or Russian
  ending (-ov, -ova, -ev, -enko, -uly, -kyzy, -bayev ...). Not -in: English words end so.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import PERSON
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = ["GreetingNameRecognizer", "LatinSurnameRecognizer", "MiddleInitialRecognizer"]

_WORD = r"\p{Lu}\p{Ll}+(?:-\p{Lu}\p{Ll}+)?"
_PATTERN = regex.compile(rf"(?<![\p{{L}}\d.])({_WORD})\s\p{{Lu}}\.\s{_WORD}(?![\p{{L}}\d])")
# First words that label a numbered part or a kind of thing, not a given name.
_NOT_GIVEN = frozenset(
    {
        "act", "annex", "appendix", "area", "article", "block", "book", "building",
        "category", "chapter", "class", "clause", "code", "exhibit", "figure", "floor",
        "form", "gate", "grade", "group", "hall", "item", "level", "line", "model", "note",
        "option", "page", "paragraph", "part", "phase", "plan", "point", "room", "round",
        "rule", "schedule", "section", "sector", "series", "sheet", "stage", "step",
        "table", "team", "terminal", "tier", "title", "type", "unit", "version", "vitamin",
        "volume", "wing", "zone",
    }
)  # fmt: skip


class MiddleInitialRecognizer(DeterministicRecognizer):
    ENTITY = PERSON
    CONTEXT: ClassVar[tuple[str, ...]] = ("name", "signed", "contact", "employee", "applicant")

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _PATTERN.finditer(text):
            if match.group(1).casefold() in _NOT_GIVEN:
                continue
            yield Candidate(
                match.start(), match.end(), 0.6, validated=False, reason="name: middle initial"
            )


# Case is ignored in the greeting and the title only: the name must be capitalised ("hi
# thanks for the update," names nobody).
_GREETING = regex.compile(
    r"(?m)^[ \t]*(?i:dear|hi|hello|hey|good[ \t]+(?:morning|afternoon|evening))[ \t]+"
    r"(?:(?i:mr|mrs|ms|miss|dr|prof)\.?[ \t]+)?"
    rf"({_WORD}(?:[ \t]{_WORD}){{0,2}})[ \t]*(?=[,!]|$)"
)
# Greetings of a group, a role or nobody in particular.
_NOT_NAMES = frozenset(
    {
        "all", "applicant", "board", "candidate", "client", "colleague", "colleagues",
        "committee", "customer", "everyone", "everybody", "folks", "friend", "friends",
        "guys", "hiring", "madam", "manager", "member", "members", "partner", "partners",
        "reader", "sir", "sirs", "support", "team", "there", "user", "valued", "world",
    }
)  # fmt: skip


class GreetingNameRecognizer(DeterministicRecognizer):
    ENTITY = PERSON
    CONTEXT: ClassVar[tuple[str, ...]] = ()

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _GREETING.finditer(text):
            words = match.group(1).split()
            if any(word.casefold() in _NOT_NAMES for word in words):
                continue
            yield Candidate(
                match.start(1), match.end(1), 0.7, validated=False, reason="name: greeting"
            )


# Endings of Kazakh and Russian surnames in Latin letters. Not -in / -ina: English words
# end so ("Internet Domain", "North Carolina").
_SURNAME_ENDING = (
    r"(?:ov|ova|ev|eva|yev|yeva|iev|ieva|sky|skiy|skii|skaya|enko|"
    r"uly|kyzy|qyzy|bayev|bayeva|baev|baeva|bekov|bekova)"
)
_LATIN_SURNAME = regex.compile(
    rf"(?<![\p{{L}}\d.])({_WORD})[ \t](\p{{Lu}}\p{{Ll}}+{_SURNAME_ENDING})(?![\p{{L}}\d])"
)


class LatinSurnameRecognizer(DeterministicRecognizer):
    ENTITY = PERSON
    CONTEXT: ClassVar[tuple[str, ...]] = ("name", "signed", "contact", "employee", "applicant")

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _LATIN_SURNAME.finditer(text):
            if match.group(1).casefold() in _NOT_GIVEN | _NOT_NAMES:
                continue
            yield Candidate(
                match.start(), match.end(), 0.6, validated=False, reason="name: Latin surname"
            )
