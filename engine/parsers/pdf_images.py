"""Images of PDF pages that have text (ADR 0019): read one by one, rewritten in place.

Each image object is decoded at its own resolution (with its soft mask, so transparent
parts read as white) and read with OCR once, however many pages show it. A found value
is removed from the pixels of the image object itself, so the page text around the
image is not touched, and every page that shows the image shows the new pixels.

Scanned pages are read differently, rendered whole (ADR 0018); images on them are not
read again here.

A rewritten image is stored anew: grey or RGB, 8 bits, Flate (or JPEG at quality 95 if
it was a JPEG), with a new soft mask if it had transparency; keys that described the old
encoding (decode arrays, colour-key masks, alternates, XMP) go. An unchanged JPEG loses
its metadata segments (EXIF with location, XMP, comments) losslessly, and any image its
XMP.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from engine.ocr.images import (
    ImageError,
    ImageFormat,
    Picture,
    encode,
    from_pixmap,
    jpeg_without_metadata,
)

__all__ = [
    "MAX_PIXELS",
    "PdfImage",
    "has_metadata",
    "load_picture",
    "page_images",
    "remove_metadata",
    "write_picture",
]

# Larger images are not decoded (memory): they are reported as not inspected.
MAX_PIXELS = 100_000_000
_DCT = "DCTDecode"
# Keys of an image dictionary that describe the old encoding or carry metadata.
_STALE_KEYS = (
    "Decode",
    "DecodeParms",
    "Mask",
    "SMask",
    "SMaskInData",
    "ImageMask",
    "Alternates",
    "Metadata",
)


@dataclass(frozen=True, slots=True)
class PdfImage:
    xref: int
    smask: int  # 0 if none
    width: int
    height: int
    filter: str  # the first filter, "" if none

    @property
    def jpeg(self) -> bool:
        return self.filter == _DCT


def page_images(page: Any) -> list[PdfImage]:
    """The image objects a page shows (directly or in its forms), each once."""
    seen: set[int] = set()
    images = []
    for xref, smask, width, height, *_rest, name_filter, _referencer in page.get_images(full=True):
        if xref in seen:
            continue
        seen.add(xref)
        images.append(PdfImage(xref, smask, width, height, name_filter or ""))
    return images


def load_picture(document: Any, image: PdfImage) -> Picture:
    """The image as decoded, with its soft mask as alpha when the sizes agree."""
    import pymupdf

    if image.width * image.height > MAX_PIXELS:
        raise ImageError("the image is too large")
    try:
        pixmap = pymupdf.Pixmap(document, image.xref)
        if image.smask and not pixmap.alpha:
            mask = pymupdf.Pixmap(document, image.smask)
            if (mask.width, mask.height) == (pixmap.width, pixmap.height) and mask.n == 1:
                pixmap = pymupdf.Pixmap(_colour(pixmap), mask)
    except ImageError:
        raise
    except Exception as error:  # MuPDF raises its own error types
        raise ImageError("the image cannot be decoded") from error
    return from_pixmap(pixmap, ImageFormat.JPEG if image.jpeg else ImageFormat.PNG)


def _colour(pixmap: Any) -> Any:
    """A pixmap PyMuPDF can combine with a mask: grey or RGB."""
    import pymupdf

    if pixmap.colorspace is None or pixmap.colorspace.n in (1, 3):
        return pixmap
    return pymupdf.Pixmap(pymupdf.csRGB, pixmap)


def write_picture(document: Any, image: PdfImage, picture: Picture) -> None:
    """Store the picture's pixels as the image object (every page showing it changes)."""
    xref = image.xref
    pixels = picture.pixels
    channels = pixels.shape[2] - int(picture.alpha)
    for key in _STALE_KEYS:
        if document.xref_get_key(xref, key)[0] != "null":
            document.xref_set_key(xref, key, "null")  # a null value is no value
    if picture.format is ImageFormat.JPEG and not picture.alpha:
        document.update_stream(xref, encode(picture), compress=False)
        document.xref_set_key(xref, "Filter", f"/{_DCT}")
    else:
        colour = np.ascontiguousarray(pixels[:, :, :channels]).tobytes()
        document.update_stream(xref, colour, compress=True)
    document.xref_set_key(xref, "Width", str(picture.width))
    document.xref_set_key(xref, "Height", str(picture.height))
    document.xref_set_key(xref, "BitsPerComponent", "8")
    document.xref_set_key(xref, "ColorSpace", "/DeviceGray" if channels == 1 else "/DeviceRGB")
    if picture.alpha:
        mask = document.get_new_xref()
        document.update_object(
            mask,
            f"<</Type/XObject/Subtype/Image/Width {picture.width}/Height {picture.height}"
            "/ColorSpace/DeviceGray/BitsPerComponent 8>>",
        )
        alpha = np.ascontiguousarray(pixels[:, :, channels]).tobytes()
        document.update_stream(mask, alpha, compress=True)
        document.xref_set_key(xref, "SMask", f"{mask} 0 R")


def has_metadata(document: Any, image: PdfImage) -> bool:
    """Whether the image carries XMP, or a JPEG with metadata segments."""
    if document.xref_get_key(image.xref, "Metadata")[0] != "null":
        return True
    if not _raw_jpeg(document, image):
        return False
    data = document.xref_stream_raw(image.xref)
    return bool(data) and jpeg_without_metadata(data) != data


def remove_metadata(document: Any, image: PdfImage) -> None:
    """Remove the image's XMP and its JPEG metadata segments, without re-encoding."""
    if document.xref_get_key(image.xref, "Metadata")[0] != "null":
        document.xref_set_key(image.xref, "Metadata", "null")
    if not _raw_jpeg(document, image):
        return
    data = document.xref_stream_raw(image.xref)
    stripped = jpeg_without_metadata(data) if data else data
    if stripped != data:
        # The stream is written as it is: update_stream drops the filter, set it again.
        parameters = document.xref_get_key(image.xref, "DecodeParms")
        document.update_stream(image.xref, stripped, compress=False)
        document.xref_set_key(image.xref, "Filter", f"/{_DCT}")
        if parameters[0] != "null":
            document.xref_set_key(image.xref, "DecodeParms", parameters[1])


def _raw_jpeg(document: Any, image: PdfImage) -> bool:
    """Whether the stored stream is a JPEG file as it is (DCT is its only filter)."""
    return tuple(document.xref_get_key(image.xref, "Filter")) == ("name", f"/{_DCT}")
