"""Resolve overlapping detections inside a block.

Rules, in order:

1. Same type, overlapping -> merged into one entity covering both (union). Covering more
   text of the same type cannot leak anything. Person names separated only by spaces are
   merged too: NER models often split "Сапарова | Ержана Болатовича".
2. Different types, one inside the other -> the inner one is dropped if the outer one has
   equal or higher priority (``ivan.petrov`` tagged PERSON inside a validated e-mail).
   Exactly the same span -> the one from the weaker detection method is dropped (a
   validated IIN that the NER model also tagged PERSON). Same method: a conflict.
3. Anything else that overlaps (partial overlap, or a higher-priority entity inside a
   lower-priority one) -> both kept and flagged ``conflict`` for the reviewer. The
   anonymizer later replaces the union of overlapping approved spans, so nothing in the
   overlap can leak.

Priority: manual > validated pattern > pattern > context > NER > propagated, then score,
then length.

Before these rules, a suggestion (an organization only a model found) that overlaps any
detection that is not one is dropped: a rule or a person already decided that text.

Then an organization whose legal form is the letters of a vehicle's plate ("Госномер
123 AB" of "Госномер 123 AB 02") is dropped, and a person's name that the address
recognizer took as the start of a street's name is given back: "Нұрланова Айгүл Сәтбаев
көшесі 22-үйде" with the person "Нұрланова Айгүл" is the person and the address
"Сәтбаев көшесі 22-үйде", when the rest is an address of its own. "Мұхтар Әуезов көшесі
22" stays one address: "көшесі 22" is none.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence

import regex

from engine.core.detection.entity_types import (
    ADDRESS,
    ORGANIZATION,
    PERSON,
    VEHICLE_CERTIFICATE,
    VEHICLE_PLATE,
)
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import DocumentIR
from engine.recognizers.common.address import find_addresses

__all__ = ["priority", "resolve_conflicts"]

_METHOD_RANK = {
    DetectionMethod.MANUAL: 5,
    DetectionMethod.PATTERN_VALIDATED: 4,
    DetectionMethod.PATTERN: 3,
    DetectionMethod.CONTEXT: 2,
    DetectionMethod.NER: 1,
    DetectionMethod.PROPAGATED: 0,
}


def priority(entity: DetectedEntity) -> tuple[int, float, int]:
    return (_METHOD_RANK[entity.detection_method], entity.score, entity.end - entity.start)


def _overlaps(a: DetectedEntity, b: DetectedEntity) -> bool:
    return a.block_id == b.block_id and a.start < b.end and b.start < a.end


def _adjacent_names(a: DetectedEntity, b: DetectedEntity, document: DocumentIR) -> bool:
    if a.entity_type != PERSON or b.entity_type != PERSON or a.block_id != b.block_id:
        return False
    first, second = (a, b) if a.start <= b.start else (b, a)
    gap = document.block(a.block_id).text[first.end : second.start]
    return 0 < len(gap) <= 2 and gap.strip(" \t") == ""


def _contains(outer: DetectedEntity, inner: DetectedEntity) -> bool:
    return outer.start <= inner.start and inner.end <= outer.end


def _merge(a: DetectedEntity, b: DetectedEntity, document: DocumentIR) -> DetectedEntity:
    best = max(a, b, key=priority)
    start, end = min(a.start, b.start), max(a.end, b.end)
    recognizers = sorted({*a.recognizer.split("+"), *b.recognizer.split("+")})
    # The one that covers the other knows what the whole value is.
    whole = [
        e.whole_text for e in (best, a, b) if e.whole_text and (e.start, e.end) == (start, end)
    ]
    return best.model_copy(
        update={
            "start": start,
            "end": end,
            "original_text": document.block(a.block_id).text[start:end],
            "location": document.location(a.block_id, start),
            "whole_text": whole[0] if whole else None,
            "score": max(a.score, b.score),
            "recognizer": "+".join(recognizers),
        }
    )


def resolve_conflicts(
    entities: Iterable[DetectedEntity], document: DocumentIR
) -> list[DetectedEntity]:
    by_block: dict[str, list[DetectedEntity]] = {}
    for entity in entities:
        by_block.setdefault(entity.block_id, []).append(entity)

    resolved: list[DetectedEntity] = []
    for block_entities in by_block.values():
        block_entities = _without_overlapped_suggestions(block_entities)
        block_entities = _without_forms_of_plates(block_entities)
        block_entities = _names_off_addresses(block_entities, document)
        merged = _merge_same_type(block_entities, document)

        # Drop inner entities covered by an outer one of equal or higher priority.
        dropped: set[int] = set()
        for i, j in _overlapping_pairs(merged):
            for outer, inner in ((i, j), (j, i)):
                a, b = merged[outer], merged[inner]
                if not _contains(a, b):
                    continue
                if _contains(b, a):  # exactly the same span
                    stronger = _METHOD_RANK[a.detection_method] > _METHOD_RANK[b.detection_method]
                else:
                    stronger = priority(a) >= priority(b)
                if stronger:
                    dropped.add(inner)
        survivors = [e for index, e in enumerate(merged) if index not in dropped]

        # Whatever still overlaps is for the reviewer to decide.
        flagged = {index for pair in _overlapping_pairs(survivors) for index in pair}
        for index, a in enumerate(survivors):
            if index in flagged:
                a = a.model_copy(update={"conflict": True})
            resolved.append(a)
    return resolved


def _overlapping_pairs(entities: Sequence[DetectedEntity]) -> Iterator[tuple[int, int]]:
    """Every pair of indices of overlapping entities of one block, each pair once.

    A sweep by start: an entity is compared only with those still open where it starts,
    so a block of many separate values takes linear time, not quadratic.
    """
    order = sorted(range(len(entities)), key=lambda k: (entities[k].start, entities[k].end))
    open_: list[int] = []
    for index in order:
        start = entities[index].start
        open_ = [k for k in open_ if entities[k].end > start]
        for k in open_:
            yield k, index
        open_.append(index)


def _without_overlapped_suggestions(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    dropped: set[int] = set()
    for i, j in _overlapping_pairs(entities):
        a, b = entities[i], entities[j]
        if a.suggestion and not b.suggestion:
            dropped.add(i)
        elif b.suggestion and not a.suggestion:
            dropped.add(j)
    return [e for index, e in enumerate(entities) if index not in dropped]


def _without_forms_of_plates(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    """Entities without the organizations whose legal form is the letters of a vehicle's
    number: "Госномер 123 AB" of "Госномер 123 AB 02" is no Swedish company."""
    numbers = (VEHICLE_PLATE, VEHICLE_CERTIFICATE)
    if not any(e.entity_type in numbers for e in entities):
        return entities
    dropped: set[int] = set()
    for i, j in _overlapping_pairs(entities):
        for o, n in ((i, j), (j, i)):
            organization, number = entities[o], entities[n]
            if (
                organization.entity_type == ORGANIZATION
                and organization.detection_method is not DetectionMethod.MANUAL
                and number.entity_type in numbers
                and number.start < organization.end < number.end
            ):
                dropped.add(o)
    return [e for index, e in enumerate(entities) if index not in dropped]


_SEPARATOR = regex.compile(r"[\s,;:–—-]*")


def _names_off_addresses(
    entities: list[DetectedEntity], document: DocumentIR
) -> list[DetectedEntity]:
    """Addresses without the person's name they start with, when the rest is one."""
    if not any(e.entity_type == PERSON for e in entities):
        return entities
    # The people overlapping each address, in the order of ``entities``.
    people: dict[int, list[int]] = {}
    for i, j in _overlapping_pairs(entities):
        for a, p in ((i, j), (j, i)):
            if entities[a].entity_type == ADDRESS and entities[p].entity_type == PERSON:
                people.setdefault(a, []).append(p)
    trimmed: list[DetectedEntity] = []
    for index, entity in enumerate(entities):
        for person in (entities[k] for k in sorted(people.get(index, ()))):
            if person.start <= entity.start < person.end < entity.end:
                entity = _after_name(entity, person.end, document)
        trimmed.append(entity)
    return trimmed


