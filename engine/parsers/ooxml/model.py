"""What DOCX and XLSX have in common: blocks made of *slots*, and the shared parts.

A slot is one XML text node or attribute value. A block is a sequence of segments, each
a whole slot or a slice of one (a text literal inside a formula), joined by virtual
separators (tabs, breaks). Exporters map replacements back onto slots.

A slot can belong to several blocks: a paragraph and its previous version (DOCX), a
shared string used by many cells (XLSX). Slots are therefore deduplicated by the node
they point to, so edits coming from different blocks meet on one slot and are merged
instead of being applied one over another.

Shared parts read here: document properties (core, app, custom), external relationship
targets, DrawingML text (shapes, charts, SmartArt), any other XML part, and the
classification of binary parts (images, fonts, embedded objects).
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum

from lxml import etree

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageCounts, metadata_warning, read_image
from engine.ocr.images import image_format
from engine.ocr.layout import OcrBlock
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.ooxml.package import CONTENT_TYPES, REL_NS, OoxmlPackage, parse_xml

__all__ = [
    "APP_IDENTITY_FIELDS",
    "APP_NS",
    "APP_TYPE",
    "CORE_IDENTITY_FIELDS",
    "CORE_TYPE",
    "CUSTOM_TYPE",
    "DRAWING_TYPES",
    "RELS_TYPE",
    "THUMBNAIL_REL",
    "Block",
    "ImageBlock",
    "OoxmlModel",
    "Segment",
    "Slot",
    "SlotSlice",
    "Syntax",
    "VectorCopy",
    "add_authors",
    "add_timestamps",
    "all_xml_text",
    "embedded_warning",
    "find_thumbnails",
    "image_block_id",
    "is_date_code",
    "is_font",
    "is_media",
    "iso_to_text",
    "media_warnings",
    "raster_parts",
    "read_app",
    "read_core",
    "read_custom",
    "read_drawing",
    "read_media",
    "read_other_xml",
    "read_relationships",
    "serial_to_text",
    "thumbnail_warning",
    "to_document",
    "vector_copies",
]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
X_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"
APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
CUSTOM_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
CX_NS = "http://schemas.microsoft.com/office/drawing/2014/chartex"
SVG_TYPE = "image/svg+xml"
_SVG_BLIP = "{http://schemas.microsoft.com/office/drawing/2016/SVG/main}svgBlip"
_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
THUMBNAIL_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"

CORE_TYPE = "application/vnd.openxmlformats-package.core-properties+xml"
APP_TYPE = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
CUSTOM_TYPE = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
RELS_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
DRAWING_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.drawing+xml",  # XLSX sheet drawing
        "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml",
        "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
        "application/vnd.ms-office.drawingml.diagramDrawing+xml",
    }
)
_FONT_TYPES = ("application/vnd.openxmlformats-officedocument.obfuscatedFont", "font/")

# Document properties that become blocks; identity properties are removed on export.
CORE_TEXT_FIELDS = ("title", "subject", "keywords", "description", "category", "contentStatus")
CORE_IDENTITY_FIELDS = ((DC_NS, "creator"), (CP_NS, "lastModifiedBy"))
CORE_TIMESTAMP_FIELDS = (
    (DCTERMS_NS, "created"),
    (DCTERMS_NS, "modified"),
    (CP_NS, "lastPrinted"),
)
APP_TEXT_FIELDS = ("Template", "HyperlinkBase")
APP_IDENTITY_FIELDS = ("Company", "Manager")

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
# Text elements whose leading and trailing spaces are dropped without xml:space.
_PRESERVE_SPACE = frozenset(
    f"{{{ns}}}{tag}"
    for ns, tag in (
        (W_NS, "t"),
        (W_NS, "delText"),
        (W_NS, "instrText"),
        (W_NS, "delInstrText"),
        (X_NS, "t"),
    )
)
_ALT_TEXT_ATTRIBUTES = ("descr", "title")
_CHART_POINT = f"{{{C_NS}}}pt"
# A removed value takes these with it: a chart cache's point, a custom property.
_WRAPPERS = frozenset({_CHART_POINT, f"{{{CUSTOM_NS}}}property"})
_CUSTOM_DATES = frozenset({f"{{{VT_NS}}}filetime", f"{{{VT_NS}}}date"})


class Syntax(StrEnum):
    """How a slot's text is interpreted, so that replacement text stays literal."""

    TEXT = "text"
    FORMULA = "formula"  # inside a "..." literal of a spreadsheet formula
    HEADER_FOOTER = "header_footer"  # spreadsheet page header/footer, "&" starts a code
    NUMBER_FORMAT = "number_format"  # inside a "..." literal of a number format
    # A spreadsheet number shown as a date: read as an ISO date ("1998-03-13"), so date
    # recognizers see what the reader of the sheet sees. Written back as text.
    DATE_SERIAL = "date_serial"
    # An ISO 8601 date and time (a spreadsheet cell of type "d"): read like DATE_SERIAL,
    # "1998-03-13T00:00:00" as "1998-03-13". Written back as text.
    ISO_DATE = "iso_date"


