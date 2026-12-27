"""Raster images (PNG, JPEG): decoded as shown, read with OCR, areas removed from the
pixels, written back without metadata (ADR 0019).

* Decoding uses PyMuPDF, and only after the size the file declares (PNG IHDR, JPEG
  SOF) is within :data:`MAX_DECODE_PIXELS`: a small file can declare a huge image.
  The EXIF orientation is applied (read here: PyMuPDF ignores
  it), so OCR sees the image as a viewer shows it. CMYK becomes RGB; transparency is
  kept, and OCR reads the image on white.
* Images smaller than :data:`MIN_SIDE` on a side, or than :data:`MIN_LONG_SIDE` on both,
  are icons and rules: not read, counted.
* Removing a value fills its areas (white, or black for blackout) in every channel and
  makes them opaque; a placeholder is written in the area when it fits.
* Written images carry no metadata: a changed image is encoded anew from its pixels (PNG,
  or JPEG at quality 95); an unchanged one loses its metadata segments losslessly
  (EXIF with GPS, XMP, IPTC, comments, PNG text chunks), unless it had an orientation,
  which is then applied to the pixels.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np

from engine.ocr.base import OcrEngine, OcrPage, OcrWord
from engine.ocr.layout import Box

__all__ = [
    "MAX_DECODE_PIXELS",
    "MIN_LONG_SIDE",
    "MIN_SIDE",
    "Cut",
    "ImageError",
    "ImageFormat",
    "Picture",
    "declared_size",
    "decode",
    "encode",
    "from_pixmap",
    "image_format",
    "jpeg_without_metadata",
    "orientation",
    "preview",
    "recognize",
    "redact",
    "small_size",
    "too_small",
    "without_metadata",
]

MIN_SIDE = 16
MIN_LONG_SIDE = 50
# Larger images are read at a lower resolution, to bound memory.
MAX_OCR_PIXELS = 35_000_000
# Larger images are not decoded at all (RGBA: 800 MB).
MAX_DECODE_PIXELS = 200_000_000
JPEG_QUALITY = 95
PREVIEW_QUALITY = 88
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# PNG chunks that carry text or time, and JPEG segments that carry metadata: APP1 (EXIF,
# XMP), APP12, APP13 (IPTC), comments. APP0 (JFIF), APP2 (colour profile) and APP14
# (Adobe colour transform) stay: the image needs them to look the same.
_PNG_METADATA = frozenset({b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"})
_JPEG_METADATA = frozenset({0xE1, 0xEC, 0xED, 0xFE})
_ORIENTATION_TAG = 0x0112


class ImageError(ValueError):
    """The image cannot be decoded."""


class ImageFormat(StrEnum):
    PNG = "png"
    JPEG = "jpeg"


def image_format(data: bytes) -> ImageFormat | None:
    if data.startswith(_PNG_SIGNATURE):
        return ImageFormat.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return ImageFormat.JPEG
    return None


# JPEG markers without a length, and the start-of-frame markers (not DHT, JPG, DAC).
_JPEG_STANDALONE = frozenset({0x01, *range(0xD0, 0xD9)})
_JPEG_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def declared_size(data: bytes, kind: ImageFormat) -> tuple[int, int]:
    """Width and height as the file declares them, read without decoding."""
    if kind is ImageFormat.PNG:
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise ImageError("the PNG has no header")
        width, height = struct.unpack(">II", data[16:24])
        return width, height
    position = 2
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            raise ImageError("the JPEG is damaged")
        marker = data[position + 1]
        if marker == 0xFF:  # fill byte
            position += 1
            continue
        if marker in _JPEG_STANDALONE:
            position += 2
            continue
        (length,) = struct.unpack(">H", data[position + 2 : position + 4])
        if marker in _JPEG_SOF:
            if length < 7 or position + 9 > len(data):
                break
            height, width = struct.unpack(">HH", data[position + 5 : position + 9])
            if height == 0:  # the height comes later in the scan: not supported
                break
            return width, height
        if marker in (0xD9, 0xDA) or length < 2:  # end of image, start of scan
            break
        position += 2 + length
    raise ImageError("the JPEG declares no size")


@dataclass
class Picture:
    """An image as shown: rows x columns x channels (grey or RGB, then alpha if any)."""

    format: ImageFormat
    pixels: np.ndarray[Any, np.dtype[np.uint8]]
    alpha: bool
    oriented: bool  # an EXIF orientation was applied

    @property
    def width(self) -> int:
        return int(self.pixels.shape[1])

    @property
    def height(self) -> int:
        return int(self.pixels.shape[0])


def decode(data: bytes) -> Picture:
    import pymupdf

    kind = image_format(data)
    if kind is None:
        raise ImageError("not a PNG or JPEG image")
    width, height = declared_size(data, kind)
    if width * height > MAX_DECODE_PIXELS:
        raise ImageError("the image is too large")
    try:
        pixmap = pymupdf.Pixmap(data)
    except Exception as error:  # MuPDF raises its own error types
        raise ImageError("the image cannot be decoded") from error
    if (pixmap.width, pixmap.height) not in ((width, height), (height, width)):
        raise ImageError("the image is not the size it declares")
    picture = from_pixmap(pixmap, kind)
    turn = orientation(data, kind)
    if turn != 1:
        picture.pixels = _oriented(picture.pixels, turn).copy()
        picture.oriented = True
    return picture


def from_pixmap(pixmap: Any, kind: ImageFormat) -> Picture:
    """A decoded PyMuPDF pixmap as a picture: grey or RGB (other colour spaces are
    converted), with its alpha if any."""
    import pymupdf

    if pixmap.colorspace is None:
        raise ImageError("the image has no colours (a mask)")
    try:
        if pixmap.colorspace.n not in (1, 3):
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
    except Exception as error:  # MuPDF raises its own error types
        raise ImageError("the image cannot be converted") from error
    pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )
    return Picture(kind, pixels.copy(), bool(pixmap.alpha), False)


def small_size(width: int, height: int) -> bool:
    """Whether an image of this size is an icon or a rule, not read."""
    short, long = sorted((width, height))
    return short < MIN_SIDE or long < MIN_LONG_SIDE


def too_small(picture: Picture) -> bool:
    return small_size(picture.width, picture.height)


def recognize(ocr: OcrEngine, picture: Picture) -> OcrPage:
    """Read the image as shown (on white); boxes are in the picture's pixels."""
    import pymupdf

    grey = _on_white_grey(picture)
    scale = 1
    while grey.shape[0] * grey.shape[1] > MAX_OCR_PIXELS:
        grey = grey[::2, ::2]
        scale *= 2
    height, width = grey.shape
    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, width, height, np.ascontiguousarray(grey).tobytes(), 0)
    page = ocr.recognize(pixmap.tobytes("png"))
    if scale == 1:
        return page
    words = tuple(
        OcrWord(w.text, tuple(v * scale for v in w.box), w.confidence, w.block, w.line)  # type: ignore[arg-type]
        for w in page.words
    )
    return OcrPage(picture.width, picture.height, words)


