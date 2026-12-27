"""How the cells of an XLSX look: bold and the like, alignment, a colour behind them.

Read for the review only (ADR 0032). Not read: fonts, the colours themselves, borders,
number formats, conditional formats, formatting of a part of a cell's text.
"""

from __future__ import annotations

from dataclasses import dataclass

from lxml import etree

from engine.core.document_ir.formatting import Align, BlockFormat, Formatting, TextSpan
from engine.parsers.xlsx import STYLES_TYPE, XlsxModel, x

__all__ = ["read_format"]

_ALIGN: dict[str, Align] = {
    "left": "left",
    "center": "center",
    "centerContinuous": "center",
    "right": "right",
    "justify": "justify",
    "distributed": "justify",
}
_FONT = {x("b"): "bold", x("i"): "italic", x("u"): "underline", x("strike"): "strike"}
_NOT_NUMBERS = {"s", "str", "inlineStr", "e", "b"}


@dataclass(frozen=True)
class _Style:
    font: dict[str, bool]
    align: Align | None
    shaded: bool


def read_format(model: XlsxModel) -> Formatting:
    styles = _styles(model)
    plain = _Style({}, None, False)
    blocks = {}
    for block in model.blocks:
        cell = model.cells.get(block.id)
        if cell is None:
            continue
        number = cell.get("s", "0")
        style = styles[int(number)] if number.isdecimal() and int(number) < len(styles) else plain
        # Excel sets numbers and dates to the right unless told otherwise.
        align = style.align or ("right" if cell.get("t", "n") not in _NOT_NUMBERS else None)
        shown = BlockFormat(
            align=align if align != "left" else None,
            shaded=style.shaded,
            spans=(TextSpan(start=0, end=len(block.text), **style.font),) if style.font else (),
        )
        if shown != _PLAIN:
            blocks[block.id] = shown
    return Formatting(blocks=blocks)


_PLAIN = BlockFormat()


def _styles(model: XlsxModel) -> list[_Style]:
    package = model.package
    parts = [name for name in package.names if package.content_type(name) == STYLES_TYPE]
    if not parts:
        return []
    root = package.xml(parts[0]).getroot()
    fonts = [
        {
            _FONT[child.tag]: True
            for child in font
            if child.tag in _FONT and child.get("val") not in ("0", "false", "none")
        }
        for font in _children(root, "fonts", "font")
    ]
    fills = [
        fill.find(f"{x('patternFill')}[@patternType='solid']") is not None
        for fill in _children(root, "fills", "fill")
    ]
    styles = []
    for xf in _children(root, "cellXfs", "xf"):
        alignment = xf.find(x("alignment"))
        horizontal = alignment.get("horizontal", "") if alignment is not None else ""
        styles.append(
            _Style(
                _at(fonts, xf.get("fontId")) or {},
                _ALIGN.get(horizontal),
                _at(fills, xf.get("fillId")) or False,
            )
        )
    return styles


def _children(root: etree._Element, holder: str, tag: str) -> list[etree._Element]:
    parent = root.find(x(holder))
    return list(parent.iterchildren(x(tag))) if parent is not None else []


def _at[T](items: list[T], index: str | None) -> T | None:
    if index is None or not index.isdecimal() or int(index) >= len(items):
        return None
    return items[int(index)]