_EPOCH_1900 = dt.datetime(1899, 12, 30)  # serial 1 is 1900-01-01 (from serial 61 on)
_EPOCH_1904 = dt.datetime(1904, 1, 1)
# Serials 1..60 of the 1900 system straddle Excel's fictional 1900-02-29: left as numbers.
_FIRST_SERIAL_1900 = 61
_ISO_DATE = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?"
)


def serial_to_text(raw: str, date1904: bool = False) -> str:
    """A date serial as ``YYYY-MM-DD`` (``YYYY-MM-DD HH:MM:SS`` with a time of day).

    Anything that is not a plain date serial (a time alone, the 1900 leap-year bug's
    range, an unparseable or out-of-range value) is returned unchanged.
    """
    try:
        serial = float(raw)
    except ValueError:
        return raw
    if not math.isfinite(serial) or serial < (1 if date1904 else _FIRST_SERIAL_1900):
        return raw
    try:
        value = (_EPOCH_1904 if date1904 else _EPOCH_1900) + dt.timedelta(
            seconds=round(serial * 86400)
        )
    except OverflowError:
        return raw
    if value.time() == dt.time():
        return value.date().isoformat()
    return value.strftime("%Y-%m-%d %H:%M:%S")


def iso_to_text(raw: str) -> str:
    """An ISO 8601 date and time as :func:`serial_to_text` writes one; anything else as is."""
    match = _ISO_DATE.fullmatch(raw.strip())
    if match is None:
        return raw
    date, hour, minute, second = match.groups()
    if hour is None or (hour, minute, second or "00") == ("00", "00", "00"):
        return date
    return f"{date} {hour}:{minute}:{second or '00'}"


@dataclass(frozen=True, slots=True, eq=False)
class Slot:
    """One XML text node (``attribute is None``) or attribute value."""

    part: str
    element: etree._Element = field(repr=False)
    attribute: str | None = None
    syntax: Syntax = Syntax.TEXT
    # DATE_SERIAL only: the workbook counts days from 1904-01-01, not from 1900.
    date1904: bool = False
    # An edited value is removed instead of rewritten: a placeholder is no timestamp
    # (BlockKind.TIMESTAMP) and no number of a chart's cache.
    removable: bool = False

    def get(self) -> str:
        if self.attribute is None:
            raw = self.element.text or ""
        else:
            raw = self.element.get(self.attribute) or ""
        if self.syntax is Syntax.DATE_SERIAL:
            return serial_to_text(raw, self.date1904)
        if self.syntax is Syntax.ISO_DATE:
            return iso_to_text(raw)
        return raw

    def set(self, value: str) -> None:
        if self.removable:
            if value != self.get():
                self.remove()
            return
        if self.attribute is not None:
            self.element.set(self.attribute, value)
            return
        self.element.text = value
        if self.element.tag in _PRESERVE_SPACE and value != value.strip():
            self.element.set(_XML_SPACE, "preserve")

    def remove(self) -> None:
        """The attribute goes, or the element; a chart value with its point (a cache
        without a point has no value at that index), a custom property's value with the
        property."""
        if self.attribute is not None:
            self.element.attrib.pop(self.attribute, None)
            return
        element = self.element
        for ancestor in element.iterancestors():
            if ancestor.tag in _WRAPPERS:
                element = ancestor
                break
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)

    def escape(self, text: str) -> str:
        """Replacement text written so that the slot's syntax reads it back literally."""
        if self.syntax is Syntax.FORMULA:
            return text.replace('"', '""')
        if self.syntax is Syntax.HEADER_FOOTER:
            return text.replace("&", "&&")
        if self.syntax is Syntax.NUMBER_FORMAT:
            return text.replace('"', "")
        return text