@dataclass(frozen=True, slots=True)
class Cut:
    """One removed value: its area per line, and the placeholder to write ("" for none)."""

    lines: tuple[Box, ...]
    text: str = ""


def redact(picture: Picture, cuts: list[Cut], blackout: bool) -> tuple[int, int]:
    """Fill the cuts' areas in place; returns (placeholders drawn small, not drawn)."""
    small = undrawable = 0
    colour = 0 if blackout else 255
    for cut in cuts:
        boxes = [_clip(box, picture) for box in cut.lines]
        channels = picture.pixels.shape[2] - int(picture.alpha)
        for x0, y0, x1, y1 in boxes:
            picture.pixels[y0:y1, x0:x1, :channels] = colour
            if picture.alpha:
                picture.pixels[y0:y1, x0:x1, channels:] = 255  # opaque
        if blackout or not cut.text or not boxes:
            continue
        drawn = _write(picture, boxes[0], cut.text)
        small += drawn == "small"
        undrawable += drawn == "undrawable"
    return small, undrawable


def encode(picture: Picture) -> bytes:
    """The pixels as a new PNG or JPEG (quality 95), with no metadata."""
    import pymupdf

    pixels = picture.pixels
    alpha = picture.alpha
    if picture.format is ImageFormat.JPEG and alpha:  # JPEG has no transparency
        pixels, alpha = _on_white(pixels), False
    channels = pixels.shape[2] - int(alpha)
    colourspace = pymupdf.csGRAY if channels == 1 else pymupdf.csRGB
    pixmap = pymupdf.Pixmap(
        colourspace,
        pixels.shape[1],
        pixels.shape[0],
        np.ascontiguousarray(pixels).tobytes(),
        int(alpha),
    )
    if picture.format is ImageFormat.JPEG:
        return bytes(pixmap.tobytes("jpeg", jpg_quality=JPEG_QUALITY))
    return bytes(pixmap.tobytes("png"))


