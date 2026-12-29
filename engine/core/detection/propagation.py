"""Find the other occurrences of values that were already detected.

NER models often tag a name once and miss its repetitions. After detection, every
detected value is searched for in all blocks; occurrences not yet covered are added with
method ``propagated``, so the reviewer sees them and the anonymizer replaces them.

Matching is exact, at word boundaries, but for the spaces: a line break inside the value,
a no-break space or two spaces stand for one, and in an e-mail address a line break for
nothing. A word broken over a line after a hyphen is found whole ("Сапа-\nров"), over the
pieces a model may have tagged. A value that starts in one block and ends in the next (a
name on two lines of a title page) is found as a piece in each, with the full value in
``whole_text``; those are placed last, where no value within a block is. Names are matched
case-sensitively (``Роза`` the name, not ``роза`` the flower); e-mail addresses
case-insensitively. Very short values are not propagated: they produce too many
accidental matches.

Parts of multi-word names are propagated too ("James" after "James O'Connor" was found),
with a lower score: only capitalised words of at least four letters, never initials.
An organization's name is propagated without its legal form ("Каспий Технолоджи" after
"ТОО «Каспий Технолоджи»"), at the lower score: a name of one word only with four letters
or more and not a city or a country (an organization «Казахстан» does not take the
country). Full values are placed first, so a part never claims an occurrence of the full
value.

A person's name is also searched for in its other forms, by the rules of
:mod:`engine.core.detection.person_names`: "Сапарову Ержану", "Сапаров Е.Б." and
"Ержан Сапаровтың" after "Сапаров Ержан" (at the full score), and its surname alone in
its cases, "Сапаровым" (at the lower score, as a part).

Values found by a rule or a person are placed before a model's suggestions, so a rule's
name of an organization claims the text a suggestion of the same name would. A
non-suggestion name of an organization also takes over what a model alone tagged inside
it: in «Медеу Трейд» a model's person «Трейд» is a piece of the organization, and the
whole name is replaced.

A vehicle's number is also searched for written another way: "123авс02" after "123 ABC 02".

Dates of birth are not spread here, by text: :mod:`engine.core.detection.birth_dates`
spreads them by calendar date, and never a year alone. Addresses are spread only with a
number: a street's name under a "Улица" column ("Абая") is no address elsewhere.
"""

from __future__ import annotations

from bisect import bisect_left, insort
from collections.abc import Callable, Iterable

import regex

from engine.core.detection.entity_types import (
    ADDRESS,
    DATE_OF_BIRTH,
    EMAIL_ADDRESS,
    ORGANIZATION,
    PERSON,
    QR_CODE,
)
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.person_names import other_forms, surname_forms
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.text_search import BlockIndex, is_broken
from engine.recognizers.common.address import COUNTRIES, KNOWN_CITIES
from engine.recognizers.common.organization import organization_name
from engine.recognizers.common.vehicle import VEHICLE_TYPES, code_keys, fold_code

__all__ = ["MIN_LENGTH", "propagate"]

MIN_LENGTH = 3
SCORE_FACTOR = 0.95
PART_SCORE_FACTOR = 0.7
_NAME_PART = regex.compile(r"\p{Lu}[\p{Ll}'’-]{3,}")
_CASE_INSENSITIVE = {EMAIL_ADDRESS}
# Dates are spread by calendar date, not by text (engine.core.detection.birth_dates); a
# QR code is hidden as a picture, and the link it holds may stand in the text for all to see.
_NOT_PROPAGATED = {DATE_OF_BIRTH, QR_CODE}
_DIGIT = regex.compile(r"\d")
_PLACES = frozenset(p.casefold() for p in (*COUNTRIES, *KNOWN_CITIES))

LanguageAt = Callable[[str, int], Language]


