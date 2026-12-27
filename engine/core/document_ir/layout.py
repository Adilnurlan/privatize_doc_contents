"""Where things are on the pages of a document that has pages (PDF, image files).

Positions are shares of the page *as shown* (0 to 1 from its top left corner, its
rotation applied), so that a window can draw them over a picture of the page of any size.

* :class:`PageArea` is an area a person painted over: whatever is under it goes.
* :class:`PageLayout` knows where each character of the page text is, for highlighting
  values on the page. It is kept in memory with the document and never written out.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["PageArea", "PageLayout", "PageSize", "Place"]

_ROUNDING = 1e-6


class PageArea(BaseModel):
    """An area painted over by hand: a signature, a stamp, a photo, handwriting."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    page: int | None = Field(default=None, ge=1)  # None: the same place on every page
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _inside(self) -> PageArea:
        if self.x + self.width > 1 + _ROUNDING or self.y + self.height > 1 + _ROUNDING:
            raise ValueError("the area reaches outside the page")
        return self

    def on(self, page: int) -> bool:
        return self.page is None or self.page == page


class PageSize(NamedTuple):
    width: float  # points for a PDF page, pixels for an image
    height: float


class Place(NamedTuple):
    """One line of a value on a page."""

    page: int
    x: float
    y: float
    width: float
    height: float


@dataclass
class _Boxes:
    page: int
    boxes: array[float]  # four numbers per character; not a number for a separator
    lines: array[int]


@dataclass
class PageLayout:
    pages: tuple[PageSize, ...]
    _blocks: dict[str, _Boxes] = field(default_factory=dict, repr=False)

    def add(
        self,
        block_id: str,
        page: int,
        characters: Iterable[tuple[tuple[float, float, float, float] | None, int]],
    ) -> None:
        """The box (shares of the page) and the line of each character of a block."""
        boxes, lines = array("f"), array("l")
        for box, line in characters:
            boxes.extend(box if box is not None else (math.nan,) * 4)
            lines.append(line)
        self._blocks[block_id] = _Boxes(page, boxes, lines)

    def places(self, block_id: str, start: int, end: int) -> list[Place]:
        """Where ``[start, end)`` of a block is, line by line; empty when it is not text
        of a page (a comment, a form field, the document's title)."""
        block = self._blocks.get(block_id)
        if block is None:
            return []
        lines: dict[int, list[float]] = {}
        for position in range(start, min(end, len(block.lines))):
            x0, y0, x1, y1 = block.boxes[4 * position : 4 * position + 4]
            if math.isnan(x0):
                continue
            line = lines.setdefault(block.lines[position], [x0, y0, x1, y1])
            line[:] = [min(line[0], x0), min(line[1], y0), max(line[2], x1), max(line[3], y1)]
        return [Place(block.page, x0, y0, x1 - x0, y1 - y0) for x0, y0, x1, y1 in lines.values()]
