"""Image files (PNG, JPEG), read with OCR (Phase 4, step 7; ADR 0019).

The image is decoded as a viewer shows it (EXIF orientation applied) and read with the
installed OCR engine; each OCR paragraph is a block. Without an OCR engine nothing in
the file can be checked, so the export is refused unless explicitly allowed. The
exporter removes found values from the pixels and writes the image without metadata.
"""

from __future__ import annotations

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageLayout, PageSize
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageCounts, metadata_warning, read_picture
from engine.ocr.images import ImageError, Picture, decode
from engine.ocr.layout import OcrBlock
from engine.parsers.base import DocumentError, ParseResult, SourceFile

__all__ = ["ImageParser", "block_id", "read_image_file"]

MAX_PIXELS = 200_000_000  # a larger image is refused rather than decoded


def block_id(number: int) -> str:
    return f"image#ocr{number}"


def decode_file(data: bytes) -> Picture:
    try:
        picture = decode(data)
    except ImageError as error:
        raise DocumentError(str(error)) from error
    if picture.width * picture.height > MAX_PIXELS:
        raise DocumentError("the image is too large")
    return picture


def read_image_file(
    data: bytes, ocr: OcrSource | None
) -> tuple[Picture, list[OcrBlock], list[ProcessingWarning]]:
    picture = decode_file(data)
    engine = ocr() if ocr is not None else None
    warnings: list[ProcessingWarning] = []
    blocks: list[OcrBlock] = []
    if engine is None:
        warnings.append(
            ProcessingWarning(
                code="image_file_not_read",
                message="The file is an image and no OCR engine is installed: its text "
                "cannot be detected or removed. Export is refused unless unsupported "
                "content is explicitly allowed; the image is then kept as it is, without "
                "its metadata.",
                blocking=True,
            )
        )
    else:
        counts = ImageCounts()
        blocks = read_picture(picture, engine, counts) or []
        warnings.extend(counts.warnings())
    warnings.append(metadata_warning(1))
    return picture, blocks, warnings


class ImageParser:
    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def parse(self, source: SourceFile) -> ParseResult:
        picture, blocks, warnings = read_image_file(source.data, self._ocr)
        document = DocumentIR(
            format=DocumentFormat.IMAGE,
            source_name=source.name,
            source_sha256=source.sha256,
            blocks=tuple(
                TextBlock(
                    id=block_id(b.number),
                    kind=BlockKind.IMAGE_TEXT,
                    text=b.text,
                    origin=BlockOrigin(),
                )
                for b in blocks
                if b.text.strip()
            ),
        )
        width, height = picture.width, picture.height
        layout = PageLayout((PageSize(width, height),))
        for b in blocks:
            layout.add(
                block_id(b.number),
                1,
                (
                    (
                        None
                        if box is None
                        else (box[0] / width, box[1] / height, box[2] / width, box[3] / height),
                        line,
                    )
                    for box, line in zip(b.boxes, b.lines, strict=True)
                ),
            )
        return ParseResult(document, warnings, layout)

    def surfaces(self, source: SourceFile) -> list[str]:
        """The output's text as OCR reads it; written images carry no metadata."""
        _, blocks, _ = read_image_file(source.data, self._ocr)
        return [b.text for b in blocks]
