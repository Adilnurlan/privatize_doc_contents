"""The child process that draws pages of one document for the review.

Run as ``python -I -B -m engine.render_worker FORMAT`` by
:mod:`engine.core.pipeline.render`, which limits its time and memory and kills it past
them. On stdin: the document's length (8 bytes, big-endian) and the document, then
requests ``PAGE WIDTH\\n``. Each is answered with a length (8 bytes) and a JPEG of the
page as shown, that many pixels wide; a length of 0 says it cannot be drawn.

No models, no network (blocked first), no logs, nothing written; stderr is discarded by
the parent. On macOS it runs in the sandbox that denies network access and file writes.
"""

from __future__ import annotations

import logging
import math
import os
import sys
import warnings
from collections.abc import Callable
from typing import Any

MAX_PIXELS = 35_000_000
QUALITY = 88

Draw = Callable[[int, int], Any]  # page (from 1), width in pixels -> a pixmap


def main() -> None:
    from engine.offline import block_network

    block_network()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    data = stdin.read(int.from_bytes(stdin.read(8), "big"))
    draw: Draw | None = None
    for line in stdin:
        try:
            number, width = (int(part) for part in line.split())
            draw = draw or _opened(sys.argv[1], data)
            answer = draw(number, width).tobytes("jpeg", jpg_quality=QUALITY)
        except Exception:  # whatever is wrong with the page: it cannot be drawn
            answer = b""
        stdout.write(len(answer).to_bytes(8, "big") + answer)
        stdout.flush()
    os._exit(0)  # no teardown: nothing to keep


def _opened(document_format: str, data: bytes) -> Draw:
    if document_format == "pdf":
        return _pdf(data)
    if document_format == "image":
        return _image(data)
    raise SystemExit(2)


def _scale(page_width: float, page_height: float, width: int) -> float:
    """Pixels per unit of the page, for ``width`` pixels or fewer if it is very tall."""
    scale = width / page_width
    return min(scale, math.sqrt(MAX_PIXELS / (page_width * page_height)))


def _pdf(data: bytes) -> Draw:
    import pymupdf

    from engine.parsers.pdf import open_pdf

    document = open_pdf(data)

    def draw(number: int, width: int) -> Any:
        page = document[number - 1]
        scale = _scale(page.rect.width, page.rect.height, width)
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)

    return draw


def _image(data: bytes) -> Draw:
    import numpy as np
    import pymupdf

    from engine.ocr.images import decode

    picture = decode(data)  # with its orientation applied, as OCR and the export see it
    pixels = picture.pixels
    if picture.alpha:  # on white
        alpha = pixels[:, :, -1:].astype(np.uint16)
        pixels = ((pixels[:, :, :-1] * alpha + 255 * (255 - alpha)) // 255).astype(np.uint8)
    space = pymupdf.csGRAY if pixels.shape[2] == 1 else pymupdf.csRGB
    whole = pymupdf.Pixmap(space, picture.width, picture.height, pixels.tobytes(), False)

    def draw(_number: int, width: int) -> Any:
        scale = _scale(whole.width, whole.height, width)
        if scale >= 1:
            return whole
        return pymupdf.Pixmap(
            whole, max(1, round(whole.width * scale)), max(1, round(whole.height * scale))
        )

    return draw


if __name__ == "__main__":
    main()
