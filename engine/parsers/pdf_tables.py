"""Tables of a PDF page, put together from the lines drawn on it (ADR 0034).

A PDF has no tables, only lines and characters. Read as plain text, a table loses what
says whose value is whose: the title above a column, and where a cell ends. So the lines
of the page are joined into grids, and the words are dealt to the cells they stand in.

1. Lines, thin rectangles and the sides of rectangles that run along the page are
   gathered; those almost at one place are one line (:data:`SNAP`).
2. Lines that touch make a grid. The sides of the box around it count as drawn: many
   tables have no line at the left and the right.
3. The smallest rectangles between the grid's lines are joined where no line parts them.
   What remains is a cell, merged or not, if it is a rectangle.
4. A grid with one column is a frame, not a table. A grid whose lines run through words
   (:data:`MOST_CROSSED`) is a drawing over text, not a table.

A table without lines between its columns is not found: its text is read line by line, as
all page text is. A page with more lines than :data:`MAX_LINES` (a map, a drawing) is
read that way too.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = ["MAX_LINES", "PageTable", "TableCell", "find_cell", "find_tables", "ruled_lines"]

Box = tuple[float, float, float, float]

SNAP = 3.0  # points: Word and Excel draw a border as several pieces with gaps
SHORTEST = 3.0  # a shorter line is a dot or a part of a letter
MAX_LINES = 1000  # in one direction, after joining
MAX_SPACES = 40_000  # places between the lines of one grid
MOST_CROSSED = 0.05  # the share of a table's words its lines may run through


@dataclass(frozen=True, slots=True)
class Line:
    """A line along the page: at ``at`` across it, from ``start`` to ``end`` along it."""

    at: float
    start: float
    end: float


@dataclass(frozen=True, slots=True)
class TableCell:
    box: Box
    row: int  # from 1
    column: int
    row_span: int
    column_span: int


@dataclass(frozen=True, slots=True)
class PageTable:
    box: Box
    cells: tuple[TableCell, ...]  # row by row
    # Where the lines are, and the cell of each space between them.
    xs: tuple[float, ...] = field(repr=False)
    ys: tuple[float, ...] = field(repr=False)
    spaces: dict[tuple[int, int], TableCell] = field(repr=False)

    def cell_at(self, x: float, y: float) -> TableCell | None:
        row, column = bisect_right(self.ys, y) - 1, bisect_right(self.xs, x) - 1
        return self.spaces.get((row, column))


def ruled_lines(drawings: Iterable[dict[str, Any]]) -> tuple[list[Line], list[Line]]:
    """The horizontal and the vertical lines of ``page.get_cdrawings()``."""
    across: list[Line] = []
    down: list[Line] = []

    def add(x0: float, y0: float, x1: float, y1: float) -> None:
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        if y1 - y0 <= 1 and x1 - x0 >= SHORTEST:
            across.append(Line((y0 + y1) / 2, x0, x1))
        elif x1 - x0 <= 1 and y1 - y0 >= SHORTEST:
            down.append(Line((x0 + x1) / 2, y0, y1))

    def rectangle(x0: float, y0: float, x1: float, y1: float) -> None:
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        if y1 - y0 <= SNAP or x1 - x0 <= SNAP:  # a line drawn as a filled rectangle
            if x1 - x0 >= y1 - y0:
                add(x0, (y0 + y1) / 2, x1, (y0 + y1) / 2)
            else:
                add((x0 + x1) / 2, y0, (x0 + x1) / 2, y1)
            return
        add(x0, y0, x1, y0)
        add(x0, y1, x1, y1)
        add(x0, y0, x0, y1)
        add(x1, y0, x1, y1)

    for path in drawings:
        items = path.get("items", ())
        for item in items:
            if item[0] == "l":
                add(*item[1], *item[2])
            elif item[0] == "re":
                rectangle(*item[1])
            elif item[0] == "qu":
                corners = item[1]
                xs, ys = [p[0] for p in corners], [p[1] for p in corners]
                # A quad that lies along the page is a rectangle; a slanted one is not.
                if all(min(x - min(xs), max(xs) - x) <= 1 for x in xs) and all(
                    min(y - min(ys), max(ys) - y) <= 1 for y in ys
                ):
                    rectangle(min(xs), min(ys), max(xs), max(ys))
        if path.get("closePath") and items and items[0][0] == items[-1][0] == "l":
            add(*items[-1][2], *items[0][1])
    return _joined(across), _joined(down)


def _joined(lines: list[Line]) -> list[Line]:
    """Lines almost at one place as one, and their pieces as one line."""
    lines.sort(key=lambda line: line.at)
    groups: list[list[Line]] = []
    for line in lines:
        if groups and line.at - groups[-1][0].at <= SNAP:
            groups[-1].append(line)
        else:
            groups.append([line])
    result: list[Line] = []
    for group in groups:
        at = sum(line.at for line in group) / len(group)
        start = end = None
        for line in sorted(group, key=lambda line: line.start):
            if start is None or end is None:
                start, end = line.start, line.end
            elif line.start - end <= SNAP:
                end = max(end, line.end)
            else:
                result.append(Line(at, start, end))
                start, end = line.start, line.end
        if start is not None and end is not None:
            result.append(Line(at, start, end))
    return result


def find_tables(across: Sequence[Line], down: Sequence[Line]) -> list[PageTable]:
    """The tables the lines draw, from the top of the page."""
    if not across or not down or max(len(across), len(down)) > MAX_LINES:
        return []
    tables = [_table(*grid) for grid in _grids(across, down)]
    return sorted((t for t in tables if t is not None), key=lambda t: (t.box[1], t.box[0]))


def _grids(across: Sequence[Line], down: Sequence[Line]) -> list[tuple[list[Line], list[Line]]]:
    """Groups of lines that touch, each with lines of both directions."""
    parent = list(range(len(across) + len(down)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    heights = [line.at for line in across]  # sorted
    for number, line in enumerate(down, len(across)):
        first = bisect_left(heights, line.start - SNAP)
        last = bisect_right(heights, line.end + SNAP)
        for i in range(first, last):
            if across[i].start - SNAP <= line.at <= across[i].end + SNAP:
                parent[root(number)] = root(i)
    groups: dict[int, tuple[list[Line], list[Line]]] = {}
    for i, line in enumerate((*across, *down)):
        groups.setdefault(root(i), ([], []))[i >= len(across)].append(line)
    return [(a, d) for a, d in groups.values() if a and d]


def _table(across: list[Line], down: list[Line]) -> PageTable | None:
    x0 = min(*(line.start for line in across), *(line.at for line in down))
    x1 = max(*(line.end for line in across), *(line.at for line in down))
    y0 = min(*(line.start for line in down), *(line.at for line in across))
    y1 = max(*(line.end for line in down), *(line.at for line in across))
    across = [*across, Line(y0, x0, x1), Line(y1, x0, x1)]
    down = [*down, Line(x0, y0, y1), Line(x1, y0, y1)]
    ys, xs = _places(across), _places(down)
    rows, columns = len(ys) - 1, len(xs) - 1
    if rows < 1 or columns < 2 or rows * columns > MAX_SPACES:
        return None
    above = _drawn(across, ys, xs)  # above[i][j]: a line at ys[i] from xs[j] to xs[j + 1]
    beside = _drawn(down, xs, ys)

    cells: list[tuple[int, int, int, int]] = []  # top, left, bottom, right
    seen = [[False] * columns for _ in range(rows)]
    for row in range(rows):
        for column in range(columns):
            if seen[row][column]:
                continue
            seen[row][column] = True
            todo, places = [(row, column)], [(row, column)]
            while todo:
                r, c = todo.pop()
                for other, line in (
                    ((r - 1, c), r > 0 and not above[r][c]),
                    ((r + 1, c), r + 1 < rows and not above[r + 1][c]),
                    ((r, c - 1), c > 0 and not beside[c][r]),
                    ((r, c + 1), c + 1 < columns and not beside[c + 1][r]),
                ):
                    if line and not seen[other[0]][other[1]]:
                        seen[other[0]][other[1]] = True
                        todo.append(other)
                        places.append(other)
            top, bottom = min(r for r, _ in places), max(r for r, _ in places) + 1
            left, right = min(c for _, c in places), max(c for _, c in places) + 1
            if len(places) == (bottom - top) * (right - left):
                cells.append((top, left, bottom, right))
    tops = sorted({cell[0] for cell in cells})
    lefts = sorted({cell[1] for cell in cells})
    if len(lefts) < 2:
        return None
    found: list[TableCell] = []
    spaces: dict[tuple[int, int], TableCell] = {}
    for top, left, bottom, right in sorted(cells):
        cell = TableCell(
            (xs[left], ys[top], xs[right], ys[bottom]),
            bisect_left(tops, top) + 1,
            bisect_left(lefts, left) + 1,
            bisect_left(tops, bottom) - bisect_left(tops, top),
            bisect_left(lefts, right) - bisect_left(lefts, left),
        )
        found.append(cell)
        spaces.update(((r, c), cell) for r in range(top, bottom) for c in range(left, right))
    return PageTable((x0, y0, x1, y1), tuple(found), tuple(xs), tuple(ys), spaces)


def _places(lines: list[Line]) -> list[float]:
    places: list[float] = []
    for at in sorted(line.at for line in lines):
        if not places or at - places[-1] > SNAP:
            places.append(at)
    return places


def _drawn(lines: list[Line], places: list[float], crossing: list[float]) -> list[list[bool]]:
    """For each place, between which neighbours of ``crossing`` a line runs there."""
    drawn = [[False] * (len(crossing) - 1) for _ in places]
    for line in lines:
        place = min(range(len(places)), key=lambda i: abs(places[i] - line.at))
        first = bisect_left(crossing, line.start - SNAP)
        last = bisect_right(crossing, line.end + SNAP) - 1
        for i in range(first, last):
            drawn[place][i] = True
    return drawn


def find_cell(tables: Sequence[PageTable], x: float, y: float) -> tuple[int, TableCell] | None:
    """The number of the table (from 0) and its cell at a point; the smallest cell when
    tables lie inside each other."""
    best: tuple[int, TableCell] | None = None
    size = 0.0
    for number, table in enumerate(tables):
        cell = table.cell_at(x, y)
        if cell is None:
            continue
        area = (cell.box[2] - cell.box[0]) * (cell.box[3] - cell.box[1])
        if best is None or area < size:
            best, size = (number, cell), area
    return best
