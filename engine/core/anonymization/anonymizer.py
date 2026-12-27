"""Apply reviewed detections to a document.

Which detections are replaced:

* ``approved`` - always;
* ``pending`` - with :attr:`PendingPolicy.REDACT` (default, fail-closed); with
  :attr:`PendingPolicy.FAIL` anonymization is refused while any are left;
* ``rejected`` - never;
* a pending *suggestion* (an organization only a model found) - never, and it does not
  block :attr:`PendingPolicy.FAIL`: it is replaced once approved. The report counts the
  suggestions left.

Overlapping spans are replaced as one: their union is replaced by the replacement of the
highest-priority entity, so no character of an approved span can survive.

The work is split so that it does not depend on a file format:

1. :func:`plan_replacements` decides *what* is replaced, per block (format-independent);
2. an exporter applies the plan to its format (:func:`apply_to_text` for text streams);
3. :func:`verify_surfaces` checks the text that can be read back from the output.

:func:`anonymize` runs all three for documents that have a text stream.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from engine.core.anonymization.models import (
    AnonymizationMode,
    AnonymizationReport,
    AnonymizationResult,
    PendingPolicy,
    PendingReviewError,
    VerificationReport,
)
from engine.core.anonymization.placeholders import fill_missing_placeholders
from engine.core.detection.conflicts import priority
from engine.core.detection.entity_types import DATE_OF_BIRTH, ORGANIZATION
from engine.core.detection.models import (
    AnalysisResult,
    DetectedEntity,
    ProcessingWarning,
    ReviewStatus,
)
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentIR
from engine.core.verification.residual import default_scanners, document_dates, verify_output
from engine.recognizers.base import REDACTION_MARK, DeterministicRecognizer
from engine.safe_logging import sensitive_values

__all__ = [
    "BLACKOUT_TEXT",
    "Replacement",
    "ReplacementPlan",
    "anonymize",
    "apply_to_text",
    "build_report",
    "plan_replacements",
    "verify_surfaces",
]

BLACKOUT_TEXT = REDACTION_MARK * 5
# Surfaces are joined with a blank line so that no value can run across two of them.
SURFACE_SEPARATOR = "\n\n"


@dataclass(frozen=True, slots=True)
class Replacement:
    """Replace ``[start, end)`` of a block with ``text``. Holds no original value."""

    block_id: str
    start: int
    end: int
    text: str
    entity_type: str


@dataclass(frozen=True)
class ReplacementPlan:
    mode: AnonymizationMode
    pending_policy: PendingPolicy
    # Sorted by block order then start; never overlapping inside a block.
    replacements: tuple[Replacement, ...]
    # The entities behind the plan, for verification. They hold original values.
    replaced: tuple[DetectedEntity, ...] = field(repr=False)
    rejected: tuple[DetectedEntity, ...] = field(repr=False)
    approved: int = 0
    pending_redacted: int = 0
    # Pending suggestions, kept: what a model found that nobody approved.
    suggestions_kept: int = 0
    # Every date, month and year of the source document: a date of birth the fresh scan
    # finds among them was seen by the analysis (see verify_output). Values, kept in memory.
    known_dates: frozenset[str] = field(default=frozenset(), repr=False)
    # The changed blocks with the plan applied, a replaced date of birth as a redaction
    # mark: what the date-of-birth scan reads again (see verify_output).
    rescans: tuple[str, ...] = field(default=(), repr=False)
    # Areas of pages painted over by hand: everything under them is removed.
    areas: tuple[PageArea, ...] = ()

    def by_block(self) -> dict[str, list[Replacement]]:
        grouped: dict[str, list[Replacement]] = {}
        for replacement in self.replacements:
            grouped.setdefault(replacement.block_id, []).append(replacement)
        return grouped


def plan_replacements(
    document: DocumentIR,
    analysis: AnalysisResult,
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
    pending: PendingPolicy = PendingPolicy.REDACT,
) -> ReplacementPlan:
    analysis.check_against(document)
    entities = [e.model_copy() for e in analysis.entities]
    with sensitive_values(e.original_text for e in entities):
        suggestions = [e for e in entities if e.suggestion and e.status is ReviewStatus.PENDING]
        pending_entities = [
            e for e in entities if e.status is ReviewStatus.PENDING and not e.suggestion
        ]
        if pending is PendingPolicy.FAIL and pending_entities:
            raise PendingReviewError(len(pending_entities))
        fill_missing_placeholders(entities, document)
        replaced = [
            e
            for e in entities
            if e.status is ReviewStatus.APPROVED
            or (
                e.status is ReviewStatus.PENDING
                and not e.suggestion
                and pending is PendingPolicy.REDACT
            )
        ]
        rejected = [e for e in entities if e.status is ReviewStatus.REJECTED]
        order = {block.id: index for index, block in enumerate(document.blocks)}
        replacements = tuple(_merge(replaced, mode, order))
        births = DATE_OF_BIRTH in analysis.entity_types
        return ReplacementPlan(
            mode=mode,
            pending_policy=pending,
            replacements=replacements,
            replaced=tuple(replaced),
            rejected=tuple(rejected),
            approved=sum(e.status is ReviewStatus.APPROVED for e in entities),
            pending_redacted=len(pending_entities) if pending is PendingPolicy.REDACT else 0,
            suggestions_kept=len(suggestions),
            known_dates=(
                document_dates(block.text for block in document.blocks) if births else frozenset()
            ),
            rescans=_rescans(document, replacements) if births else (),
            areas=tuple(analysis.areas),
        )


def _rescans(document: DocumentIR, replacements: Sequence[Replacement]) -> tuple[str, ...]:
    by_block: dict[str, list[Replacement]] = {}
    for replacement in replacements:
        by_block.setdefault(replacement.block_id, []).append(replacement)
    texts = []
    for block_id, block_replacements in by_block.items():
        text = document.block(block_id).text
        for r in sorted(block_replacements, key=lambda r: r.start, reverse=True):
            # A replaced date of birth took its label with it, whatever replaced it.
            new = BLACKOUT_TEXT if r.entity_type == DATE_OF_BIRTH else r.text
            text = text[: r.start] + new + text[r.end :]
        texts.append(text)
    return tuple(texts)


def _merge(
    entities: Sequence[DetectedEntity], mode: AnonymizationMode, order: dict[str, int]
) -> list[Replacement]:
    """One replacement per union of overlapping spans, in document order."""
    spans = sorted(entities, key=lambda e: (order[e.block_id], e.start, -e.end))
    merged: list[tuple[str, int, int, DetectedEntity]] = []
    for entity in spans:
        if merged and merged[-1][0] == entity.block_id and entity.start < merged[-1][2]:
            block_id, start, end, previous = merged[-1]
            winner = max(previous, entity, key=priority)
            merged[-1] = (block_id, start, max(end, entity.end), winner)
        else:
            merged.append((entity.block_id, entity.start, entity.end, entity))
    return [
        Replacement(
            block_id=block_id,
            start=start,
            end=end,
            text=BLACKOUT_TEXT if mode is AnonymizationMode.BLACKOUT else entity.replacement,
            entity_type=entity.entity_type,
        )
        for block_id, start, end, entity in merged
    ]


def apply_to_text(document: DocumentIR, plan: ReplacementPlan) -> str:
    """Rebuild a document that has a text stream, with the plan applied."""
    if document.text is None:
        raise ValueError(f"{document.format.value} documents have no text stream")
    text = document.text
    parts: list[str] = []
    position = 0
    for replacement in plan.replacements:
        offset = document.block(replacement.block_id).offset
        if offset is None:  # impossible: DocumentIR validation requires offsets with text
            raise ValueError(f"block {replacement.block_id} has no offset")
        start, end = offset + replacement.start, offset + replacement.end
        parts.append(text[position:start])
        parts.append(replacement.text)
        position = end
    parts.append(text[position:])
    return "".join(parts)


def verify_surfaces(
    surfaces: Sequence[str],
    plan: ReplacementPlan,
    entity_types: Sequence[str],
    scanners: Sequence[DeterministicRecognizer] | None = None,
) -> VerificationReport:
    """Check every piece of text that can be read back from the output."""
    with sensitive_values(e.original_text for e in (*plan.replaced, *plan.rejected)):
        return verify_output(
            SURFACE_SEPARATOR.join(surfaces),
            plan.replaced,
            plan.rejected,
            scanners if scanners is not None else default_scanners(entity_types),
            plan.known_dates,
            plan.rescans,
        )


def build_report(
    plan: ReplacementPlan,
    verification: VerificationReport,
    warnings: Sequence[ProcessingWarning] = (),
) -> AnonymizationReport:
    if plan.suggestions_kept:
        warnings = [
            *warnings,
            ProcessingWarning(
                code="suggestions_kept",
                count=plan.suggestions_kept,
                message=f"{plan.suggestions_kept} {ORGANIZATION} suggestion(s) found only by "
                "a language model were kept: approve them in review to replace them.",
            ),
        ]
    return AnonymizationReport(
        mode=plan.mode,
        pending_policy=plan.pending_policy,
        replaced_by_type=dict(Counter(e.entity_type for e in plan.replaced)),
        approved=plan.approved,
        pending_redacted=plan.pending_redacted,
        suggestions_kept=plan.suggestions_kept,
        rejected=len(plan.rejected),
        areas=len(plan.areas),
        warnings=list(warnings),
        verification=verification,
    )


def anonymize(
    document: DocumentIR,
    analysis: AnalysisResult,
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
    pending: PendingPolicy = PendingPolicy.REDACT,
    scanners: Sequence[DeterministicRecognizer] | None = None,
) -> AnonymizationResult:
    """Anonymize a document with a text stream (plain text) in memory."""
    plan = plan_replacements(document, analysis, mode, pending)
    output = apply_to_text(document, plan)
    verification = verify_surfaces([output], plan, analysis.entity_types, scanners)
    return AnonymizationResult(
        text=output, report=build_report(plan, verification, analysis.warnings)
    )
