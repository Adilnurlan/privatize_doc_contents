"""How the text of a DOCX looks: headings, bold and the like, lists, alignment, pictures.

Read for the review only (ADR 0032). Styles are followed through ``basedOn``; the numbers
and bullets of lists are counted as Word counts them, for they are not in the text. Not
read: fonts, sizes, colours, table styles, tab stops, the first line's indent.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from lxml import etree

from engine.core.document_ir.formatting import Align, BlockFormat, Formatting, Picture, TextSpan
from engine.ocr.images import (
    MAX_DECODE_PIXELS,
    ImageError,
    declared_size,
    image_format,
    orientation,
)
from engine.parsers.docx import DocxModel, PlacedPicture, w
from engine.parsers.ooxml.model import Block, short_name
from engine.parsers.ooxml.package import OoxmlPackage

__all__ = ["read_format"]

_OFF = {"0", "false", "off", "none"}
_TOGGLES = {w("b"): "bold", w("i"): "italic", w("u"): "underline", w("strike"): "strike"}
_ALIGN: dict[str, Align] = {
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
    "left": "left",
    "start": "left",
}
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_LEVELS = 9
_LONGEST_LABEL = 40


@dataclass(frozen=True)
class _Look:
    """Properties of a paragraph or a run; None where nothing is said."""

    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    align: Align | None = None
    indent: float | None = None
    heading: int | None = None
    list_id: str | None = None
    level: int | None = None

    def over(self, below: _Look) -> _Look:
        """These properties, and those of ``below`` where nothing is said."""
        said = {k: v for k, v in vars(self).items() if v is not None}
        return replace(below, **said)


def read_format(model: DocxModel) -> Formatting:
    package = model.package
    styles = _Styles(_related(package, model.main_part, "styles"))
    lists = _Lists(_related(package, model.main_part, "numbering"), styles)
    labels: dict[str, str] = {}
    paragraphs: dict[etree._Element, _Look] = {}
    root = package.xml(model.main_part).getroot()
    short = short_name(model.main_part)
    for number, paragraph in enumerate(root.iter(w("p")), 1):
        look = paragraphs[paragraph] = styles.paragraph(paragraph)
        # The same text box twice, for old programs, is numbered once.
        if look.list_id is None or next(paragraph.iterancestors(_FALLBACK), None) is not None:
            continue
        label, indent = lists.next(look.list_id, look.level or 0)
        if label:
            labels[f"{short}#p{number}"] = label
        if look.indent is None and indent is not None:
            paragraphs[paragraph] = replace(look, indent=indent)

    blocks: dict[str, BlockFormat] = {}
    for block in model.blocks:
        base, _, kind = block.id.partition(":")
        if block.origin.paragraph is None or kind not in ("", "del"):
            continue
        slot = model.slots[block.segments[0].slot]
        element = next(slot.element.iterancestors(w("p")), None)
        if element is None:
            continue
        look = paragraphs.get(element) or styles.paragraph(element)
        shown = BlockFormat(
            heading=look.heading,
            align=_aligned(look),
            indent=max(look.indent or 0, 0),
            label=labels.get(base),
            spans=tuple(_spans(model, block, look, styles)),
        )
        if shown != _PLAIN:
            blocks[block.id] = shown
    return Formatting(blocks=blocks, pictures=tuple(_pictures(model, styles)))


_PLAIN = BlockFormat()


def _spans(model: DocxModel, block: Block, paragraph: _Look, styles: _Styles) -> Iterator[TextSpan]:
    last: TextSpan | None = None
    for segment in block.segments:
        run = next(model.slots[segment.slot].element.iterancestors(w("r")), None)
        look = (styles.run(run) if run is not None else _Look()).over(paragraph)
        span = TextSpan(
            start=segment.start,
            end=segment.end,
            bold=bool(look.bold),
            italic=bool(look.italic),
            underline=bool(look.underline),
            strike=bool(look.strike),
        )
        if last is not None:
            joined = span.model_copy(update={"start": last.start})
            if joined == last.model_copy(update={"end": span.end}):
                last = joined  # what is between them (a tab) looks the same
                continue
            if _said(last):
                yield last
        last = span
    if last is not None and _said(last):
        yield last


def _aligned(look: _Look) -> Align | None:
    return look.align if look.align != "left" else None


def _said(span: TextSpan) -> bool:
    return span.bold or span.italic or span.underline or span.strike


def _related(package: OoxmlPackage, part: str, kind: str) -> etree._Element | None:
    """The root of the part related to ``part`` that way (its styles, its numbering)."""
    for relationship in package.relationships(part):
        target = relationship.target
        if not relationship.type.endswith(f"/{kind}") or relationship.external:
            continue
        if package.has(target) and package.is_xml(target):
            return package.xml(target).getroot()
    return None


def _value(parent: etree._Element | None, path: str) -> str | None:
    element = parent.find(path) if parent is not None else None
    return element.get(w("val")) if element is not None else None


def _number(value: str | None, low: int, high: int) -> int | None:
    if value is None or not re.fullmatch(r"[+-]?[0-9]{1,9}", value):
        return None
    return min(max(int(value), low), high)


# --- styles --------------------------------------------------------------------------


class _Styles:
    def __init__(self, root: etree._Element | None) -> None:
        self._elements: dict[str, etree._Element] = {}
        self._looks: dict[str, _Look] = {}
        self._default: str | None = None  # of paragraphs
        self._document = _Look()
        if root is None:
            return
        for style in root.iter(w("style")):
            name = style.get(w("styleId"), "")
            self._elements[name] = style
            if style.get(w("type")) == "paragraph" and style.get(w("default")) in ("1", "true"):
                self._default = name
        defaults = root.find(w("docDefaults"))
        if defaults is not None:
            self._document = _run_look(defaults.find(f"{w('rPrDefault')}/{w('rPr')}")).over(
                _paragraph_look(defaults.find(f"{w('pPrDefault')}/{w('pPr')}"))
            )

    def look(self, name: str | None) -> _Look:
        """A style with those it is based on."""
        chain: list[str] = []
        look = _Look()
        while name is not None and name in self._elements and name not in chain:
            if name in self._looks:
                look = self._looks[name]
                break
            chain.append(name)
            name = _value(self._elements[name], w("basedOn"))
        for link in reversed(chain):
            style = self._elements[link]
            own = _run_look(style.find(w("rPr"))).over(_paragraph_look(style.find(w("pPr"))))
            if (_value(style, w("name")) or "").lower() == "title":
                own = replace(own, heading=1)
            look = self._looks[link] = own.over(look)
        return look

    def paragraph(self, paragraph: etree._Element) -> _Look:
        properties = paragraph.find(w("pPr"))
        name = _value(properties, w("pStyle")) or self._default
        look = _paragraph_look(properties).over(self.look(name).over(self._document))
        # A list may be ended by hand: number 0 is none.
        return replace(look, list_id=None) if look.list_id == "0" else look

    def run(self, run: etree._Element) -> _Look:
        properties = run.find(w("rPr"))
        if properties is None:
            return _Look()
        return _run_look(properties).over(self.look(_value(properties, w("rStyle"))))


def _run_look(properties: etree._Element | None) -> _Look:
    if properties is None:
        return _Look()
    said = {
        _TOGGLES[child.tag]: (child.get(w("val")) or "1") not in _OFF
        for child in properties
        if child.tag in _TOGGLES
    }
    return replace(_Look(), **said)  # type: ignore[arg-type]


def _paragraph_look(properties: etree._Element | None) -> _Look:
    if properties is None:
        return _Look()
    outline = _number(_value(properties, w("outlineLvl")), 0, _LEVELS)
    return _Look(
        align=_ALIGN.get(_value(properties, w("jc")) or ""),
        indent=_indent(properties),
        heading=outline + 1 if outline is not None and outline < _LEVELS else None,
        list_id=_value(properties, f"{w('numPr')}/{w('numId')}"),
        level=_number(_value(properties, f"{w('numPr')}/{w('ilvl')}"), 0, _LEVELS - 1),
    )


def _indent(properties: etree._Element) -> float | None:
    element = properties.find(w("ind"))
    if element is None:
        return None
    twentieths = _number(element.get(w("left")) or element.get(w("start")), 0, 20_000)
    return None if twentieths is None else twentieths / 20


# --- lists ---------------------------------------------------------------------------


@dataclass
class _Level:
    start: int = 1
    format: str = "decimal"
    text: str = ""
    legal: bool = False  # the numbers of the levels above are written 1, 2, 3
    indent: float | None = None


@dataclass
class _List:
    counts: str  # lists with the same one go on with each other's numbers
    levels: dict[int, _Level]
    restarts: dict[int, int] = field(default_factory=dict)


class _Lists:
    def __init__(self, root: etree._Element | None, styles: _Styles) -> None:
        self._styles = styles
        self._abstract: dict[str, etree._Element] = {}
        self._numbers: dict[str, etree._Element] = {}
        self._lists: dict[str, _List | None] = {}
        self._counts: dict[str, list[int | None]] = {}
        if root is not None:
            self._abstract = {
                e.get(w("abstractNumId"), ""): e for e in root.iterchildren(w("abstractNum"))
            }
            self._numbers = {e.get(w("numId"), ""): e for e in root.iterchildren(w("num"))}

    def next(self, list_id: str, level: int) -> tuple[str | None, float | None]:
        """The label of the list's next item at this level, and its indent."""
        first = list_id not in self._lists
        if first:
            self._lists[list_id] = self._read(list_id)
        found = self._lists[list_id]
        if found is None or level not in found.levels:
            return None, None
        counts = self._counts.setdefault(found.counts, [None] * _LEVELS)
        if first:
            for at in found.restarts:
                counts[at] = None
        for at in range(level):  # an item without those above it: they count as begun
            if counts[at] is None:
                counts[at] = self._start(found, at)
        now = counts[level]
        counts[level] = self._start(found, level) if now is None else now + 1
        counts[level + 1 :] = [None] * (_LEVELS - level - 1)
        own = found.levels[level]
        return _label(own, found.levels, counts), own.indent

    @staticmethod
    def _start(found: _List, level: int) -> int:
        if level in found.restarts:
            return found.restarts[level]
        return found.levels[level].start if level in found.levels else 1

    def _read(self, list_id: str) -> _List | None:
        number = self._numbers.get(list_id)
        if number is None:
            return None
        counts = _value(number, w("abstractNumId")) or ""
        abstract = self._abstract.get(counts)
        # A list style: the levels are where the style says.
        linked = _value(abstract, w("numStyleLink"))
        if linked is not None:
            other = self._numbers.get(self._styles.look(linked).list_id or "")
            counts = _value(other, w("abstractNumId")) or ""
            abstract = self._abstract.get(counts)
        if abstract is None:
            return None
        found = _List(counts, dict(_levels(abstract)))
        for override in number.iterchildren(w("lvlOverride")):
            level = _number(override.get(w("ilvl")), 0, _LEVELS - 1)
            start = _number(_value(override, w("startOverride")), 0, 10**6)
            found.levels.update(_levels(override))
            if level is not None and start is not None:
                found.restarts[level] = start
        return found


