"""What an OCR engine gives the parsers: words with boxes and confidence.

Engines run locally and read the image from memory; none of them may reach the network
or write the image to disk. The boxes are in pixels of the image they were given; the
parser maps them to its own coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "OcrEngine",
    "OcrError",
    "OcrPage",
    "OcrUnavailableError",
    "OcrWord",
]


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


class OcrEngine(Protocol):
    """Recognizes the text of one page image (PNG bytes)."""

    @property
    def name(self) -> str: ...

    def recognize(self, image: bytes) -> OcrPage: ...
