"""What every format exporter provides.

An exporter applies a :class:`ReplacementPlan` to the original file and returns the new
file's bytes. It must change nothing outside the planned replacements (and the metadata
clean-up its format requires), and report anything it could not handle as a warning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.parsers.base import SourceFile

__all__ = ["ExportResult", "Exporter"]


@dataclass(frozen=True)
class ExportResult:
    data: bytes = field(repr=False)
    warnings: list[ProcessingWarning] = field(default_factory=list)


class Exporter(Protocol):
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult: ...
