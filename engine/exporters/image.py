"""Image files: found values removed from the pixels, written without metadata.

The image is read again (OCR results are cached by image, so it reads as reviewed). A
changed image is encoded anew from its pixels in its own format (JPEG at quality 95); an
unchanged one only loses its metadata. Placeholders are written in the removed areas
when Helvetica can draw them; blackout fills them black, and so are the areas painted
over by hand.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from engine.core.anonymization.plan import Replacement, ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageEdit, rewrite_picture
from engine.ocr.images import Cut, ImageFormat, Picture, encode, redact, without_metadata
from engine.ocr.layout import Box, OcrBlock
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.image import block_id, decode_file, read_image_file

__all__ = ["ImageExporter", "drawing_warnings", "failed_image_areas", "redacted_picture"]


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
        if not plan.replacements and not plan.areas:
            return ExportResult(without_metadata(source.data))
        drawn = _redact(picture, by_id, plan.replacements, plan.areas, plan.mode.value)
        return ExportResult(encode(picture), drawing_warnings(*drawn))


def redacted_picture(
    data: bytes,
    ocr: OcrSource | None,
    replacements: Sequence[Replacement],
    areas: Sequence[PageArea],
    mode: str,
) -> Picture:
    """The image as the export would leave it, by the export's own code. Nothing is
    checked or written."""
    picture, blocks, _ = read_image_file(data, ocr)
    by_id = {block_id(b.number): b for b in blocks}
    if any(r.block_id not in by_id for r in replacements):
        raise DocumentError("the image does not read as it did")
    _redact(picture, by_id, replacements, areas, mode)
    return picture


def _redact(
    picture: Picture,
    blocks: Mapping[str, OcrBlock],
    replacements: Sequence[Replacement],
    areas: Sequence[PageArea],
    mode: str,
) -> tuple[int, int]:
    """Change the picture; returns placeholders (drawn small, not drawn)."""
    edits = [ImageEdit(blocks[r.block_id], r.start, r.end, r.text) for r in replacements]
    drawn = rewrite_picture(picture, edits, mode == "blackout")
    cuts = [Cut((_pixels(area, picture),)) for area in areas if area.on(1)]
    redact(picture, cuts, blackout=True)
    return drawn


def _pixels(area: PageArea, picture: Picture) -> Box:
    width, height = picture.width, picture.height
    return (
        area.x * width,
        area.y * height,
        (area.x + area.width) * width,
        (area.y + area.height) * height,
    )


def failed_image_areas(output: SourceFile, areas: Sequence[PageArea]) -> list[int]:
    """[1] when something is left under an area of an exported image: every pixel there
    must be black (almost, at the edges of a JPEG's blocks)."""
    picture = decode_file(output.data)
    jpeg = picture.format is ImageFormat.JPEG
    for area in areas:
        if not area.on(1):
            continue
        x0, y0, x1, y1 = (round(v) for v in _pixels(area, picture))
        edge = min(16 if jpeg else 1, (x1 - x0) // 4, (y1 - y0) // 4)
        inner = picture.pixels[y0 + edge : y1 - edge, x0 + edge : x1 - edge]
        channels = inner.shape[2] - int(picture.alpha)
        if inner[:, :, :channels].size and inner[:, :, :channels].max() > (24 if jpeg else 0):
            return [1]
        if picture.alpha and inner[:, :, channels:].size and inner[:, :, channels:].min() < 255:
            return [1]
    return []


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