def preview(data: bytes, width: int) -> bytes:
    """A JPEG of the image as shown, on white, at most ``width`` pixels wide."""
    import pymupdf

    picture = decode(data)
    pixels = _on_white(picture.pixels) if picture.alpha else picture.pixels
    colourspace = pymupdf.csGRAY if pixels.shape[2] == 1 else pymupdf.csRGB
    pixmap = pymupdf.Pixmap(
        colourspace, picture.width, picture.height, np.ascontiguousarray(pixels).tobytes(), 0
    )
    if picture.width > width:
        height = max(round(picture.height * width / picture.width), 1)
        pixmap = pymupdf.Pixmap(pixmap, width, height, None)
    return bytes(pixmap.tobytes("jpeg", jpg_quality=PREVIEW_QUALITY))


def without_metadata(data: bytes) -> bytes:
    """The image without metadata, losslessly when it has no orientation to apply."""
    kind = image_format(data)
    if kind is None:
        raise ImageError("not a PNG or JPEG image")
    if orientation(data, kind) != 1:
        return encode(decode(data))
    if kind is ImageFormat.PNG:
        return _png_without(data)
    return jpeg_without_metadata(data)


# --- orientation ---------------------------------------------------------------------


def orientation(data: bytes, kind: ImageFormat) -> int:
    """The EXIF orientation (1 to 8), 1 when there is none or it cannot be read."""
    try:
        tiff = _png_exif(data) if kind is ImageFormat.PNG else _jpeg_exif(data)
        value = _tiff_orientation(tiff) if tiff else 1
    except (struct.error, IndexError, ValueError):
        return 1
    return value if 1 <= value <= 8 else 1


def _jpeg_exif(data: bytes) -> bytes | None:
    position = 2
    while position + 4 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        if marker in (0xD9, 0xDA):  # end of image, start of scan
            return None
        (length,) = struct.unpack(">H", data[position + 2 : position + 4])
        body = data[position + 4 : position + 2 + length]
        if marker == 0xE1 and body.startswith(b"Exif\x00\x00"):
            return body[6:]
        position += 2 + length
    return None


def _png_exif(data: bytes) -> bytes | None:
    for kind, body in _png_chunks(data):
        if kind == b"eXIf":
            return body
    return None


def _tiff_orientation(tiff: bytes) -> int:
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if order is None:
        return 1
    (offset,) = struct.unpack(order + "I", tiff[4:8])
    (count,) = struct.unpack(order + "H", tiff[offset : offset + 2])
    for index in range(count):
        entry = tiff[offset + 2 + 12 * index : offset + 14 + 12 * index]
        tag, _kind, _count = struct.unpack(order + "HHI", entry[:8])
        if tag == _ORIENTATION_TAG:
            return int(struct.unpack(order + "H", entry[8:10])[0])
    return 1


def _oriented(
    pixels: np.ndarray[Any, np.dtype[np.uint8]], turn: int
) -> np.ndarray[Any, np.dtype[np.uint8]]:
    """The pixels as a viewer shows them for EXIF orientation ``turn``."""
    if turn == 2:
        return pixels[:, ::-1]
    if turn == 3:
        return pixels[::-1, ::-1]
    if turn == 4:
        return pixels[::-1, :]
    if turn == 5:
        return pixels.transpose(1, 0, 2)
    if turn == 6:
        return np.rot90(pixels, k=-1)
    if turn == 7:
        return pixels[::-1, ::-1].transpose(1, 0, 2)
    if turn == 8:
        return np.rot90(pixels, k=1)
    return pixels


