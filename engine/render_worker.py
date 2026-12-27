"""The child process that draws pages of one document for the review.

Run as ``python -I -B -m engine.render_worker FORMAT`` by
:mod:`engine.core.pipeline.render`, which limits its time and memory and kills it past
them. On stdin: the document's length (8 bytes, big-endian) and the document, then
requests, a JSON object on a line each:

    {"page": 3, "width": 1200}                       the page as it is
    {"page": 3, "width": 1200, "ocr": "tesseract 5",
     "after": {"mode": "placeholder", "replacements": [...], "areas": [...]}}
                                                     the page as the export would leave it

Each is answered with a frame: a letter, a length (8 bytes), that many bytes.

* ``P``: a JPEG of the page as shown. Empty: it cannot be drawn.
* ``O``: an image to read with OCR, before the picture can be drawn. The parent answers
  with the reading, on a line: it has it already, from the analysis. ``ocr`` names its
  engine, null when it has none.

No models, no network (blocked first), no logs, nothing written; stderr is discarded by
the parent. On macOS it runs in the sandbox that denies network access and file writes.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import warnings
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    from engine.ocr.base import OcrPage, OcrSource
    from engine.ocr.images import Picture

MAX_PIXELS = 35_000_000
QUALITY = 88

Request = dict[str, Any]
Draw = Callable[[Request], Any]  # -> a pixmap
_answers: BinaryIO


def main() -> None:
    from engine.offline import block_network

    block_network()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    stdin = sys.stdin.buffer
    # The answers have a pipe of their own: whatever MuPDF prints goes nowhere.
    global _answers
    _answers = os.fdopen(os.dup(1), "wb")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    data = stdin.read(int.from_bytes(stdin.read(8), "big"))
    draw: Draw | None = None
    while line := stdin.readline():
        try:
            draw = draw or _opened(sys.argv[1], data)
            answer = draw(json.loads(line)).tobytes("jpeg", jpg_quality=QUALITY)
        except Exception:  # whatever is wrong with the page: it cannot be drawn
            answer = b""
        _send(b"P", answer)
    os._exit(0)  # no teardown: nothing to keep


def _send(kind: bytes, payload: bytes) -> None:
    _answers.write(kind + len(payload).to_bytes(8, "big") + payload)
    _answers.flush()


class _ParentOcr:
    """The parent's OCR engine, asked over the pipes."""

    def __init__(self, name: str) -> None:
        self.name = name

    def recognize(self, image: bytes) -> OcrPage:
        from engine.ocr.base import OcrError, OcrPage, OcrWord

        _send(b"O", image)
        answer = json.loads(sys.stdin.buffer.readline())
        if answer is None:
            raise OcrError("the image could not be read")
        return OcrPage(
            answer["width"],
            answer["height"],
            tuple(
                OcrWord(text, tuple(box), confidence, block, line)
                for text, box, confidence, block, line in answer["words"]
            ),
        )


def _after(request: Request) -> tuple[OcrSource, list[Any], list[Any], str]:
    """What the export's code needs for the page after: OCR, replacements, areas, mode."""
    from engine.core.anonymization.plan import Replacement
    from engine.core.document_ir.layout import PageArea

    name, after = request["ocr"], request["after"]
    return (
        lambda: None if name is None else _ParentOcr(name),
        [Replacement(**r) for r in after["replacements"]],
        [PageArea(**a) for a in after["areas"]],
        after["mode"],
    )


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

    from engine.exporters.pdf import redacted_page
    from engine.parsers.pdf import open_pdf

    original = open_pdf(data)

    def draw(request: Request) -> Any:
        number, document = request["page"], original
        if "after" in request:
            ocr, replacements, areas, mode = _after(request)
            document = redacted_page(data, ocr, number, replacements, areas, mode == "blackout")
        page = document[number - 1]
        scale = _scale(page.rect.width, page.rect.height, request["width"])
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)

    return draw


def _image(data: bytes) -> Draw:
    from engine.exporters.image import redacted_picture
    from engine.ocr.images import decode

    # With its orientation applied, as OCR and the export see it.
    original = _on_white(decode(data))

    def draw(request: Request) -> Any:
        import pymupdf

        whole = original
        if "after" in request:
            whole = _on_white(redacted_picture(data, *_after(request)))
        scale = _scale(whole.width, whole.height, request["width"])
        if scale >= 1:
            return whole
        return pymupdf.Pixmap(
            whole, max(1, round(whole.width * scale)), max(1, round(whole.height * scale))
        )

    return draw


def _on_white(picture: Picture) -> Any:
    import numpy as np
    import pymupdf

    pixels = picture.pixels
    if picture.alpha:
        alpha = pixels[:, :, -1:].astype(np.uint16)
        pixels = ((pixels[:, :, :-1] * alpha + 255 * (255 - alpha)) // 255).astype(np.uint8)
    space = pymupdf.csGRAY if pixels.shape[2] == 1 else pymupdf.csRGB
    return pymupdf.Pixmap(space, picture.width, picture.height, pixels.tobytes(), False)


if __name__ == "__main__":
    main()