def _levels(parent: etree._Element) -> Iterator[tuple[int, _Level]]:
    for element in parent.iterchildren(w("lvl")):
        number = _number(element.get(w("ilvl")), 0, _LEVELS - 1)
        if number is None:
            continue
        start = _number(_value(element, w("start")), 0, 10**6)
        legal = element.find(w("isLgl"))
        properties = element.find(w("pPr"))
        yield (
            number,
            _Level(
                start=1 if start is None else start,
                format=_value(element, w("numFmt")) or "decimal",
                text=_value(element, w("lvlText")) or "",
                legal=legal is not None and (legal.get(w("val")) or "1") not in _OFF,
                indent=_indent(properties) if properties is not None else None,
            ),
        )


def _label(own: _Level, levels: dict[int, _Level], counts: list[int | None]) -> str | None:
    if own.format == "none":
        return None
    if own.format == "bullet":
        # Bullets are often characters of a symbol font, which mean nothing in another.
        return own.text if own.text in _BULLETS else _SYMBOLS.get(own.text, "•")

    def written(match: re.Match[str]) -> str:
        at = int(match[1]) - 1
        count = counts[at]
        if count is None:
            return ""
        style = levels[at].format if at in levels else "decimal"
        return _written(count, "decimal" if own.legal else style)

    return re.sub(r"%([1-9])", written, own.text)[:_LONGEST_LABEL].strip() or None


