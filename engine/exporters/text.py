"""Plain text: the original text with the replacements applied, written as UTF-8."""

from __future__ import annotations

from engine.core.anonymization.anonymizer import ReplacementPlan, apply_to_text
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.parsers.base import SourceFile

__all__ = ["TextExporter"]


class TextExporter:
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        return ExportResult(apply_to_text(document, plan).encode("utf-8"))
