"""Per-document report: what was inspected, what was found and replaced, what could not
be inspected, what the export changed besides the replacements, and verification.

The report holds counts, warning codes and messages only: no values, no file name, no
sheet names (each of them can be personal data). It can be stored or shown anywhere.
Warnings are grouped by what they ask of the user (``WarningKind``); every warning code
the engine emits has a kind (a test checks it).

The report never states that a document is anonymized: it says what was checked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from engine import __version__
from engine.core.anonymization.models import (
    AnonymizationMode,
    AnonymizationReport,
    PendingPolicy,
    VerificationReport,
)
from engine.core.detection.models import AnalysisResult, ProcessingWarning, ReviewStatus
from engine.core.document_ir.models import DocumentFormat, DocumentIR

__all__ = [
    "REPORT_SCHEMA_VERSION",
    "STATEMENT",
    "WARNING_KINDS",
    "DocumentReport",
    "HumanReview",
    "ReportWarning",
    "WarningKind",
    "build_document_report",
    "warning_kind",
]

REPORT_SCHEMA_VERSION = 1
STATEMENT = (
    "Automatic detection is never complete. This report lists what was checked and what "
    "was not; it does not prove that the document holds no personal data. Check the "
    "output before sharing it."
)


class WarningKind(StrEnum):
    # Content the engine could not check: it is kept as is, or the export was refused.
    NOT_INSPECTED = "not_inspected"
    # Content that was checked, but with less than full detection.
    LIMITED = "limited"
    # Content that was checked and that people tend to overlook: worth a look.
    ATTENTION = "attention"
    # What the export changed besides the replacements.
    CHANGED = "changed"


WARNING_KINDS: dict[str, WarningKind] = {
    # not inspected
    "codes_not_read": WarningKind.NOT_INSPECTED,
    "embedded_content": WarningKind.NOT_INSPECTED,
    "image_file_not_read": WarningKind.NOT_INSPECTED,
    "images_not_inspected": WarningKind.NOT_INSPECTED,
    "images_ocr_failed": WarningKind.NOT_INSPECTED,
    "images_too_small": WarningKind.NOT_INSPECTED,
    "pdf_javascript": WarningKind.NOT_INSPECTED,
    "pdf_ocr_failed": WarningKind.NOT_INSPECTED,
    "pdf_scanned_pages": WarningKind.NOT_INSPECTED,
    "pdf_unreadable_text": WarningKind.NOT_INSPECTED,
    "xlsx_external_links": WarningKind.NOT_INSPECTED,
    "xlsx_printer_settings": WarningKind.NOT_INSPECTED,
    "xlsx_revision_log": WarningKind.NOT_INSPECTED,
    # limited detection
    "codes_unreadable": WarningKind.LIMITED,
    "csv_unterminated_quote": WarningKind.LIMITED,
    "dates_without_birth_label": WarningKind.LIMITED,
    "encoding_cp1251": WarningKind.LIMITED,
    "kk_ner_unavailable": WarningKind.LIMITED,
    # read with OCR: detection is as good as the reading
    "images_ocr": WarningKind.LIMITED,
    "images_ocr_low_confidence": WarningKind.LIMITED,
    "pdf_ocr_pages": WarningKind.LIMITED,
    "pdf_ocr_low_confidence": WarningKind.LIMITED,
    "ru_ner_fallback": WarningKind.LIMITED,
    "placeholder_collision": WarningKind.LIMITED,
    # model suggestions nobody approved were kept
    "suggestions_kept": WarningKind.LIMITED,
    "xlsx_formulas_without_values": WarningKind.LIMITED,
    # worth a look
    "docx_comments": WarningKind.ATTENTION,
    "docx_hidden_text": WarningKind.ATTENTION,
    "docx_tracked_changes": WarningKind.ATTENTION,
    "pdf_annotations": WarningKind.ATTENTION,
    "pdf_invisible_text": WarningKind.ATTENTION,
    "pdf_layers": WarningKind.ATTENTION,
    "pdf_pending_redactions": WarningKind.ATTENTION,
    "xlsx_comments": WarningKind.ATTENTION,
    "xlsx_hidden_rows_columns": WarningKind.ATTENTION,
    "xlsx_hidden_sheets": WarningKind.ATTENTION,
    "xlsx_pivot_caches": WarningKind.ATTENTION,
    # changed by the export
    "csv_encoding_changed": WarningKind.CHANGED,
    "docx_identity_removed": WarningKind.CHANGED,
    "docx_thumbnail_removed": WarningKind.CHANGED,
    "docx_values_removed": WarningKind.CHANGED,
    "image_placeholder_small": WarningKind.CHANGED,
    "image_replacement_not_drawn": WarningKind.CHANGED,
    "images_metadata_removed": WarningKind.CHANGED,
    "images_vector_removed": WarningKind.CHANGED,
    "pdf_area_drawings_removed": WarningKind.CHANGED,
    "pdf_identity_removed": WarningKind.CHANGED,
    "pdf_layout_changed": WarningKind.CHANGED,
    "pdf_placeholder_small": WarningKind.CHANGED,
    "pdf_replacement_not_drawn": WarningKind.CHANGED,
    "xlsx_formula_text_changed": WarningKind.CHANGED,
    "xlsx_identity_removed": WarningKind.CHANGED,
    "xlsx_numbers_to_text": WarningKind.CHANGED,
    "xlsx_thumbnail_removed": WarningKind.CHANGED,
    "xlsx_values_removed": WarningKind.CHANGED,
}


def warning_kind(warning: ProcessingWarning) -> WarningKind:
    # Content that blocks the export could not be inspected, whatever its code. An
    # unknown code is shown as worth a look rather than hidden.
    if warning.blocking:
        return WarningKind.NOT_INSPECTED
    return WARNING_KINDS.get(warning.code, WarningKind.ATTENTION)


class HumanReview(StrEnum):
    NONE = "none"  # nothing was decided by a person: every detection was replaced
    PARTIAL = "partial"  # some detections were decided, the rest replaced unreviewed
    COMPLETE = "complete"  # every detection was approved or rejected


class ReportWarning(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    kind: WarningKind
    message: str
    count: int | None = None
    pages: tuple[int, ...] | None = None
    blocking: bool = False


class Inspected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    blocks: int
    blocks_by_kind: dict[str, int]
    pages: int = 0
    sheets: int = 0
    parts: int = 0


class Found(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    detections: int
    by_type: dict[str, int]
    by_method: dict[str, int]
    by_status: dict[str, int]
    # Where the detections are, by kind of block (paragraph, comment, metadata, ...).
    by_place: dict[str, int]
    overlapping: int = 0


class DocumentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = REPORT_SCHEMA_VERSION
    engine_version: str = __version__
    format: DocumentFormat
    source_sha256: str
    source_size: int
    # Set only when the output passed verification and may be written.
    output_sha256: str | None = None
    output_size: int | None = None
    mode: AnonymizationMode
    pending_policy: PendingPolicy
    human_review: HumanReview
    allow_unsupported: bool = False
    # Why nothing was exported, when the export was refused before verification.
    refused: str | None = None
    inspected: Inspected
    found: Found
    replaced_by_type: dict[str, int] = Field(default_factory=dict)
    approved: int = 0
    pending_redacted: int = 0
    suggestions_kept: int = 0
    rejected: int = 0
    # Areas painted over by hand; one for every page counts once.
    areas: int = 0
    warnings: list[ReportWarning] = Field(default_factory=list)
    verification: VerificationReport | None = None
    statement: str = STATEMENT

    def warnings_of(self, kind: WarningKind) -> list[ReportWarning]:
        return [w for w in self.warnings if w.kind is kind]


def build_document_report(
    document: DocumentIR,
    source_size: int,
    analysis: AnalysisResult,
    mode: AnonymizationMode,
    pending: PendingPolicy,
    export: AnonymizationReport | None = None,
    output: bytes | None = None,
    allow_unsupported: bool = False,
    refused: str | None = None,
    parse_warnings: Sequence[ProcessingWarning] = (),
) -> DocumentReport:
    """``export`` is None when the export was refused (``refused`` says why).
    ``output`` is given only when it passed verification."""
    import hashlib

    # A suggestion left pending was kept, not replaced unreviewed: it is no undecided
    # detection.
    statuses = Counter(
        e.status
        for e in analysis.entities
        if not (e.suggestion and e.status is ReviewStatus.PENDING)
    )
    decided = statuses[ReviewStatus.APPROVED] + statuses[ReviewStatus.REJECTED]
    if decided == 0:
        review = HumanReview.NONE
    elif statuses[ReviewStatus.PENDING]:
        review = HumanReview.PARTIAL
    else:
        review = HumanReview.COMPLETE

    kinds = {block.id: block.kind.value for block in document.blocks}
    origins = [block.origin for block in document.blocks]
    inspected = Inspected(
        blocks=len(document.blocks),
        blocks_by_kind=dict(sorted(Counter(kinds.values()).items())),
        pages=len({o.page for o in origins if o.page is not None}),
        sheets=len({o.sheet for o in origins if o.sheet is not None}),
        parts=len({o.part for o in origins if o.part is not None}),
    )
    entities = analysis.entities
    found = Found(
        detections=len(entities),
        by_type=_sorted_counts(e.entity_type for e in entities),
        by_method=_sorted_counts(e.detection_method.value for e in entities),
        by_status=_sorted_counts(e.status.value for e in entities),
        by_place=_sorted_counts(kinds.get(e.block_id, "unknown") for e in entities),
        overlapping=sum(e.conflict for e in entities),
    )

    seen: dict[tuple[str, str], ProcessingWarning] = {}
    sources = [*parse_warnings, *analysis.warnings, *(export.warnings if export else ())]
    for warning in sources:
        seen.setdefault((warning.code, warning.message), warning)
    warnings = [
        ReportWarning(
            code=w.code,
            kind=warning_kind(w),
            message=w.message,
            count=w.count,
            pages=w.pages,
            blocking=w.blocking,
        )
        for w in seen.values()
    ]
    kind_order = list(WarningKind)
    warnings.sort(key=lambda w: kind_order.index(w.kind))

    return DocumentReport(
        format=document.format,
        source_sha256=document.source_sha256,
        source_size=source_size,
        output_sha256=hashlib.sha256(output).hexdigest() if output is not None else None,
        output_size=len(output) if output is not None else None,
        mode=mode,
        pending_policy=pending,
        human_review=review,
        allow_unsupported=allow_unsupported,
        refused=refused,
        inspected=inspected,
        found=found,
        replaced_by_type=dict(sorted(export.replaced_by_type.items())) if export else {},
        approved=export.approved if export else 0,
        pending_redacted=export.pending_redacted if export else 0,
        suggestions_kept=export.suggestions_kept if export else 0,
        rejected=export.rejected if export else 0,
        areas=export.areas if export else 0,
        warnings=warnings,
        verification=export.verification if export else None,
    )


def _sorted_counts(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))