def _after_name(address: DetectedEntity, name_end: int, document: DocumentIR) -> DetectedEntity:
    text = document.block(address.block_id).text
    start = _SEPARATOR.match(text, name_end, address.end).end()  # type: ignore[union-attr]
    rest = text[start : address.end]
    found = find_addresses(rest, labelled=True)
    if not found or found[0].start != 0 or found[-1].end != len(rest):
        return address
    return address.model_copy(
        update={
            "start": start,
            "original_text": rest,
            "location": document.location(address.block_id, start),
            "whole_text": None,
        }
    )


def _merge_same_type(entities: list[DetectedEntity], document: DocumentIR) -> list[DetectedEntity]:
    """Per type, in order of start: each entity joins the run before it when it overlaps
    it or, for names, follows it after a space or two; one sweep, as runs only grow to the
    right."""
    by_type: dict[str, list[DetectedEntity]] = {}
    for entity in sorted(entities, key=lambda e: (e.start, -e.end)):
        by_type.setdefault(entity.entity_type, []).append(entity)
    merged: list[DetectedEntity] = []
    for group in by_type.values():
        current = group[0]
        for entity in group[1:]:
            if _overlaps(current, entity) or _adjacent_names(current, entity, document):
                current = _merge(current, entity, document)
            else:
                merged.append(current)
                current = entity
        merged.append(current)
    return sorted(merged, key=lambda e: (e.start, -e.end))