@dataclass(frozen=True, slots=True)
class SlotSlice:
    """Characters ``start:end`` of a slot's text."""

    slot: Slot
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Segment:
    start: int  # in the block text
    end: int
    slot: int  # index into OoxmlModel.slots
    offset: int = 0  # where the segment starts in the slot's text


@dataclass
class Block:
    id: str
    kind: BlockKind
    text: str
    segments: list[Segment]
    origin: BlockOrigin


@dataclass(frozen=True, slots=True)
class ImageBlock:
    """An OCR paragraph of an image part (ADR 0019)."""

    id: str
    part: str
    block: OcrBlock


@dataclass
class OoxmlModel:
    package: OoxmlPackage
    slots: list[Slot] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    image_blocks: dict[str, ImageBlock] = field(default_factory=dict)
    rasters: list[str] = field(default_factory=list)  # PNG and JPEG parts
    image_counts: ImageCounts = field(default_factory=ImageCounts)
    warnings: list[ProcessingWarning] = field(default_factory=list)
    thumbnails: list[str] = field(default_factory=list)
    _slot_ids: dict[tuple[etree._Element, str | None], int] = field(
        default_factory=dict, repr=False
    )
    _block_ids: set[str] = field(default_factory=set, repr=False)

    def block_map(self) -> dict[str, Block]:
        return {block.id: block for block in self.blocks}

    def slot_index(self, slot: Slot) -> int:
        """Index of the slot for this node, the same for every block that reaches it."""
        key = (slot.element, slot.attribute)
        index = self._slot_ids.get(key)
        if index is None:
            index = len(self.slots)
            self.slots.append(slot)
            self._slot_ids[key] = index
        return index

    def add(
        self,
        block_id: str,
        kind: BlockKind,
        pieces: list[Slot | SlotSlice | str],
        origin: BlockOrigin,
    ) -> Block | None:
        """A block from slots, slot slices and separator strings, unless it has no text."""
        text: list[str] = []
        segments: list[Segment] = []
        position = 0
        for piece in pieces:
            if isinstance(piece, str):
                value = piece
            elif isinstance(piece, SlotSlice):
                value = piece.slot.get()[piece.start : piece.end]
            else:
                value = piece.get()
            if not value:
                continue
            if isinstance(piece, SlotSlice):
                index = self.slot_index(piece.slot)
                segments.append(Segment(position, position + len(value), index, piece.start))
            elif isinstance(piece, Slot):
                index = self.slot_index(piece)
                segments.append(Segment(position, position + len(value), index))
            text.append(value)
            position += len(value)
        joined = "".join(text)
        if not segments or not joined.strip():
            return None
        if block_id in self._block_ids:
            raise DocumentError(f"the file has two elements at the same place ({block_id})")
        self._block_ids.add(block_id)
        block = Block(block_id, kind, joined, segments, origin)
        self.blocks.append(block)
        return block


def short_name(part: str) -> str:
    """ "word/header2.xml" -> "header2", "xl/charts/chart1.xml" -> "charts/chart1"."""
    for prefix in ("word/", "xl/"):
        part = part.removeprefix(prefix)
    return part.removesuffix(".xml")


# --- shared parts --------------------------------------------------------------------


