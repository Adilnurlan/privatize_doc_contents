"""Document pipeline: source -> IR -> (analysis, review) -> export -> verification.

The same steps for every format; only the parser and exporter differ.

Export verification reads the *output* back with the format's parser and checks every
surface it returns. If the output cannot even be read back, verification fails. The
caller writes the output only when verification passed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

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
from engine.core.detection.models import AnalysisResult, ProcessingWarning
from engine.core.document_ir.layout import PageLayout
from engine.core.document_ir.models import DocumentFormat, DocumentIR
from engine.core.pipeline.probe import DocumentTooComplex, ProbeLimits, probe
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
    return LoadedDocument(source, handler, parsed.document, parsed.warnings, parsed.layout)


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
    plan = plan_replacements(loaded.document, analysis, mode, pending)
    with sensitive_values(e.original_text for e in (*plan.replaced, *plan.rejected)):
        exported = loaded.handler.exporter.export(loaded.source, loaded.document, plan)
        output = SourceFile(loaded.source.name, exported.data)
        try:
            surfaces = loaded.handler.parser.surfaces(output)
        except DocumentError:
            verification = VerificationReport(passed=False, readable=False)
        else:
            verification = verify_surfaces(surfaces, plan, analysis.entity_types, scanners)
            failed = check_areas(output, plan.areas) if check_areas and plan.areas else []
            if failed:
                verification = verification.model_copy(
                    update={"passed": False, "areas_failed": tuple(failed)}
                )
    report = build_report(plan, verification, [*analysis.warnings, *exported.warnings])
    return ExportOutcome(exported.data, report, mapping_entries(loaded.document, plan))
