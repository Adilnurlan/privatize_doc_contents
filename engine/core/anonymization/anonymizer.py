"""Apply reviewed detections to a document.

Which detections are replaced:

* ``approved`` - always;
* ``pending`` - with :attr:`PendingPolicy.REDACT` (default, fail-closed); with
  :attr:`PendingPolicy.FAIL` anonymization is refused while any are left;
* ``rejected`` - never.

Overlapping spans are replaced as one: their union is replaced by the replacement of the
highest-priority entity, so no character of an approved span can survive.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from engine.core.anonymization.models import (
    AnonymizationMode,
    AnonymizationReport,
    AnonymizationResult,
    PendingPolicy,
    PendingReviewError,
)
from engine.core.anonymization.placeholders import fill_missing_placeholders
from engine.core.detection.conflicts import priority
from engine.core.detection.models import AnalysisResult, DetectedEntity, ReviewStatus
from engine.core.document_ir.models import DocumentIR
from engine.core.verification.residual import default_scanners, verify_output
from engine.recognizers.base import DeterministicRecognizer
from engine.safe_logging import sensitive_values

__all__ = ["BLACKOUT_TEXT", "anonymize"]

BLACKOUT_TEXT = "█████"


def anonymize(
    document: DocumentIR,
    analysis: AnalysisResult,
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
    pending: PendingPolicy = PendingPolicy.REDACT,
    scanners: Sequence[DeterministicRecognizer] | None = None,
) -> AnonymizationResult:
    analysis.check_against(document)
    entities = [e.model_copy() for e in analysis.entities]
    with sensitive_values(e.original_text for e in entities):
        pending_entities = [e for e in entities if e.status is ReviewStatus.PENDING]
        if pending is PendingPolicy.FAIL and pending_entities:
            raise PendingReviewError(len(pending_entities))
        fill_missing_placeholders(entities, document)

        replaced = [
            e
            for e in entities
            if e.status is ReviewStatus.APPROVED
            or (e.status is ReviewStatus.PENDING and pending is PendingPolicy.REDACT)
        ]
        rejected = [e for e in entities if e.status is ReviewStatus.REJECTED]

        output = _apply(document, replaced, mode)
        verification = verify_output(
            output,
            replaced,
            rejected,
            scanners if scanners is not None else default_scanners(analysis.entity_types),
        )

    report = AnonymizationReport(
        mode=mode,
        pending_policy=pending,
        replaced_by_type=dict(Counter(e.entity_type for e in replaced)),
        approved=sum(e.status is ReviewStatus.APPROVED for e in entities),
        pending_redacted=len(pending_entities) if pending is PendingPolicy.REDACT else 0,
        rejected=len(rejected),
        warnings=list(analysis.warnings),
        verification=verification,
    )
    return AnonymizationResult(text=output, report=report)


def _apply(
    document: DocumentIR, entities: Sequence[DetectedEntity], mode: AnonymizationMode
) -> str:
    # Absolute spans, merged where they overlap or touch.
    spans: list[tuple[int, int, DetectedEntity]] = []
    for entity in entities:
        offset = document.block(entity.block_id).offset
        spans.append((offset + entity.start, offset + entity.end, entity))
    spans.sort(key=lambda s: (s[0], -s[1]))

    merged: list[tuple[int, int, DetectedEntity]] = []
    for start, end, entity in spans:
        if merged and start < merged[-1][1]:
            prev_start, prev_end, prev_entity = merged[-1]
            winner = max(prev_entity, entity, key=priority)
            merged[-1] = (prev_start, max(prev_end, end), winner)
        else:
            merged.append((start, end, entity))

    text = document.text
    parts: list[str] = []
    position = 0
    for start, end, entity in merged:
        parts.append(text[position:start])
        parts.append(BLACKOUT_TEXT if mode is AnonymizationMode.BLACKOUT else entity.replacement)
        position = end
    parts.append(text[position:])
    return "".join(parts)
