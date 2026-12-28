"""Text in images, for the formats that hold images (image files, DOCX, XLSX, PDF).

Each format finds its images and keeps its own block ids; this module reads one image
into OCR blocks, counts what was and was not read for the warnings, and writes an image
back with values removed and without metadata.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageArea
from engine.ocr.base import OcrEngine, OcrError
from engine.ocr.images import (
    Cut,
    ImageError,
    Picture,
    decode,
    encode,
    image_format,
    recognize,
    redact,
    too_small,
    without_metadata,
)
from engine.ocr.layout import Box, OcrBlock, ocr_blocks, value_lines

__all__ = [
    "ImageCounts",
    "ImageEdit",
    "area_box",
    "metadata_warning",
    "read_image",
    "read_picture",
    "rewrite_image",
    "rewrite_picture",
]


@dataclass(frozen=True, slots=True)
class ImageEdit:
    """A replacement in one OCR block of an image."""

    block: OcrBlock
    start: int
    end: int
    text: str


@dataclass
class ImageCounts:
    read: int = 0
    unsure: int = 0
    small: int = 0
    failed: int = 0
    not_read: int = 0  # formats OCR does not read, undecodable, or no OCR engine
    engine: str = ""

    def warnings(self) -> list[ProcessingWarning]:
        warnings = []
        if self.read:
            warnings.append(
                ProcessingWarning(
                    code="images_ocr",
                    count=self.read,
                    message=f"{self.read} image(s) were read with OCR ({self.engine}); values "
                    "found in them are removed from the image pixels. OCR can misread or miss "
                    "text: check the images.",
                )
            )
        if self.unsure:
            warnings.append(
                ProcessingWarning(
                    code="images_ocr_low_confidence",
                    count=self.unsure,
                    message=f"OCR is unsure of the text in {self.unsure} image(s), so personal "
                    "data in them may be missed. Check those images yourself: export is "
                    "refused until you confirm that you have.",
                    blocking=True,
                )
            )
        if self.failed:
            warnings.append(
                ProcessingWarning(
                    code="images_ocr_failed",
                    count=self.failed,
                    message=f"OCR failed on {self.failed} image(s): their text cannot be "
                    "detected or removed. Export is refused unless unsupported content is "
                    "explicitly allowed; they are then kept unchanged.",
                    blocking=True,
                )
            )
        if self.small:
            warnings.append(
                ProcessingWarning(
                    code="images_too_small",
                    count=self.small,
                    message=f"{self.small} small image(s) (icons, rules) were not read.",
                )
            )
        if self.not_read:
            warnings.append(
                ProcessingWarning(
                    code="images_not_inspected",
                    count=self.not_read,
                    message=f"{self.not_read} image(s) were not inspected (no OCR engine "
                    "is installed, or an image OCR does not read: EMF, WMF, SVG, GIF, TIFF, "
                    "masks, very large images): text in them is not detected. In DOCX and "
                    "XLSX, QR codes are looked for in PNG and JPEG images only. Check them "
                    "yourself.",
                )
            )
        return warnings


def metadata_warning(count: int) -> ProcessingWarning:
    return ProcessingWarning(
        code="images_metadata_removed",
        count=count,
        message=f"Image metadata (EXIF with location and camera, XMP, comments) of {count} "
        "image(s) is removed on export.",
    )


def read_picture(picture: Picture, ocr: OcrEngine, counts: ImageCounts) -> list[OcrBlock] | None:
    """OCR blocks of a decoded image (possibly none), or None when it was not read."""
    if too_small(picture):
        counts.small += 1
        return None
    try:
        page = recognize(ocr, picture)
    except OcrError:
        counts.failed += 1
        return None
    counts.read += 1
    counts.engine = ocr.name
    counts.unsure += page.unsure
    return ocr_blocks(page)


def read_image(data: bytes, ocr: OcrEngine | None, counts: ImageCounts) -> list[OcrBlock] | None:
    """OCR blocks of a PNG or JPEG file's bytes, or None when it was not read."""
    if ocr is None or image_format(data) is None:
        counts.not_read += 1
        return None
    try:
        picture = decode(data)
    except ImageError:
        counts.not_read += 1
        return None
    return read_picture(picture, ocr, counts)


def rewrite_picture(
    picture: Picture, edits: Sequence[ImageEdit], blackout: bool, areas: Sequence[PageArea] = ()
) -> tuple[int, int]:
    """Remove the edited values from the pixels in place, and paint the areas over in
    black; (drawn small, not drawn)."""
    cuts = [
        Cut(tuple(value_lines(e.block, e.start, e.end)), "" if blackout else e.text) for e in edits
    ]
    drawn = redact(picture, cuts, blackout)
    redact(picture, [Cut((area_box(area, picture),)) for area in areas], blackout=True)
    return drawn


def area_box(area: PageArea, picture: Picture) -> Box:
    """The area in the picture's pixels."""
    width, height = picture.width, picture.height
    return (
        area.x * width,
        area.y * height,
        (area.x + area.width) * width,
        (area.y + area.height) * height,
    )


def rewrite_image(
    data: bytes, edits: Sequence[ImageEdit], blackout: bool, areas: Sequence[PageArea] = ()
) -> tuple[bytes, tuple[int, int]]:
    """The image file with the values removed and the areas painted over, without metadata,
    and (small, undrawable)."""
    if not edits and not areas:
        return without_metadata(data), (0, 0)
    picture = decode(data)
    drawn = rewrite_picture(picture, edits, blackout, areas)
    return encode(picture), drawn
