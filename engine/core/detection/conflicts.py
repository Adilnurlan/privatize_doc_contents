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

Then a person's name that the address recognizer took as the start of a
street's name is given back: "Нұрланова Айгүл Сәтбаев көшесі 22-үйде" with the person
"Нұрланова Айгүл" is the person and the address "Сәтбаев көшесі 22-үйде", when the rest
is an address of its own. "Мұхтар Әуезов көшесі 22" stays one address: "көшесі 22" is
none.
"""

from __future__ import annotations

from collections.abc import Iterable

import regex

from engine.core.detection.entity_types import ADDRESS, PERSON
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
    return best.model_copy(
        update={
            "start": start,
            "end": end,
            "original_text": document.block(a.block_id).text[start:end],
            "location": document.location(a.block_id, start),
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
        block_entities = _names_off_addresses(block_entities, document)
        merged = _merge_same_type(block_entities, document)

        # Drop inner entities covered by an outer one of equal or higher priority.
        dropped: set[int] = set()
        for i, a in enumerate(merged):
            for j, b in enumerate(merged):
                if i == j or not _contains(a, b):
                    continue
                if _contains(b, a):  # exactly the same span
                    stronger = _METHOD_RANK[a.detection_method] > _METHOD_RANK[b.detection_method]
                else:
                    stronger = priority(a) >= priority(b)
                if stronger:
                    dropped.add(j)
        survivors = [e for index, e in enumerate(merged) if index not in dropped]

        # Whatever still overlaps is for the reviewer to decide.
        for i, a in enumerate(survivors):
            if any(_overlaps(a, b) for j, b in enumerate(survivors) if i != j):
                a = a.model_copy(update={"conflict": True})
            resolved.append(a)
    return resolved


def _without_overlapped_suggestions(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    firm = [e for e in entities if not e.suggestion]
    return [
        e for e in entities if not e.suggestion or not any(_overlaps(e, other) for other in firm)
    ]


_SEPARATOR = regex.compile(r"[\s,;:–—-]*")


def _names_off_addresses(
    entities: list[DetectedEntity], document: DocumentIR
) -> list[DetectedEntity]:
    """Addresses without the person's name they start with, when the rest is one."""
    people = [e for e in entities if e.entity_type == PERSON]
    if not people:
        return entities
    trimmed: list[DetectedEntity] = []
    for entity in entities:
        if entity.entity_type == ADDRESS:
            for person in people:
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
        }
    )


def _merge_same_type(entities: list[DetectedEntity], document: DocumentIR) -> list[DetectedEntity]:
    merged = sorted(entities, key=lambda e: (e.start, -e.end))
    changed = True
    while changed:
        changed = False
        for i in range(len(merged)):
            for j in range(i + 1, len(merged)):
                a, b = merged[i], merged[j]
                if a.entity_type == b.entity_type and (
                    _overlaps(a, b) or _adjacent_names(a, b, document)
                ):
                    merged[i] = _merge(a, b, document)
                    del merged[j]
                    changed = True
                    break
            if changed:
                break
    return merged
