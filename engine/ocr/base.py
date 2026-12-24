"""What an OCR engine gives the parsers: words with boxes and confidence.

Engines run locally and read the image from memory; none of them may reach the network
or write the image to disk. The boxes are in pixels of the image they were given; the
parser maps them to its own coordinates.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "UNSURE_SHARE",
    "WORD_CONFIDENCE",
    "OcrEngine",
    "OcrError",
    "OcrPage",
    "OcrSource",
    "OcrUnavailableError",
    "OcrWord",
]


# A word below this confidence is unsure; a page or image with more than UNSURE_SHARE of
# its letters and digits in unsure words is shown for review (thresholds: ADR 0018).
WORD_CONFIDENCE = 0.6
UNSURE_SHARE = 0.1


class OcrError(RuntimeError):
    """The OCR engine failed on an image."""


class OcrUnavailableError(OcrError):
    """No OCR engine or model is installed locally. The engine never downloads one."""


@dataclass(frozen=True, slots=True)
class OcrWord:
    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels
    confidence: float  # 0..1
    block: int  # text block (paragraph) number, from 1, in reading order
    line: int  # line number within the page, from 1, in reading order


@dataclass(frozen=True, slots=True)
class OcrPage:
    width: int  # image size in pixels
    height: int
    words: tuple[OcrWord, ...]

    def low_confidence_share(self, threshold: float) -> float:
        """Share of the page's letters and digits in words below ``threshold``."""
        total = low = 0
        for word in self.words:
            size = sum(c.isalnum() for c in word.text)
            total += size
            low += size if word.confidence < threshold else 0
        return low / total if total else 0.0

    @property
    def unsure(self) -> bool:
        """Whether OCR is unsure enough of this text that a person must check it."""
        return self.low_confidence_share(WORD_CONFIDENCE) > UNSURE_SHARE


class OcrEngine(Protocol):
    """Recognizes the text of one page image (PNG bytes)."""

    @property
    def name(self) -> str: ...

    def recognize(self, image: bytes) -> OcrPage: ...


# Gives the installed engine, or None; asked only when a document has something to read.
OcrSource = Callable[[], OcrEngine | None]
