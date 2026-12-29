"""Put the lines of one paragraph of a PDF together (ADR 0037).

MuPDF parts lines that stand further apart than about one and a half times the font size:
the text of a document with 1.5 or double line spacing comes out as one block per line,
and a value that goes on on the next line is in no block whole. It also starts a block at
every indent. Here the blocks that are lines of one paragraph become one again.

Two blocks are joined when the second starts one line below the first, in letters of the
same size, and

* the line above is full: the first word below had no room on it. This is how a line
  breaks by itself, at any spacing; or
* both are centred on the same middle: the lines of one heading.

A block whose own lines stand closer together than it stands from its neighbour is a
paragraph of its own: the space around it is more than line spacing. Lines are compared
along and across the direction of the text, so turned pages are read the same way.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Protocol

__all__ = ["Character", "join_lines"]

# In font sizes: double spacing is 2.3 to 2.45, depending on the font.
_MOST_LEADING = 2.6
_LEAST_LEADING = 0.8
# Spacing within a paragraph is even, but for a line with other letters in it.
_UNEVEN = 1.25
_SAME_SIZE = 1.15


class Character(Protocol):
    """What is read of a character here (:class:`engine.parsers.pdf.TextChar`)."""

    @property
    def char(self) -> str: ...
    @property
    def box(self) -> tuple[float, float, float, float]: ...
    @property
    def origin(self) -> tuple[float, float]: ...
    @property
    def size(self) -> float: ...
    @property
    def rotate(self) -> int | None: ...


@dataclass(slots=True)
class _Row:
    """One line: where it starts and ends along the text, and how far down it is."""

    start: float
    end: float
    down: float
    size: float
    first_word: float  # its width


@dataclass(slots=True)
class _Shape:
    rotate: int
    rows: list[_Row]
    # The smallest distance between two of its lines.
    leading: float | None


def join_lines[C: Character](
    blocks: Sequence[tuple[int, list[list[C]]]],
) -> list[tuple[int, list[list[C]]]]:
    """``blocks`` (a number and lines) with those of one paragraph joined under the number
    of the first."""
    shapes = [_shape(lines) for _, lines in blocks]
    edges = _right_edges(shapes)
    joined: list[tuple[int, list[list[C]]]] = []
    current: _Shape | None = None
    for (number, lines), shape, edge in zip(blocks, shapes, edges, strict=True):
        if current is not None and shape is not None and _goes_on(current, shape, edge):
            joined[-1][1].extend(lines)
            gap = shape.rows[0].down - current.rows[-1].down
            known = [x for x in (current.leading, shape.leading, gap) if x is not None]
            current = _Shape(shape.rotate, [*current.rows, *shape.rows], min(known))
            continue
        joined.append((number, list(lines)))
        current = shape
    return joined


def _shape[C: Character](lines: list[list[C]]) -> _Shape | None:
    """None for a block that is blank, or whose text is not along one axis."""
    rotate: int | None = None
    rows: list[_Row] = []
    for line in lines:
        letters = [c for c in line if not c.char.isspace()]
        if not letters:
            continue
        if letters[0].rotate is None or rotate not in (None, letters[0].rotate):
            return None
        rotate = letters[0].rotate
        spans = [_along(c.box, rotate) for c in letters]
        down = _down(letters[0].origin, rotate)
        size = max(c.size for c in letters)
        word_end = spans[0][1]
        for char in line[line.index(letters[0]) :]:
            if char.char.isspace():
                break
            word_end = max(word_end, _along(char.box, rotate)[1])
        row = _Row(
            min(s for s, _ in spans),
            max(e for _, e in spans),
            down,
            size,
            word_end - spans[0][0],
        )
        # Wide spaces part a line in pieces: they are one row.
        if rows and abs(down - rows[-1].down) < size / 3:
            last = rows[-1]
            if row.start < last.start:
                last.first_word = row.first_word
            last.start, last.end = min(last.start, row.start), max(last.end, row.end)
            last.size = max(last.size, size)
        else:
            rows.append(row)
    if rotate is None:
        return None
    gaps = [b.down - a.down for a, b in pairwise(rows)]
    if any(gap <= 0 for gap in gaps):
        return None  # its lines are not one under another
    return _Shape(rotate, rows, min(gaps, default=None))


def _along(box: tuple[float, float, float, float], rotate: int) -> tuple[float, float]:
    x0, y0, x1, y1 = box
    return {0: (x0, x1), 90: (-y1, -y0), 180: (-x1, -x0), 270: (y0, y1)}[rotate]


def _down(origin: tuple[float, float], rotate: int) -> float:
    x, y = origin
    return {0: y, 90: x, 180: -y, 270: -x}[rotate]


def _next_line(above: _Shape, below: _Shape) -> bool:
    """Whether ``below`` starts where the next line of ``above`` would be."""
    last, first = above.rows[-1], below.rows[0]
    size = max(last.size, first.size)
    gap = first.down - last.down
    return (
        above.rotate == below.rotate
        and size <= _SAME_SIZE * min(last.size, first.size)
        and _LEAST_LEADING * size <= gap <= _MOST_LEADING * size
        and first.start < last.end
        and last.start < first.end
    )


def _right_edges(shapes: Sequence[_Shape | None]) -> list[float]:
    """Where the lines end at the latest, for each block: the longest line among those
    that follow one another at line distance."""
    edges = [0.0] * len(shapes)
    run: list[int] = []

    def close() -> None:
        ends = [row.end for i in run for row in shapes[i].rows]  # type: ignore[union-attr]
        for i in run:
            edges[i] = max(ends)
        run.clear()

    for index, shape in enumerate(shapes):
        previous = shapes[index - 1] if index else None
        if run and (shape is None or previous is None or not _next_line(previous, shape)):
            close()
        if shape is not None:
            run.append(index)
    if run:
        close()
    return edges


def _goes_on(above: _Shape, below: _Shape, edge: float) -> bool:
    if not _next_line(above, below):
        return False
    last, first = above.rows[-1], below.rows[0]
    size = max(last.size, first.size)
    gap = first.down - last.down
    known = [x for x in (above.leading, below.leading) if x is not None]
    if known and gap > _UNEVEN * min(known):
        return False
    middle = (last.start + last.end) / 2 - (first.start + first.end) / 2
    if abs(middle) <= size / 2 and abs(last.start - first.start) > size / 2:
        return True
    if len(above.rows) > 1:
        # The left edge of a paragraph is that of its lines after the first; a line that
        # does not start there starts a paragraph.
        left = min(row.start for row in above.rows[1:])
        if abs(first.start - left) > size:
            return False
    return last.end + size / 4 + first.first_word > edge - size / 4
