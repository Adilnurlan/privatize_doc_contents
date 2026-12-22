"""Human verification (Layer 4): change review states and add missed values.

These functions are what any front end calls: the CLI now, the desktop app later.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

import regex

from engine.core.anonymization.placeholders import fill_missing_placeholders
from engine.core.detection.conflicts import resolve_conflicts
from engine.core.detection.models import (
    AnalysisResult,
    DetectedEntity,
    DetectionMethod,
    ReviewStatus,
)
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.text_search import NOT_AFTER_WORD, NOT_BEFORE_WORD

__all__ = ["add_manual_entity", "set_status", "set_status_where"]


def _find(analysis: AnalysisResult, entity_id: UUID) -> DetectedEntity:
    for entity in analysis.entities:
        if entity.id == entity_id:
            return entity
    raise KeyError(str(entity_id))


def set_status(
    analysis: AnalysisResult,
    entity_id: UUID,
    status: ReviewStatus,
    replacement: str | None = None,
) -> None:
    entity = _find(analysis, entity_id)
    entity.status = status
    if replacement is not None:
        entity.replacement_override = replacement or None


def set_status_where(
    analysis: AnalysisResult,
    status: ReviewStatus,
    *,
    entity_type: str | None = None,
    only_pending: bool = True,
) -> int:
    """Bulk change, e.g. approve every pending KZ_IIN. Returns how many changed."""
    changed = 0
    for entity in analysis.entities:
        if entity_type and entity.entity_type != entity_type:
            continue
        if only_pending and entity.status is not ReviewStatus.PENDING:
            continue
        entity.status = status
        changed += 1
    return changed


def add_manual_entity(
    document: DocumentIR,
    analysis: AnalysisResult,
    value: str,
    entity_type: str,
    language: Language = Language.UNKNOWN,
) -> int:
    """Mark every occurrence of ``value`` (exact, at word boundaries) as approved.

    Occurrences overlapping an existing detection replace it: a person's explicit choice
    wins over automatic detection. Returns the number of occurrences added.
    """
    value = value.strip()
    if not value:
        raise ValueError("empty value")
    analysis.check_against(document)
    pattern = regex.compile(rf"{NOT_AFTER_WORD}{regex.escape(value)}{NOT_BEFORE_WORD}")
    added: list[DetectedEntity] = []
    for block in document.blocks:
        for match in pattern.finditer(block.text):
            start, end = match.span()
            added.append(
                DetectedEntity(
                    entity_type=entity_type,
                    original_text=block.text[start:end],
                    block_id=block.id,
                    start=start,
                    end=end,
                    score=1.0,
                    language=language,
                    location=document.location(block.id, start),
                    detection_method=DetectionMethod.MANUAL,
                    recognizer="manual",
                    status=ReviewStatus.APPROVED,
                )
            )
    if not added:
        return 0
    entities = resolve_conflicts([*analysis.entities, *added], document)
    _approve_merged_manual(entities)
    fill_missing_placeholders(entities, document)
    order = {block.id: index for index, block in enumerate(document.blocks)}
    entities.sort(key=lambda e: (order[e.block_id], e.start))
    analysis.entities = entities
    return len(added)


def _approve_merged_manual(entities: Iterable[DetectedEntity]) -> None:
    # A manual span merged with an automatic one keeps the manual decision.
    for entity in entities:
        if entity.detection_method is DetectionMethod.MANUAL:
            entity.status = ReviewStatus.APPROVED
