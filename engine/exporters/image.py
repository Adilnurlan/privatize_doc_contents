"""Image files: found values removed from the pixels, written without metadata.

The image is read again (OCR results are cached by image, so it reads as reviewed). A
changed image is encoded anew from its pixels in its own format (JPEG at quality 95); an
unchanged one only loses its metadata. Placeholders are written in the removed areas
when Helvetica can draw them; blackout fills them black.
"""

from __future__ import annotations

from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageEdit, rewrite_picture
from engine.ocr.images import encode, without_metadata
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.image import block_id, read_image_file

__all__ = ["ImageExporter", "drawing_warnings"]


class ImageExporter:
    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        picture, blocks, _ = read_image_file(source.data, self._ocr)
        by_id = {block_id(b.number): b for b in blocks}
        for ir_block in document.blocks:
            if ir_block.id not in by_id or by_id[ir_block.id].text != ir_block.text:
                raise DocumentError("the file changed since it was parsed")
        edits = [ImageEdit(by_id[r.block_id], r.start, r.end, r.text) for r in plan.replacements]
        if not edits:
            return ExportResult(without_metadata(source.data))
        small, undrawable = rewrite_picture(picture, edits, plan.mode.value == "blackout")
        return ExportResult(encode(picture), drawing_warnings(small, undrawable))


def drawing_warnings(small: int, undrawable: int) -> list[ProcessingWarning]:
    warnings = []
    if small:
        warnings.append(
            ProcessingWarning(
                code="image_placeholder_small",
                count=small,
                message=f"{small} placeholder(s) in images had to be drawn very small to fit "
                "the removed text's place.",
            )
        )
    if undrawable:
        warnings.append(
            ProcessingWarning(
                code="image_replacement_not_drawn",
                count=undrawable,
                message=f"{undrawable} replacement text(s) in images could not be drawn "
                "(characters outside the built-in font, or too little room); the area was "
                "left blank.",
            )
        )
    return warnings