def propagate(
    entities: list[DetectedEntity], document: DocumentIR, language_at: LanguageAt
) -> list[DetectedEntity]:
    """Return ``entities`` plus new entities for uncovered repetitions."""
    covered: dict[str, _Spans] = {}
    # The entities at each covered place: a firm organization name may take over a place
    # that only a model's values hold.
    owners: dict[tuple[str, int, int], list[DetectedEntity]] = {}
    # ids of the values a model found, or spread from one it found
    by_model = {id(e) for e in entities if e.detection_method is DetectionMethod.NER}
    # A model's suggestion covers nothing: a value found by a rule or a person claims its
    # text, and conflict resolution then drops the suggestion.
    for entity in entities:
        if not entity.suggestion:
            covered.setdefault(entity.block_id, _Spans()).add(entity.start, entity.end)
            owners.setdefault((entity.block_id, entity.start, entity.end), []).append(entity)

    sources: dict[tuple[str, str], DetectedEntity] = {}
    # A value found by a rule spreads as one, not as a model's suggestion of the same text.
    for entity in sorted(entities, key=lambda e: (e.suggestion, -e.score)):
        if entity.detection_method is DetectionMethod.PROPAGATED:
            continue
        if entity.entity_type in _NOT_PROPAGATED:
            continue
        if entity.entity_type == ADDRESS and not _DIGIT.search(entity.original_text):
            continue
        if len(entity.original_text.strip()) < MIN_LENGTH:
            continue
        sources.setdefault((entity.entity_type, entity.original_text.strip()), entity)

    firm = {key: source for key, source in sources.items() if not source.suggestion}
    suggested = {key: source for key, source in sources.items() if source.suggestion}
    parts: dict[tuple[str, str], DetectedEntity] = {}
    forms: dict[tuple[str, str], DetectedEntity] = {}
    for (entity_type, value), source in firm.items():
        if entity_type == ORGANIZATION:
            name = organization_name(value)
            if name and _spreadable_name(name) and (ORGANIZATION, name) not in firm:
                parts.setdefault((ORGANIZATION, name), source)
            continue
        if entity_type != PERSON:
            continue
        words = value.split()
        if len(words) < 2:
            continue
        for word in words:
            if _NAME_PART.fullmatch(word) and (PERSON, word) not in firm:
                parts.setdefault((PERSON, word), source)
        for form in other_forms(value):
            if (PERSON, form) not in firm:
                forms.setdefault((PERSON, form), source)
        for form in surname_forms(value):
            if _NAME_PART.fullmatch(form) and (PERSON, form) not in firm:
                parts.setdefault((PERSON, form), source)

    added: list[DetectedEntity] = []
    taken_over: set[int] = set()  # ids of the entities a firm organization name replaced
    blocks = document.blocks
    index = BlockIndex([block.text for block in blocks], document.follows())
    passes = (
        (firm, SCORE_FACTOR, "propagated"),
        (forms, SCORE_FACTOR, "propagated-form"),
        (parts, PART_SCORE_FACTOR, "propagated-part"),
        (suggested, SCORE_FACTOR, "propagated"),
    )

    def place(
        source: DetectedEntity,
        prefix: str,
        factor: float,
        at: tuple[int, int, int],
        whole: str | None = None,
    ) -> None:
        number, start, end = at
        block = blocks[number]
        spans = covered.setdefault(block.id, _Spans())
        clashes = spans.overlapping(start, end)
        text = block.text[start:end]
        broken = is_broken(text)
        takes_over = not source.suggestion and (source.entity_type == ORGANIZATION or broken)
        if clashes and not (
            takes_over
            and all(
                start <= s and e <= end and all(id(o) in by_model for o in owners[(block.id, s, e)])
                for s, e in clashes
            )
        ):
            return
        for s, e in clashes:
            spans.remove(s, e)
            taken_over.update(id(o) for o in owners.pop((block.id, s, e)))
        spans.add(start, end)
        entity = DetectedEntity(
            entity_type=source.entity_type,
            original_text=text,
            block_id=block.id,
            start=start,
            end=end,
            score=round(source.score * factor, 4),
            language=language_at(block.id, start),
            location=document.location(block.id, start),
            detection_method=DetectionMethod.PROPAGATED,
            recognizer=f"{prefix}:{source.recognizer}",
            suggestion=source.suggestion,
            whole_text=whole or (source.value if broken else None),
        )
        owners.setdefault((block.id, start, end), []).append(entity)
        if source.detection_method is DetectionMethod.NER:
            by_model.add(id(entity))
        added.append(entity)

    # The values over two blocks, placed last: they take what nothing in a block claims.
    over_blocks: list[tuple[DetectedEntity, str, float, tuple[int, int, int], str]] = []
    for group, factor, prefix in passes:
        if group is firm:
            codes: dict[str, DetectedEntity] = {}
            for (entity_type, value), source in group.items():
                if entity_type in VEHICLE_TYPES:
                    for key in code_keys([value]):
                        codes.setdefault(key, source)
            for key, pieces in index.find_codes(codes.keys(), fold_code):
                if len(pieces) == 1:
                    place(codes[key], prefix, factor, pieces[0])
                else:
                    whole = codes[key].value
                    over_blocks += [(codes[key], prefix, factor, at, whole) for at in pieces]
        for (entity_type, value), source in _longest_first(group):
            for at in index.find(value, ignore_case=entity_type in _CASE_INSENSITIVE):
                place(source, prefix, factor, at)
            for pieces in index.find_respaced(value, token=entity_type == EMAIL_ADDRESS):
                if len(pieces) == 1:
                    place(source, prefix, factor, pieces[0])
                else:
                    over_blocks += [(source, prefix, factor, at, value) for at in pieces]
    for source, prefix, factor, at, value in over_blocks:
        place(source, prefix, factor, at, value)
    return [e for e in (*entities, *added) if id(e) not in taken_over]


class _Spans:
    """Spans of one block, sorted, for finding the ones a span overlaps without reading
    them all: a block can hold tens of thousands of values."""

    def __init__(self) -> None:
        self._spans: list[tuple[int, int]] = []
        self._longest = 0

    def add(self, start: int, end: int) -> None:
        insort(self._spans, (start, end))
        self._longest = max(self._longest, end - start)

    def remove(self, start: int, end: int) -> None:
        index = bisect_left(self._spans, (start, end))
        if index < len(self._spans) and self._spans[index] == (start, end):
            del self._spans[index]

    def overlapping(self, start: int, end: int) -> list[tuple[int, int]]:
        # A span that overlaps starts before ``end`` and at most the longest span before
        # ``start``.
        first = bisect_left(self._spans, (start - self._longest, -1))
        last = bisect_left(self._spans, (end, -1))
        return [(s, e) for s, e in self._spans[first:last] if start < e and s < end]


def _spreadable_name(name: str) -> bool:
    letters = sum(c.isalpha() for c in name)
    if len(name.split()) > 1:
        return letters >= 3
    return letters >= 4 and name.casefold() not in _PLACES


def _longest_first(
    sources: dict[tuple[str, str], DetectedEntity],
) -> Iterable[tuple[tuple[str, str], DetectedEntity]]:
    # "Иван Петров" before "Иван", so the longer value claims its occurrences first.
    return sorted(sources.items(), key=lambda item: -len(item[0][1]))