_BULLETS = frozenset("•◦▪■□○●–—-*+>→✓")
_SYMBOLS = {"o": "◦", "\uf0a7": "▪", "§": "▪", "\uf0fc": "✓", "\uf0d8": "→"}
_ALPHABETS = {
    "lowerLetter": "abcdefghijklmnopqrstuvwxyz",
    "upperLetter": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "russianLower": "абвгдежзиклмнопрстуфхцчшщэюя",
    "russianUpper": "АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЩЭЮЯ",
}
_ROMAN = (
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
    (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
)  # fmt: skip


def _written(count: int, style: str) -> str:
    letters = _ALPHABETS.get(style)
    if letters is not None and 1 <= count <= 5 * len(letters):
        repeated, at = divmod(count - 1, len(letters))
        return letters[at] * (repeated + 1)
    if style in ("lowerRoman", "upperRoman") and 1 <= count < 4000:
        roman = ""
        for value, sign in _ROMAN:
            roman += sign * (count // value)
            count %= value
        return roman.upper() if style == "upperRoman" else roman
    if style == "decimalZero":
        return f"{count:02}"
    return str(count)


# --- pictures ------------------------------------------------------------------------


def _pictures(model: DocxModel, styles: _Styles) -> Iterator[Picture]:
    package = model.package
    targets: dict[str, dict[str, str]] = {}
    ratios: dict[str, float | None] = {}
    for placed in model.pictures:
        if placed.story not in targets:
            targets[placed.story] = {
                r.id: r.target
                for r in package.relationships(placed.story)
                if not r.external and package.has(r.target)
            }
        part = targets[placed.story].get(placed.relationship)
        if part is not None and part not in ratios:
            ratios[part] = _ratio(package.read(part))
        ratio = ratios[part] if part is not None else None
        yield Picture(
            origin=placed.origin,
            before=_next_block(model, placed),
            part=part,
            width=placed.width,
            align=_aligned(styles.paragraph(placed.paragraph)),
            ratio=ratio,
            shown=ratio is not None,
        )


def _next_block(model: DocxModel, placed: PlacedPicture) -> str | None:
    if placed.at < len(model.blocks):
        return model.blocks[placed.at].id
    return next(iter(model.image_blocks), None)  # text read from images comes last


def _ratio(data: bytes) -> float | None:
    """Height to width of a PNG or JPEG as shown; None when it is not drawn."""
    kind = image_format(data)
    if kind is None:
        return None
    try:
        width, height = declared_size(data, kind)
    except ImageError:
        return None
    if not 0 < width * height <= MAX_DECODE_PIXELS:
        return None
    return width / height if orientation(data, kind) >= 5 else height / width
