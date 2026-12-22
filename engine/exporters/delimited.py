"""CSV and TSV: replace values in place, keep everything else byte-for-byte.

* Inside a quoted field a ``"`` in a replacement is written as ``""``.
* An unquoted field cannot take the delimiter, a quote or a line break; such a
  replacement (only possible as a hand-written override) is refused rather than allowed
  to shift columns.
* The output keeps the input's encoding and BOM. If a replacement cannot be encoded
  (``█`` in Windows-1251), the output is UTF-8 with a BOM, so spreadsheet programs still
  read it correctly, and a warning says so.
"""

from __future__ import annotations

import codecs
from dataclasses import replace

from engine.core.anonymization.anonymizer import ReplacementPlan, apply_to_text
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.delimited import CsvField, decode_csv, scan

__all__ = ["CsvExporter"]


class CsvExporter:
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        decoded = decode_csv(source.data, source.suffix)
        if decoded.text != document.text:
            raise DocumentError("the file changed since it was parsed")
        fields = {
            f"r{f.row}c{f.column}": f
            for f in scan(decoded.text, decoded.delimiter, start=decoded.data_start)
        }
        escaped = tuple(
            replace(r, text=_escape(r.text, fields[r.block_id], decoded.delimiter, r.block_id))
            for r in plan.replacements
        )
        output = apply_to_text(document, replace(plan, replacements=escaped))

        warnings: list[ProcessingWarning] = []
        try:
            data = decoded.bom + output.encode(decoded.encoding)
        except UnicodeEncodeError:
            data = codecs.BOM_UTF8 + output.encode("utf-8")
            warnings.append(
                ProcessingWarning(
                    code="csv_encoding_changed",
                    message=f"A replacement cannot be written in {decoded.encoding}; "
                    "the output is UTF-8 with a BOM.",
                )
            )
        return ExportResult(data, warnings)


def _escape(text: str, field: CsvField, delimiter: str, block_id: str) -> str:
    if field.quoted:
        return text.replace('"', '""')
    if any(c in text for c in (delimiter, '"', "\r", "\n")):
        raise DocumentError(
            f"the replacement for cell {block_id} contains a quote, line break or the "
            "delimiter, which an unquoted CSV field cannot hold; choose another replacement"
        )
    return text