# --- metadata ------------------------------------------------------------------------


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    chunks = []
    position = len(_PNG_SIGNATURE)
    while position + 8 <= len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        kind = data[position + 4 : position + 8]
        chunks.append((kind, data[position + 8 : position + 8 + length]))
        position += 12 + length
        if kind == b"IEND":
            break
    return chunks


def _png_without(data: bytes) -> bytes:
    out = [_PNG_SIGNATURE]
    for kind, body in _png_chunks(data):
        if kind in _PNG_METADATA:
            continue
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        out.append(struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc))
    return b"".join(out)


def jpeg_without_metadata(data: bytes) -> bytes:
    """A JPEG without its metadata segments, losslessly (orientation not applied)."""
    out = [data[:2]]
    position = 2
    while position + 4 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        if marker == 0xDA:  # the scan, then the end: kept as it is
            break
        (length,) = struct.unpack(">H", data[position + 2 : position + 4])
        if marker not in _JPEG_METADATA:
            out.append(data[position : position + 2 + length])
        position += 2 + length
    out.append(data[position:])
    return b"".join(out)


# --- pixels --------------------------------------------------------------------------


def _on_white(pixels: np.ndarray[Any, np.dtype[np.uint8]]) -> np.ndarray[Any, np.dtype[np.uint8]]:
    """Colour channels composited on white (alpha dropped)."""
    colour = pixels[:, :, :-1].astype(np.float32)
    alpha = pixels[:, :, -1:].astype(np.float32) / 255
    return np.clip(colour * alpha + 255 * (1 - alpha), 0, 255).astype(np.uint8)


def _on_white_grey(picture: Picture) -> np.ndarray[Any, np.dtype[np.uint8]]:
    pixels = _on_white(picture.pixels) if picture.alpha else picture.pixels
    if pixels.shape[2] == 1:
        grey: np.ndarray[Any, np.dtype[np.uint8]] = pixels[:, :, 0]
        return grey
    weights = np.array([0.299, 0.587, 0.114], dtype=np.float32)
    mixed: np.ndarray[Any, np.dtype[np.uint8]] = np.clip(
        pixels[:, :, :3].astype(np.float32) @ weights, 0, 255
    ).astype(np.uint8)
    return mixed


def _clip(box: Box, picture: Picture) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    return (
        max(int(np.floor(x0)), 0),
        max(int(np.floor(y0)), 0),
        min(int(np.ceil(x1)), picture.width),
        min(int(np.ceil(y1)), picture.height),
    )


_FILL = 0.95  # share of the area's width a placeholder may take
_MIN_TEXT_PIXELS = 6


def _write(picture: Picture, box: tuple[int, int, int, int], text: str) -> str:
    """Write ``text`` in black in the (white) area; "ok", "small" or "undrawable"."""
    import pymupdf

    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return "undrawable"
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    if width < 2 or height < 2:
        return "undrawable"
    unit = pymupdf.get_text_length(text, fontname="helv", fontsize=1)
    size = min(height * 0.7, _FILL * width / max(unit, 1e-6))
    document = pymupdf.open()
    page = document.new_page(width=width, height=height)
    baseline = (height + size * 0.7) / 2
    page.insert_text(((width - unit * size) / 2, baseline), text, fontname="helv", fontsize=size)
    rendered = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
    document.close()
    ink = np.frombuffer(rendered.samples, dtype=np.uint8).reshape(rendered.height, rendered.width)[
        :height, :width
    ]
    region = picture.pixels[y0 : y0 + ink.shape[0], x0 : x0 + ink.shape[1], :]
    channels = region.shape[2] - int(picture.alpha)
    region[:, :, :channels] = np.minimum(region[:, :, :channels], ink[:, :, None])
    return "small" if size < _MIN_TEXT_PIXELS else "ok"
