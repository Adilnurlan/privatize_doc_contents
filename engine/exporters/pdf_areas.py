"""Areas of PDF pages painted over by hand: everything under them removed, and checked.

What :func:`clear_areas` removes under an area:

* text and image pixels, by an applied redaction, as for a found value;
* drawings (a signature is often a curve, not an image): every path that touches the
  area goes whole. Straight horizontal and vertical lines and plain rectangles (table
  rules, backgrounds) are drawn again without their part under the area; any other path
  that reached outside is gone there too. The page is compared before and after, and the
  export says so when it changed outside the area;
* annotations, form fields and links.

A black bar is then drawn there. :func:`failed_areas` checks the *output* without relying
on OCR: no text, annotation or drawing but the bar may be there, and with the bar taken
off a copy, what is left must be one flat colour. What this module cannot remove (a colour
gradient of the page's own) fails that check, and nothing is written.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from engine.core.document_ir.layout import PageArea

__all__ = [
    "clear_areas",
    "draw_bars",
    "failed_areas",
    "page_areas",
    "remove_annotations",
    "subtract",
]

Rect = tuple[float, float, float, float]
Mark = Callable[[Any, list[Any]], None]
Characters = Callable[[Any], Iterable[Rect]]

_STRAIGHT = 0.01  # points a line may lean and still be horizontal or vertical
_SAME = 0.1  # points two boxes may differ and still be the same
_EDGE = 1.0  # points at the area's edge the check leaves out: smoothing, neighbours
_ZOOM = 2.0  # resolution of the check, in pixels per point
_CURVE_STEPS = 16  # points a curve's extent is measured at
_VISIBLE = 64  # difference between pixels that a person would see
_SPECKS = 3  # pixels that may differ like that next to an area
_MARGIN = 2  # points around an area, or a character that went with it, not compared
_FLAT = 2  # difference between pixels that still counts as one colour


def page_areas(page: Any, areas: Iterable[PageArea]) -> list[Any]:
    """The areas on a page, in unrotated page space, where redaction works."""
    import pymupdf

    width, height = page.rect.width, page.rect.height
    boxes = []
    for area in areas:
        if area.on(page.number + 1):
            shown = pymupdf.Rect(
                area.x * width,
                area.y * height,
                (area.x + area.width) * width,
                (area.y + area.height) * height,
            )
            boxes.append((shown * page.derotation_matrix).normalize())
    return boxes


def remove_annotations(page: Any, areas: Sequence[Any]) -> None:
    """Remove the annotations, form fields and links that touch an area."""

    def touches(box: Any) -> bool:
        return any(_touch(box, area) for area in areas)

    for widget in list(page.widgets() or []):
        if touches(widget.rect):
            page.delete_widget(widget)
    for xref in [a.xref for a in page.annots() or [] if a.type[1] != "Redact" and touches(a.rect)]:
        annotation = page.load_annot(xref)
        if annotation is not None:  # a pop-up goes with its note
            page.delete_annot(annotation)
    for link in page.get_links():
        # Only links are given on the page as shown.
        if touches(link["from"] * page.derotation_matrix):
            page.delete_link(link)


def clear_areas(page: Any, areas: Sequence[Any], mark: Mark, characters: Characters) -> bool:
    """Remove everything under the areas; whether the page changed next to them too.

    ``mark`` adds the redaction mark, ``characters`` gives the boxes of the page's
    characters. The bars are drawn by :func:`draw_bars`, last.
    """
    before = page.get_drawings()
    content = _Content.of(page)
    # A character the area touches goes whole, which needs no warning.
    ignored = [*areas, *(b for b in characters(page) if any(_touch(b, a) for a in areas))]
    looked = _picture(page)
    mark(page, list(areas))
    page.apply_redactions(images=2, graphics=2, text=0)  # pixels, touched paths, text
    left = {_path_key(path) for path in page.get_drawings()}
    # Drawn again behind the page, the last one first, so that they keep their order. One
    # that lay over text or a picture goes on top: behind, it would show what it covered.
    above: list[dict[str, Any]] = []
    for path in reversed([p for p in before if _path_key(p) not in left]):
        if content.under(path):
            above.append(path)
        else:
            _draw_outside(page, path, areas, overlay=False)
    for path in reversed(above):
        _draw_outside(page, path, areas, overlay=True)
    return _differs(looked, _picture(page), ignored)


def _picture(page: Any) -> np.ndarray[Any, np.dtype[np.uint8]]:
    """The page in unrotated space, one pixel per point."""
    rotation = page.rotation
    page.set_rotation(0)
    try:
        pixmap = page.get_pixmap(alpha=False, annots=False)
    finally:
        page.set_rotation(rotation)
    return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.h, pixmap.w, pixmap.n)


def _differs(
    before: np.ndarray[Any, np.dtype[np.uint8]],
    after: np.ndarray[Any, np.dtype[np.uint8]],
    ignored: Iterable[Any],
) -> bool:
    if before.shape != after.shape:
        return True
    changed = np.abs(before.astype(np.int16) - after).max(axis=2) > _VISIBLE
    for x0, y0, x1, y1 in ignored:
        left, top = max(int(x0) - _MARGIN, 0), max(int(y0) - _MARGIN, 0)
        changed[top : max(int(y1) + 1 + _MARGIN, 0), left : max(int(x1) + 1 + _MARGIN, 0)] = False
    return int(changed.sum()) > _SPECKS


@dataclass(frozen=True)
class _Content:
    """The text and pictures of a page, in the order they are drawn."""

    positions: np.ndarray[Any, np.dtype[np.int64]]
    boxes: np.ndarray[Any, np.dtype[np.float64]]

    @classmethod
    def of(cls, page: Any) -> _Content:
        entries = [
            (position, box)
            for position, (kind, box, *_) in enumerate(page.get_bboxlog())
            if "text" in kind or "image" in kind or "shade" in kind
        ]
        return cls(
            np.array([position for position, _ in entries], dtype=np.int64),
            np.array([box for _, box in entries], dtype=np.float64).reshape(-1, 4),
        )

    def under(self, path: dict[str, Any]) -> bool:
        """Whether a drawing lies over some of it."""
        boxes = self.boxes[self.positions < path["seqno"]]
        return any(
            (
                (boxes[:, 0] < x1) & (boxes[:, 2] > x0) & (boxes[:, 1] < y1) & (boxes[:, 3] > y0)
            ).any()
            for x0, y0, x1, y1 in _covered(path)
        )


def draw_bars(page: Any, areas: Iterable[Any]) -> None:
    for area in areas:
        page.draw_rect(area, color=None, fill=(0, 0, 0), overlay=True)


# --- drawings ------------------------------------------------------------------------


def _path_key(path: dict[str, Any]) -> tuple[Any, ...]:
    points = tuple(
        round(value, 2)
        for item in path["items"]
        for part in item[1:]
        if not isinstance(part, int)
        for value in _numbers(part)
    )
    return path["type"], path.get("color"), path.get("fill"), path.get("width"), points


def _numbers(part: Any) -> list[float]:
    if isinstance(part, float):
        return [part]
    return [v for p in part for v in (_numbers(p) if not isinstance(p, float) else [p])]


def _plain(path: dict[str, Any]) -> bool:
    """Only rules and rectangles: they say nothing, and can be cut to size."""
    kinds = {item[0] for item in path["items"]}
    if "f" in path["type"]:
        # Rectangles in each other with this rule are frames, not boxes.
        return kinds == {"re"} and (len(path["items"]) == 1 or not path.get("even_odd"))
    return kinds <= {"re", "l"} and all(
        abs(item[1].x - item[2].x) < _STRAIGHT or abs(item[1].y - item[2].y) < _STRAIGHT
        for item in path["items"]
        if item[0] == "l"
    )


def _draw_outside(page: Any, path: dict[str, Any], areas: Sequence[Any], *, overlay: bool) -> None:
    """Draw again what of a removed drawing is outside the areas: the parts of a plain
    one, and any other whole if it does not touch them (MuPDF counts a curve's control
    points as the curve, and removes some it need not)."""
    cuts = [tuple(area) for area in areas]
    if not _plain(path):
        if not any(_touch(_extent(path), cut) for cut in cuts):
            _draw_whole(page, path, overlay)
        return
    parts = [_fill_outside, _stroke_outside]
    # The stroke lies over the fill: what goes behind the page is drawn the other way round.
    for part in parts if overlay else reversed(parts):
        part(page, path, cuts, overlay)


def _draw_whole(page: Any, path: dict[str, Any], overlay: bool) -> None:
    shape = page.new_shape()
    for kind, *parts in path["items"]:
        if kind == "c":
            shape.draw_bezier(*parts)
        elif kind == "l":
            shape.draw_line(*parts)
        elif kind == "re":
            shape.draw_rect(parts[0])
        else:
            shape.draw_quad(parts[0])
    stroke, fill = path.get("stroke_opacity"), path.get("fill_opacity")
    shape.finish(
        color=path.get("color") if "s" in path["type"] else None,
        fill=path.get("fill") if "f" in path["type"] else None,
        width=path.get("width") or 0.0,
        dashes=path.get("dashes") or None,
        lineCap=max(path.get("lineCap") or (0,)),
        lineJoin=int(path.get("lineJoin") or 0),
        even_odd=bool(path.get("even_odd")),
        closePath=bool(path.get("closePath")),
        stroke_opacity=1 if stroke is None else stroke,
        fill_opacity=1 if fill is None else fill,
    )
    shape.commit(overlay=overlay)


def _fill_outside(page: Any, path: dict[str, Any], cuts: Sequence[Rect], overlay: bool) -> None:
    import pymupdf

    if path.get("fill") is None or "f" not in path["type"]:
        return
    boxes = [tuple(item[1]) for item in path["items"] if item[0] == "re"]
    pieces = [piece for box in boxes for piece in subtract(box, cuts)]
    if not pieces:
        return
    shape = page.new_shape()
    for piece in pieces:
        shape.draw_rect(pymupdf.Rect(piece))
    opacity = path.get("fill_opacity")
    shape.finish(color=None, fill=path["fill"], fill_opacity=1 if opacity is None else opacity)
    shape.commit(overlay=overlay)


def _stroke_outside(page: Any, path: dict[str, Any], cuts: Sequence[Rect], overlay: bool) -> None:
    if path.get("color") is None or "s" not in path["type"]:
        return
    width = path.get("width") or 0.0
    half = max(width, 0.5) / 2
    shape = page.new_shape()
    drawn = False
    for x0, y0, x1, y1 in _lines(path):
        level = abs(y0 - y1) < _STRAIGHT
        # The line with its thickness, cut like a rectangle, but only along its length.
        band = (
            (min(x0, x1), y0 - half, max(x0, x1), y0 + half)
            if level
            else (x0 - half, min(y0, y1), x0 + half, max(y0, y1))
        )
        crossing = [
            (a[0], band[1], a[2], band[3]) if level else (band[0], a[1], band[2], a[3])
            for a in cuts
            if _touch(a, band)
        ]
        for a0, b0, a1, b1 in subtract(band, crossing):
            shape.draw_line((a0, y0) if level else (x0, b0), (a1, y0) if level else (x0, b1))
            drawn = True
    if not drawn:
        return
    opacity = path.get("stroke_opacity")
    shape.finish(
        color=path["color"],
        width=width,
        dashes=path.get("dashes") or None,
        stroke_opacity=1 if opacity is None else opacity,
        closePath=False,
    )
    shape.commit(overlay=overlay)


def subtract(box: Rect, cuts: Iterable[Rect]) -> list[Rect]:
    """The box without the cuts, as boxes."""
    pieces = [box]
    for cx0, cy0, cx1, cy1 in cuts:
        rest: list[Rect] = []
        for piece in pieces:
            x0, y0, x1, y1 = piece
            if not _touch(piece, (cx0, cy0, cx1, cy1)):
                rest.append(piece)
                continue
            top, bottom = max(y0, cy0), min(y1, cy1)
            rest += [
                part
                for part in (
                    (x0, y0, x1, top),
                    (x0, bottom, x1, y1),
                    (x0, top, min(x1, cx0), bottom),
                    (max(x0, cx1), top, x1, bottom),
                )
                if part[2] - part[0] > 1e-6 and part[3] - part[1] > 1e-6
            ]
        pieces = rest
    return pieces


def _touch(a: Any, b: Any) -> bool:
    return bool(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])


# --- the check -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Checked:
    area: Any
    core: Any  # without its edge


def failed_areas(
    document: Any,
    areas: Sequence[PageArea],
    mark: Mark,
    characters: Characters,
) -> list[int]:
    """The pages (from 1) where something is left under an area. ``document`` is an open
    copy of the output: it is changed here, and must not be saved."""
    failed = []
    for page in document:
        boxes = page_areas(page, areas)
        if boxes and not _clean(page, [_Checked(b, _core(b)) for b in boxes], mark, characters):
            failed.append(page.number + 1)
    return failed


def _core(area: Any) -> Any:
    inset_x, inset_y = min(_EDGE, area.width / 4), min(_EDGE, area.height / 4)
    return type(area)(area.x0 + inset_x, area.y0 + inset_y, area.x1 - inset_x, area.y1 - inset_y)


def _clean(
    page: Any,
    checked: Sequence[_Checked],
    mark: Mark,
    characters: Characters,
) -> bool:
    def under(box: Any) -> bool:
        return any(_touch(box, c.core) for c in checked)

    placed = [a.rect for a in page.annots() or []]
    placed += [w.rect for w in page.widgets() or []]
    placed += [link["from"] * page.derotation_matrix for link in page.get_links()]
    if any(under(box) for box in placed):
        return False
    if any(under(box) for box in characters(page)):
        return False
    bars = 0
    for path in page.get_drawings():
        if not any(under(box) for box in _covered(path)):
            continue
        if not any(_is_bar(path, c.area) for c in checked):
            return False
        bars += 1
    if bars < len({tuple(round(v, 1) for v in c.area) for c in checked}):
        return False
    mark(page, [c.area for c in checked])
    page.apply_redactions(images=0, graphics=2, text=1)  # only the bars
    page.set_rotation(0)
    for c in checked:
        import pymupdf

        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(_ZOOM, _ZOOM), clip=c.core, alpha=False, annots=False
        )
        pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(-1, pixmap.n)
        if len(pixels) and int(np.ptp(pixels, axis=0).max()) > _FLAT:
            return False
    return True


def _extent(path: dict[str, Any]) -> Rect:
    """The box of what is drawn. MuPDF's own counts the control points of curves, which
    lie outside the curve: a signature inside an area would seem to reach out of it."""
    xs: list[float] = []
    ys: list[float] = []
    for kind, *parts in path["items"]:
        if kind == "c":
            for step in range(_CURVE_STEPS + 1):
                t = step / _CURVE_STEPS
                weights = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3)
                xs.append(sum(w * p.x for w, p in zip(weights, parts, strict=True)))
                ys.append(sum(w * p.y for w, p in zip(weights, parts, strict=True)))
        elif kind == "l":
            xs += [p.x for p in parts]
            ys += [p.y for p in parts]
        else:  # "re" and "qu" lie in the drawing's box
            box = parts[0] if kind == "re" else parts[0].rect
            xs += [box.x0, box.x1]
            ys += [box.y0, box.y1]
    half = (path.get("width") or 0.0) / 2
    return min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half


def _covered(path: dict[str, Any]) -> list[Rect]:
    """The boxes a drawing covers: a frame or a set of rules, only its lines."""
    half = max(path.get("width") or 0.0, 0.1) / 2
    if not _plain(path):
        x0, y0, x1, y1 = path["rect"]
        return [(x0 - half, y0 - half, x1 + half, y1 + half)]
    if "f" in path["type"]:
        return [tuple(item[1]) for item in path["items"]]
    return [
        (min(x0, x1) - half, min(y0, y1) - half, max(x0, x1) + half, max(y0, y1) + half)
        for x0, y0, x1, y1 in _lines(path)
    ]


def _lines(path: dict[str, Any]) -> list[Rect]:
    """The straight lines of a drawing, a rectangle as its four sides."""
    lines = [(*item[1], *item[2]) for item in path["items"] if item[0] == "l"]
    for item in path["items"]:
        if item[0] == "re":
            x0, y0, x1, y1 = item[1]
            lines += [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
    return lines


def _is_bar(path: dict[str, Any], area: Any) -> bool:
    return bool(
        path["type"] == "f"
        and len(path["items"]) == 1
        and path["items"][0][0] == "re"
        and all(v == 0 for v in path["fill"])
        and all(abs(a - b) < _SAME for a, b in zip(path["rect"], area, strict=True))
    )
