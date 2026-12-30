"""The child process that reads the QR codes of one document (ADR 0033).

Run as ``python -I -B -m engine.code_worker KIND`` by :mod:`engine.core.pipeline.codes`,
which limits its time and memory and kills it past them: the library that reads codes is
C++ and gets pictures nobody checked. On stdin, each as its length (8 bytes, big-endian)
and its bytes: one PDF for ``pdf``, or for ``image`` any number of PNG and JPEG files, an
image file itself or the pictures inside a DOCX or XLSX. On stdout a JSON object on a line
for each page or picture, counted from 1:

    {"page": 1, "whole": true, "codes": [["https://...", x0, y0, x1, y1], ...]}

The box is in shares of the page as shown. The text is null for something that has the
look of a QR code and could not be read. ``whole`` is false when the page was not read,
or only in part.

A page is drawn at two resolutions, as each finds codes the other misses. Hidden layers
are drawn too, and annotations: a stamp can hold a code.

What a code says is data and nothing else: no link is opened, nothing is logged. No
models, no network (blocked first); stderr is discarded by the parent. On macOS it runs
in the sandbox that denies network access and file writes.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import warnings
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    import numpy as np

    Grey = np.ndarray[Any, np.dtype[np.uint8]]

__all__ = ["code_text", "looks_like_code", "main", "read_picture"]

MAX_PIXELS = 35_000_000
RESOLUTIONS = (300, 200)  # dots per inch
MAX_CODES = 255  # on a page: what the library reads at most

# What a code that could not be read must look like, to be told from a frame or a table.
_MIN_SIDE = 40  # pixels
_SQUARE = (0.8, 1.25)  # width to height
_CELLS = 6  # by six, over the code
_MIXED = 22  # of the 36 cells have dark and light in them

Box = tuple[float, float, float, float]
Code = tuple[str | None, Box]

_CYRILLIC_1251 = re.compile(rb"[\xc0-\xff\xa8\xb8]{2}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def main() -> None:
    from engine.offline import block_network

    block_network()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    # The answers have a pipe of their own: whatever MuPDF prints goes nowhere.
    answers = os.fdopen(os.dup(1), "w", encoding="ascii", newline="\n")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    readers = {"pdf": _pages, "image": _pictures}
    for number, codes in enumerate(readers[sys.argv[1]](_sent(sys.stdin.buffer)), 1):
        whole = codes is not None and len(codes) < MAX_CODES
        listed = [[text, *box] for text, box in codes or ()]
        answers.write(json.dumps({"page": number, "whole": whole, "codes": listed}) + "\n")
        answers.flush()
    os._exit(0)  # no teardown: nothing to keep


def _sent(stdin: BinaryIO) -> Iterator[bytes]:
    while length := stdin.read(8):
        yield stdin.read(int.from_bytes(length, "big"))


def _pictures(files: Iterator[bytes]) -> Iterator[list[Code] | None]:
    """The codes of each picture; None for one that cannot be decoded."""
    from engine.ocr.images import decode

    for data in files:
        try:
            yield read_picture([_on_white(decode(data).pixels)])
        except Exception:  # whatever is wrong with it: it was not read
            yield None


def _pages(files: Iterator[bytes]) -> Iterator[list[Code] | None]:
    """The codes of each page; None for one that cannot be drawn."""
    from engine.parsers.pdf import open_shown

    document, _ = open_shown(next(files))
    for index in range(document.page_count):
        try:
            page = document[index]
            yield read_picture(_drawn(page, dpi) for dpi in RESOLUTIONS)
        except Exception:  # whatever is wrong with the page: it was not read
            yield None


def _drawn(page: Any, dpi: int) -> Grey:
    import numpy as np
    import pymupdf

    width, height = page.rect.width, page.rect.height
    scale = min(dpi / 72, math.sqrt(MAX_PIXELS / (width * height)))
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False
    )
    return np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width)


def _on_white(pixels: np.ndarray[Any, np.dtype[np.uint8]]) -> Grey:
    """Grey, on white where the image is transparent; a very large one is made smaller."""
    import numpy as np

    step = math.ceil(math.sqrt(pixels.shape[0] * pixels.shape[1] / MAX_PIXELS))
    pixels = pixels[::step, ::step]
    channels = pixels.shape[2]
    colours = 1 if channels < 3 else 3
    grey = pixels[:, :, :colours].mean(axis=2, dtype=np.float32)
    if channels > colours:
        share = pixels[:, :, -1].astype(np.float32) / 255
        grey = grey * share + 255 * (1 - share)
    return np.ascontiguousarray(grey.round().astype(np.uint8))


def read_picture(pictures: Any) -> list[Code]:
    """The codes of a page from its pictures at several resolutions, from top to bottom."""
    read: list[Code] = []
    unread: list[Code] = []
    for grey in pictures:
        for code in _read(grey):
            (read if code[0] is not None else unread).append(code)
    codes: list[Code] = []
    for text, box in (*read, *unread):  # one that was read says more
        if not any(_same_place(box, other) for _, other in codes):
            codes.append((text, box))
    codes.sort(key=lambda code: (code[1][1], code[1][0]))
    return codes[:MAX_CODES]


def _read(grey: Grey) -> Iterator[Code]:
    import zxingcpp

    height, width = grey.shape
    for code in zxingcpp.read_barcodes(
        grey,
        formats=zxingcpp.BarcodeFormats(zxingcpp.BarcodeFormat.QRCode),
        text_mode=zxingcpp.TextMode.Plain,
        return_errors=True,
    ):
        at = code.position
        corners = (at.top_left, at.top_right, at.bottom_right, at.bottom_left)
        x0, x1 = max(min(p.x for p in corners), 0), min(max(p.x for p in corners), width)
        y0, y1 = max(min(p.y for p in corners), 0), min(max(p.y for p in corners), height)
        if x1 <= x0 or y1 <= y0:
            continue
        text = code_text(code) if code.valid else None
        if text is None and not code.valid and not looks_like_code(grey[y0:y1, x0:x1]):
            continue
        yield text, (x0 / width, y0 / height, x1 / width, y1 / height)


def code_text(code: Any) -> str | None:
    """What a code says; None when it says nothing that can be shown.

    A code need not name its encoding. UTF-8 is recognized for sure; Russian ones, of
    payments above all, can be in Windows-1251, which the library reads as Latin letters.
    """
    raw = bytes(code.bytes)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = code.text
        if code.content_type.name == "Binary" and _CYRILLIC_1251.search(raw):
            text = raw.decode("cp1251", "replace")
    text = _CONTROL.sub("\ufffd", text)
    return text if text.strip() else None


def looks_like_code(dark_on_light: Grey) -> bool:
    """Whether a place the library could not read is a code all the same: square, and with
    dark and light mixed nearly everywhere. Frames and tables are light inside."""
    height, width = dark_on_light.shape
    if min(width, height) < _MIN_SIDE or not _SQUARE[0] < width / height < _SQUARE[1]:
        return False
    dark = dark_on_light < 128
    if not 0.25 < dark.mean() < 0.75:
        return False
    mixed = 0
    for row in range(_CELLS):
        band = dark[height * row // _CELLS : height * (row + 1) // _CELLS]
        for column in range(_CELLS):
            cell = band[:, width * column // _CELLS : width * (column + 1) // _CELLS]
            mixed += bool(0.2 < cell.mean() < 0.8)
    return mixed >= _MIXED


def _same_place(a: Box, b: Box) -> bool:
    """Whether most of the smaller box is inside the other."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return False
    smaller = min((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in (a, b))
    return width * height > smaller / 2


if __name__ == "__main__":
    main()