def read_drawing(
    model: OoxmlModel,
    part: str,
    kind: BlockKind = BlockKind.CHART_TEXT,
    date1904: bool = False,
) -> None:
    """DrawingML text (shapes, charts, SmartArt), chart caches and alt text.

    ``date1904``: the workbook's date system, for a chart that does not name its own.
    """
    root = model.package.xml(part).getroot()
    short = short_name(part)
    for number, paragraph in enumerate(root.iter(f"{{{A_NS}}}p"), 1):
        pieces: list[Slot | SlotSlice | str] = []
        for element in paragraph.iter(f"{{{A_NS}}}t", f"{{{A_NS}}}br"):
            pieces.append("\n" if element.tag == f"{{{A_NS}}}br" else Slot(part, element))
        model.add(f"{short}#p{number}", kind, pieces, BlockOrigin(part=part))
    dates = _chart_date_values(root)
    own = root.find(f"{{{C_NS}}}date1904")
    in_1904 = date1904 if own is None else own.get("val", "1") in ("1", "true")
    for number, value in enumerate(root.iter(f"{{{C_NS}}}v"), 1):
        slot = Slot(part, value)
        if value in dates:
            # A cached date of a chart: read as a date, so the copies of a date of birth
            # in a chart are found; an edited point is removed (Excel and Word read the
            # cells again, and the point holds no number any more).
            slot = Slot(part, value, syntax=Syntax.DATE_SERIAL, date1904=in_1904, removable=True)
        model.add(f"{short}#v{number}", BlockKind.CHART_TEXT, [slot], BlockOrigin(part=part))
    number = 0
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if etree.QName(element).localname not in ("cNvPr", "docPr"):
            continue
        number += 1
        for attribute in _ALT_TEXT_ATTRIBUTES:
            model.add(
                f"{short}#a{number}.{attribute}",
                BlockKind.ALT_TEXT,
                [Slot(part, element, attribute)],
                BlockOrigin(part=part),
            )


def is_date_code(code: str) -> bool:
    """A number format that shows a date: not a duration ("[h]:mm" shows 1500 hours)."""
    from openpyxl.styles.numbers import is_date_format, is_timedelta_format

    return bool(code) and is_date_format(code) and not is_timedelta_format(code)


def _chart_date_values(root: etree._Element) -> set[etree._Element]:
    """The c:v of the points of number caches and literals shown in a date format, and
    the points of an Excel 2016 chart's (chartEx) levels in one."""
    values: set[etree._Element] = set()
    for cache in root.iter(f"{{{C_NS}}}numCache", f"{{{C_NS}}}numLit"):
        code = cache.findtext(f"{{{C_NS}}}formatCode") or ""
        for point in cache.iterchildren(_CHART_POINT):
            value = point.find(f"{{{C_NS}}}v")
            if value is not None and is_date_code(point.get("formatCode") or code):
                values.add(value)
    for level in root.iter(f"{{{CX_NS}}}lvl"):
        if is_date_code(level.get("formatCode") or ""):
            values.update(level.iterchildren(f"{{{CX_NS}}}pt"))
    return values


