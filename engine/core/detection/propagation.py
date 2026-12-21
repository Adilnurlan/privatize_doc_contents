"""Find the other occurrences of values that were already detected.

NER models often tag a name once and miss its repetitions. After detection, every
detected value is searched for in all blocks; occurrences not yet covered are added with
method ``propagated``, so the reviewer sees them and the anonymizer replaces them.

Matching is exact, at word boundaries. Names are matched case-sensitively (``Роза`` the
name, not ``роза`` the flower); e-mail addresses case-insensitively. Very short values are
not propagated: they produce too many accidental matches.

Parts of multi-word names are propagated too ("James" after "James O'Connor" was found),
with a lower score: only capitalised words of at least four letters, never initials.
Full values are placed first, so a part never claims an occurrence of the full name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import regex

from engine.core.detection.entity_types import EMAIL_ADDRESS, PERSON
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import DocumentIR, Language

__all__ = ["MIN_LENGTH", "propagate"]

MIN_LENGTH = 3
SCORE_FACTOR = 0.95
PART_SCORE_FACTOR = 0.7
_NAME_PART = regex.compile(r"\p{Lu}[\p{Ll}'’-]{3,}")
_CASE_INSENSITIVE = {EMAIL_ADDRESS}

LanguageAt = Callable[[str, int], Language]


def propagate(
    entities: list[DetectedEntity], document: DocumentIR, language_at: LanguageAt
) -> list[DetectedEntity]:
    """Return ``entities`` plus new entities for uncovered repetitions."""
    covered: dict[str, list[tuple[int, int]]] = {}
    for entity in entities:
        covered.setdefault(entity.block_id, []).append((entity.start, entity.end))

    sources: dict[tuple[str, str], DetectedEntity] = {}
    for entity in sorted(entities, key=lambda e: -e.score):
        if entity.detection_method is DetectionMethod.PROPAGATED:
            continue
        if len(entity.original_text.strip()) < MIN_LENGTH:
            continue
        sources.setdefault((entity.entity_type, entity.original_text), entity)

    parts: dict[tuple[str, str], DetectedEntity] = {}
    for (entity_type, value), source in sources.items():
        if entity_type != PERSON:
            continue
        words = value.split()
        if len(words) < 2:
            continue
        for word in words:
            if _NAME_PART.fullmatch(word) and (PERSON, word) not in sources:
                parts.setdefault((PERSON, word), source)

    added: list[DetectedEntity] = []
    passes = ((sources, SCORE_FACTOR, "propagated"), (parts, PART_SCORE_FACTOR, "propagated-part"))
    for group, factor, prefix in passes:
        for (entity_type, value), source in _longest_first(group):
            flags = regex.IGNORECASE if entity_type in _CASE_INSENSITIVE else 0
            pattern = regex.compile(rf"(?<!\w){regex.escape(value)}(?!\w)", flags)
            for block in document.blocks:
                spans = covered.setdefault(block.id, [])
                for match in pattern.finditer(block.text):
                    start, end = match.span()
                    if any(start < e and s < end for s, e in spans):
                        continue
                    spans.append((start, end))
                    added.append(
                        DetectedEntity(
                            entity_type=entity_type,
                            original_text=block.text[start:end],
                            block_id=block.id,
                            start=start,
                            end=end,
                            score=round(source.score * factor, 4),
                            language=language_at(block.id, start),
                            location=document.location(block.id, start),
                            detection_method=DetectionMethod.PROPAGATED,
                            recognizer=f"{prefix}:{source.recognizer}",
                        )
                    )
    return entities + added


def _longest_first(
    sources: dict[tuple[str, str], DetectedEntity],
) -> Iterable[tuple[tuple[str, str], DetectedEntity]]:
    # "Иван Петров" before "Иван", so the longer value claims its occurrences first.
    return sorted(sources.items(), key=lambda item: -len(item[0][1]))
