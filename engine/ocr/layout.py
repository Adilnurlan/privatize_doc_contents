"""OCR words as text blocks with a box per character, and the areas of a value.

Shared by everything read with OCR (scanned pages, images): the text a block shows the
analyzer, and, for a found value, the areas to remove from the pixels.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.ocr.base import OcrPage, OcrWord

__all__ = ["MARGIN", "Box", "OcrBlock", "grow_over_punctuation", "ocr_blocks", "value_lines"]

Box = tuple[float, float, float, float]  # x0, y0, x1, y1
# Margin around removed text, as a share of the line height: OCR boxes are tight and
# approximate.
MARGIN = 0.2


@dataclass(frozen=True, slots=True)
class OcrBlock:
    """One OCR paragraph: words joined by spaces, lines by line breaks. ``boxes`` has a
    box per character (None for a line break), in the coordinates of the words."""

    number: int
    text: str
    boxes: tuple[Box | None, ...]
    lines: tuple[int, ...]  # the line of each character (0 for a line break)


def ocr_blocks(page: OcrPage) -> list[OcrBlock]:
    """The page's paragraphs in reading order. A word's box is shared evenly among its
    characters; a space gets the gap between its words."""
    grouped: dict[int, list[OcrWord]] = {}
    for word in page.words:
        grouped.setdefault(word.block, []).append(word)
    blocks = []
    for number, words in grouped.items():
        text: list[str] = []
        boxes: list[Box | None] = []
        lines: list[int] = []
        previous: OcrWord | None = None
        for word in words:
            x0, y0, x1, y1 = word.box
            if previous is not None:
                if word.line != previous.line:
                    text.append("\n")
                    boxes.append(None)
                    lines.append(0)
                else:
                    text.append(" ")
                    boxes.append((previous.box[2], y0, max(x0, previous.box[2]), y1))
                    lines.append(word.line)
            width = (x1 - x0) / max(len(word.text), 1)
            for position, char in enumerate(word.text):
                left = x0 + position * width
                text.append(char)
                boxes.append((left, y0, left + width, y1))
                lines.append(word.line)
            previous = word
        blocks.append(OcrBlock(number, "".join(text), tuple(boxes), tuple(lines)))
    return blocks


def grow_over_punctuation(chars: Sequence[str | None], start: int, end: int) -> tuple[int, int]:
    """The span grown over punctuation stuck to it in the same word.

    A word's box is shared evenly among its characters, so the edge between "123" and
    "," in "900101300123," is a guess: taking the comma too keeps the cut off the last
    digit. Letters, digits, spaces and line breaks are never added.
    """

    def punctuation(position: int) -> bool:
        char = chars[position]
        return char is not None and not char.isspace() and not char.isalnum()

    while start > 0 and punctuation(start - 1):
        start -= 1
    while end < len(chars) and punctuation(end):
        end += 1
    return start, end


def value_lines(block: OcrBlock, start: int, end: int, margin: float = MARGIN) -> list[Box]:
    """The area of each line of ``block.text[start:end]``, grown over attached punctuation
    and by ``margin`` of the line height on every side."""
    start, end = grow_over_punctuation(block.text, start, end)
    areas: dict[int, Box] = {}
    for position in range(start, end):
        box, line = block.boxes[position], block.lines[position]
        if box is None:
            continue
        if line in areas:
            x0, y0, x1, y1 = areas[line]
            areas[line] = (min(x0, box[0]), min(y0, box[1]), max(x1, box[2]), max(y1, box[3]))
        else:
            areas[line] = box
    grown = []
    for x0, y0, x1, y1 in areas.values():
        pad = (y1 - y0) * margin
        grown.append((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
    return grown