def read_core(model: OoxmlModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    identity = {f"{{{namespace}}}{local}" for namespace, local in CORE_IDENTITY_FIELDS}
    for element in root:
        if not isinstance(element.tag, str):
            continue
        local = etree.QName(element).localname
        if local in CORE_TEXT_FIELDS or element.tag in identity:
            model.add(
                f"core#{local}",
                BlockKind.AUTHOR if element.tag in identity else BlockKind.METADATA,
                [Slot(part, element)],
                BlockOrigin(part=part, field=f"core:{local}"),
            )
    timestamps = {f"{{{namespace}}}{local}" for namespace, local in CORE_TIMESTAMP_FIELDS}
    add_timestamps(
        model,
        "core#dates",
        part,
        (Slot(part, e, removable=True) for e in root if e.tag in timestamps),
        "core:created, modified, printed",
    )


def read_app(model: OoxmlModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for local in (*APP_TEXT_FIELDS, "Manager"):
        element = root.find(f"{{{APP_NS}}}{local}")
        if element is not None:
            model.add(
                f"app#{local}",
                BlockKind.AUTHOR if local == "Manager" else BlockKind.METADATA,
                [Slot(part, element)],
                BlockOrigin(part=part, field=f"app:{local}"),
            )
    titles = root.find(f"{{{APP_NS}}}TitlesOfParts")
    if titles is not None:
        for number, element in enumerate(titles.iter(), 1):
            if element is not titles and (element.text or "").strip():
                model.add(
                    f"app#TitlesOfParts{number}",
                    BlockKind.METADATA,
                    [Slot(part, element)],
                    BlockOrigin(part=part, field="app:TitlesOfParts"),
                )


def read_custom(model: OoxmlModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for number, prop in enumerate(root.iter(f"{{{CUSTOM_NS}}}property"), 1):
        name = prop.get("name", "")
        # The name labels the value ("Дата рождения: 1998-03-13T00:00:00Z"); it is not
        # changed. The items of a vector or an array are values of their own.
        label = f"{name}: " if name.strip() else ""
        values = [
            v for v in prop.iter() if v is not prop and isinstance(v.tag, str) and len(v) == 0
        ]
        for index, value in enumerate(values):
            # A date must stay a date: one that holds a replaced value goes, with its
            # property (a vector's size would be wrong without the item).
            model.add(
                f"custom#{number}" + (f".{index}" if index else ""),
                BlockKind.METADATA,
                [label, Slot(part, value, removable=value.tag in _CUSTOM_DATES)],
                BlockOrigin(part=part, field=f"custom:{name}"),
            )


def add_authors(model: OoxmlModel, part: str, slots: Iterable[Slot], what: str) -> None:
    """One author block per distinct name: copies of it elsewhere are then found."""
    seen: set[str] = set()
    for slot in slots:
        name = slot.get().strip()
        if not name or name in seen:
            continue
        seen.add(name)
        model.add(
            f"{short_name(part)}#author{len(seen)}",
            BlockKind.AUTHOR,
            [slot],
            BlockOrigin(part=part, field=what),
        )


def add_timestamps(
    model: OoxmlModel,
    block_id: str,
    part: str,
    slots: Iterable[Slot],
    what: str,
    kind: BlockKind = BlockKind.TIMESTAMP,
) -> None:
    """One block of a part's machine dates, one per line (TIMESTAMP by default)."""
    pieces: list[Slot | SlotSlice | str] = []
    for slot in slots:
        if slot.get().strip():
            pieces.extend(("\n", slot) if pieces else (slot,))
    model.add(block_id, kind, pieces, BlockOrigin(part=part, field=what))


def read_relationships(model: OoxmlModel, part: str) -> None:
    """External targets: mailto: links, file paths of templates and linked files."""
    root = model.package.xml(part).getroot()
    for element in root:
        if element.tag == f"{{{REL_NS}}}Relationship" and element.get("TargetMode") == "External":
            model.add(
                f"{part}#{element.get('Id', '')}",
                BlockKind.HYPERLINK,
                [Slot(part, element, "Target")],
                BlockOrigin(part=part),
            )


def read_other_xml(
    model: OoxmlModel, part: str, root: etree._Element | None = None, date1904: bool = False
) -> None:
    """Every non-blank text node of a part the reader has no specific model for.

    The cached dates of an Excel 2016 chart (chartEx) are read as dates, as in
    :func:`read_drawing`; ``date1904`` is the workbook's date system.
    """
    if root is None:
        root = model.package.xml(part).getroot()
    dates = _chart_date_values(root)
    number = 0
    for element in root.iter():
        if isinstance(element.tag, str) and (element.text or "").strip():
            number += 1
            slot = Slot(part, element)
            if element in dates:
                slot = Slot(
                    part, element, syntax=Syntax.DATE_SERIAL, date1904=date1904, removable=True
                )
            model.add(f"{part}#x{number}", BlockKind.OTHER_TEXT, [slot], BlockOrigin(part=part))


def find_thumbnails(package: OoxmlPackage) -> list[str]:
    targets = {
        r.target for r in package.relationships("") if r.type == THUMBNAIL_REL and not r.external
    }
    return sorted(t for t in targets if package.has(t))


def is_media(package: OoxmlPackage, name: str) -> bool:
    content_type = package.content_type(name)
    return content_type.startswith("image/") or name.lower().endswith((".emf", ".wmf"))


def is_font(package: OoxmlPackage, name: str) -> bool:
    return package.content_type(name).startswith(_FONT_TYPES)


def is_vml(package: OoxmlPackage, name: str) -> bool:
    return name.lower().endswith(".vml") or package.content_type(name).endswith("vmlDrawing")


def read_media(model: OoxmlModel, name: str, ocr: OcrSource | None) -> None:
    """Read an image part with OCR (PNG and JPEG; other formats are counted as not
    inspected). Every PNG and JPEG part loses its metadata on export."""
    data = model.package.read(name)
    raster = image_format(data) is not None
    if raster:
        model.rasters.append(name)
    engine = ocr() if raster and ocr is not None else None
    for block in read_image(data, engine, model.image_counts) or ():
        if block.text.strip():
            block_id = image_block_id(name, block.number)
            model.image_blocks[block_id] = ImageBlock(block_id, name, block)


def raster_parts(package: OoxmlPackage) -> list[str]:
    """The PNG and JPEG parts, by their content: those an export writes anew. The preview
    of the document is not among them, as it is removed."""
    thumbnails = find_thumbnails(package)
    return [
        name
        for name in package.names
        if name not in thumbnails
        and is_media(package, name)
        and image_format(package.read(name)) is not None
    ]


def image_block_id(part: str, number: int | str) -> str:
    return f"{part}#ocr{number}"


@dataclass(frozen=True, slots=True)
class VectorCopy:
    """A picture kept twice: as SVG, which Word and Excel show, and as a PNG for programs
    that cannot. ``element`` in ``part`` refers to the SVG."""

    element: etree._Element
    part: str
    vector: str
    raster: str | None


def vector_copies(package: OoxmlPackage) -> list[VectorCopy]:
    if not any(package.content_type(name) == SVG_TYPE for name in package.names):
        return []
    copies = []
    for name in package.names:
        if not package.is_xml(name):
            continue
        targets = {r.id: r.target for r in package.relationships(name) if not r.external}
        for element in package.xml(name).getroot().iter(_SVG_BLIP) if targets else ():
            blip = next(element.iterancestors(f"{{{A_NS}}}blip"), None)
            vector = targets.get(element.get(_EMBED, ""))
            if blip is not None and vector is not None and package.has(vector):
                raster = targets.get(blip.get(_EMBED, ""))
                copies.append(VectorCopy(element, name, vector, raster))
    return copies


def media_warnings(model: OoxmlModel) -> list[ProcessingWarning]:
    package = model.package
    # Of an SVG only the text in it is read, as in any XML; what it draws is looked at in
    # its PNG copy, if there is one.
    vectors = {name for name in package.names if package.content_type(name) == SVG_TYPE}
    vectors -= {copy.vector for copy in vector_copies(package) if copy.raster in model.rasters}
    counts = replace(model.image_counts, not_read=model.image_counts.not_read + len(vectors))
    warnings = counts.warnings()
    if model.rasters:
        warnings.append(metadata_warning(len(model.rasters)))
    return warnings


def embedded_warning(count: int) -> ProcessingWarning:
    return ProcessingWarning(
        code="embedded_content",
        count=count,
        message=f"{count} embedded object(s) (embedded files, OLE objects, ActiveX or macros) "
        "cannot be inspected. Export is refused unless unsupported content is explicitly "
        "allowed; it is then kept unchanged.",
        blocking=True,
    )


def thumbnail_warning(prefix: str, what: str) -> ProcessingWarning:
    return ProcessingWarning(
        code=f"{prefix}_thumbnail_removed",
        message=f"The {what}'s preview image is removed on export: it shows the original content.",
    )


def all_xml_text(package: OoxmlPackage) -> list[str]:
    """Every text node and attribute value of every XML part, one string per part: the
    text nodes in order, then the attribute values.

    A VML part that is not well-formed XML is included as raw text instead, so that
    nothing in it escapes verification.
    """
    surfaces = []
    for name in package.names:
        vml = is_vml(package, name)
        if not (vml or package.is_xml(name) or name.endswith(".rels") or name == CONTENT_TYPES):
            continue
        try:
            root = (
                parse_xml(package.read(name), name).getroot()
                if vml
                else package.xml(name).getroot()
            )
        except DocumentError:
            if not vml:
                raise
            surfaces.append(package.read(name).decode("utf-8", errors="replace"))
            continue
        values: list[str] = []
        attributes: list[str] = []  # after the text, so that runs of one text stay together
        for element in root.iter():
            if element.text and element.text.strip():
                values.append(element.text)
            if element.tail and element.tail.strip():
                values.append(element.tail)
            attributes.extend(v for v in element.attrib.values() if v.strip())
        surfaces.append("\n".join(values + attributes))
    return surfaces


def to_document(
    source: SourceFile, model: OoxmlModel, document_format: DocumentFormat
) -> DocumentIR:
    return DocumentIR(
        format=document_format,
        source_name=source.name,
        source_sha256=source.sha256,
        blocks=(
            *(TextBlock(id=b.id, kind=b.kind, text=b.text, origin=b.origin) for b in model.blocks),
            *(
                TextBlock(
                    id=b.id,
                    kind=BlockKind.IMAGE_TEXT,
                    text=b.block.text,
                    origin=BlockOrigin(part=b.part),
                )
                for b in model.image_blocks.values()
            ),
        ),
    )
