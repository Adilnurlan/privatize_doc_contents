"""Document pipeline: source -> IR -> (analysis, review) -> export -> verification.

The same steps for every format; only the parser and exporter differ.

Export verification reads the *output* back with the format's parser and checks every
surface it returns. If the output cannot even be read back, verification fails. The
caller writes the output only when verification passed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from engine.core.anonymization.anonymizer import (
    build_report,
    plan_replacements,
    verify_surfaces,
)
from engine.core.anonymization.mapping import MappingEntry, mapping_entries
from engine.core.anonymization.models import (
    AnonymizationMode,
    AnonymizationReport,
    PendingPolicy,
    VerificationReport,
)
from engine.core.anonymization.plan import ReplacementPlan
from engine.core.detection.entity_types import QR_CODE
from engine.core.detection.models import AnalysisResult, ProcessingWarning
from engine.core.document_ir.layout import PageLayout
from engine.core.document_ir.models import DocumentFormat, DocumentIR
from engine.core.pipeline.codes import (
    PAGE_FORMATS,
    PICTURE_FORMATS,
    Code,
    CodeReading,
    check_codes,
    code_surface,
    codes_warning,
    not_codes,
    paint_codes,
    read_codes,
    read_picture_codes,
    with_codes,
    without_codes,
)
from engine.core.pipeline.probe import DocumentTooComplex, ProbeLimits, probe
from engine.exporters.ooxml import failed_pictures
from engine.formats import FormatHandler, detect_format, handler_for
from engine.parsers.base import DocumentError, SourceFile
from engine.recognizers.base import DeterministicRecognizer
from engine.safe_logging import sensitive_values

__all__ = [
    "DocumentTooComplex",
    "ExportOutcome",
    "LoadedDocument",
    "UnsupportedContentError",
    "export_document",
    "load_document",
    "load_untrusted",
    "plan_export",
]


class UnsupportedContentError(DocumentError):
    """The document has content that cannot be inspected; export was not allowed."""


@dataclass(frozen=True)
class LoadedDocument:
    source: SourceFile
    handler: FormatHandler
    document: DocumentIR
    warnings: list[ProcessingWarning] = field(default_factory=list)
    layout: PageLayout | None = field(default=None, repr=False)  # with pages only
    # QR codes: as they were read (None: not looked for in this format), and each by its
    # block of the document.
    reading: CodeReading | None = field(default=None, repr=False)
    codes: Mapping[str, Code] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ExportOutcome:
    data: bytes = field(repr=False)
    report: AnonymizationReport
    # What the placeholders stand for (empty for a blackout): for the encrypted mapping
    # store only, never written with the output.
    mapping: tuple[MappingEntry, ...] = field(default=(), repr=False)


def load_document(source: SourceFile) -> LoadedDocument:
    """Read a document. For a file from outside the engine use :func:`load_untrusted`."""
    return _load(source, detect_format(source))


def load_untrusted(source: SourceFile, limits: ProbeLimits | None = None) -> LoadedDocument:
    """Read a document that anyone may have made: a child process reads it first, with
    limits on time and memory (:mod:`engine.core.pipeline.probe`), and only then the
    engine. Raises :class:`DocumentTooComplex` past a limit."""
    document_format = detect_format(source)
    probe(source, document_format, limits)
    return _load(source, document_format)


def _load(source: SourceFile, document_format: DocumentFormat) -> LoadedDocument:
    handler = handler_for(document_format)
    parsed = handler.parser.parse(source)
    document, layout, warnings = parsed.document, parsed.layout, parsed.warnings
    reading = _codes_of(source, document_format, layout)
    if reading is None:
        return LoadedDocument(source, handler, document, warnings, layout)
    document, codes = with_codes(document, layout, reading)
    warnings = [*warnings, *codes_warning(reading)]
    return LoadedDocument(source, handler, document, warnings, layout, reading, codes)


def _codes_of(
    source: SourceFile, document_format: DocumentFormat, layout: PageLayout | None
) -> CodeReading | None:
    if document_format in PICTURE_FORMATS:
        return read_picture_codes(source)
    if document_format in PAGE_FORMATS and layout is not None:
        return read_codes(source, document_format, len(layout.pages))
    return None


def plan_export(
    loaded: LoadedDocument,
    analysis: AnalysisResult,
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
    pending: PendingPolicy = PendingPolicy.REDACT,
) -> ReplacementPlan:
    """What the export of a document replaces and paints over, its QR codes included."""
    parts = loaded.reading.parts if loaded.reading is not None else ()
    plan = plan_replacements(loaded.document, analysis, mode, pending)
    return paint_codes(plan, loaded.codes, parts)


def export_document(
    loaded: LoadedDocument,
    analysis: AnalysisResult,
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
    pending: PendingPolicy = PendingPolicy.REDACT,
    scanners: Sequence[DeterministicRecognizer] | None = None,
    allow_unsupported: bool = False,
) -> ExportOutcome:
    """Anonymize and verify. Refused while a blocking warning stands, unless allowed."""
    blocking = [w for w in loaded.warnings if w.blocking]
    if blocking and not allow_unsupported:
        raise UnsupportedContentError(
            "; ".join(w.message for w in blocking) + " Use --allow-unsupported to export anyway."
        )
    check_areas = loaded.handler.failed_areas
    if analysis.areas and check_areas is None:
        raise UnsupportedContentError("this format has no pages: nothing can be painted over")
    plan = plan_export(loaded, analysis, mode, pending)
    with sensitive_values(e.original_text for e in (*plan.replaced, *plan.rejected)):
        document = without_codes(loaded.document)
        exported = loaded.handler.exporter.export(loaded.source, document, plan)
        output = SourceFile(loaded.source.name, exported.data)
        try:
            surfaces = loaded.handler.parser.surfaces(output)
        except DocumentError:
            verification = VerificationReport(passed=False, readable=False)
        else:
            verification = _verified(loaded, analysis, plan, output, surfaces, scanners)
            failed = check_areas(output, plan.areas) if check_areas and plan.areas else []
            if failed:
                verification = verification.model_copy(
                    update={"passed": False, "areas_failed": tuple(failed)}
                )
    report = build_report(plan, verification, [*analysis.warnings, *exported.warnings])
    return ExportOutcome(exported.data, report, mapping_entries(loaded.document, plan))


def _verified(
    loaded: LoadedDocument,
    analysis: AnalysisResult,
    plan: ReplacementPlan,
    output: SourceFile,
    surfaces: Sequence[str],
    scanners: Sequence[DeterministicRecognizer] | None,
) -> VerificationReport:
    """The check of the output's text, and of its QR codes where they were looked for."""
    reading = None
    if loaded.reading is not None:
        reading = _codes_of(output, loaded.document.format, loaded.layout)
    if loaded.reading is None or reading is None:
        return verify_surfaces(surfaces, plan, analysis.entity_types, scanners)
    if QR_CODE not in analysis.entity_types:
        # What they say was analyzed as text, and is checked as text.
        surfaces = [*surfaces, *(code_surface(c.text) for c in reading.codes if c.text)]
    # A code's own text is looked for in codes only: the page may print the same link.
    of_text = replace(
        plan,
        replaced=not_codes(plan.replaced, loaded.codes),
        rejected=not_codes(plan.rejected, loaded.codes),
    )
    verification = verify_surfaces(surfaces, of_text, analysis.entity_types, scanners)
    verification = check_codes(
        verification, reading, plan, loaded.reading, loaded.codes, analysis.entity_types
    )
    left = len(failed_pictures(output, plan.pictures)) if plan.pictures else 0
    if left:  # something of a code is still in its picture
        residual = Counter(verification.residual_by_type) | Counter({QR_CODE: left})
        verification = verification.model_copy(
            update={"passed": False, "residual_by_type": dict(residual)}
        )
    return verification
