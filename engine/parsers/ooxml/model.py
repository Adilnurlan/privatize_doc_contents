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

from collections.abc import Iterable
from dataclasses import dataclass, field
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
    "OoxmlModel",
    "Segment",
    "Slot",
    "SlotSlice",
    "Syntax",
    "add_authors",
    "all_xml_text",
    "embedded_warning",
    "find_thumbnails",
    "is_font",
    "is_media",
    "media_warning",
    "read_app",
    "read_core",
    "read_custom",
    "read_drawing",
    "read_other_xml",
    "read_relationships",
    "thumbnail_warning",
    "to_document",
]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
X_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
CUSTOM_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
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


class Syntax(StrEnum):
    """How a slot's text is interpreted, so that replacement text stays literal."""

    TEXT = "text"
    FORMULA = "formula"  # inside a "..." literal of a spreadsheet formula
    HEADER_FOOTER = "header_footer"  # spreadsheet page header/footer, "&" starts a code
    NUMBER_FORMAT = "number_format"  # inside a "..." literal of a number format


@dataclass(frozen=True, slots=True, eq=False)
class Slot:
    """One XML text node (``attribute is None``) or attribute value."""

    part: str
    element: etree._Element = field(repr=False)
    attribute: str | None = None
    syntax: Syntax = Syntax.TEXT

    def get(self) -> str:
        if self.attribute is None:
            return self.element.text or ""
        return self.element.get(self.attribute) or ""

    def set(self, value: str) -> None:
        if self.attribute is not None:
            self.element.set(self.attribute, value)
            return
        self.element.text = value
        if self.element.tag in _PRESERVE_SPACE and value != value.strip():
            self.element.set(_XML_SPACE, "preserve")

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


@dataclass
class OoxmlModel:
    package: OoxmlPackage
    slots: list[Slot] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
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


def read_drawing(model: OoxmlModel, part: str, kind: BlockKind = BlockKind.CHART_TEXT) -> None:
    """DrawingML text (shapes, charts, SmartArt), chart caches and alt text."""
    root = model.package.xml(part).getroot()
    short = short_name(part)
    for number, paragraph in enumerate(root.iter(f"{{{A_NS}}}p"), 1):
        pieces: list[Slot | SlotSlice | str] = []
        for element in paragraph.iter(f"{{{A_NS}}}t", f"{{{A_NS}}}br"):
            pieces.append("\n" if element.tag == f"{{{A_NS}}}br" else Slot(part, element))
        model.add(f"{short}#p{number}", kind, pieces, BlockOrigin(part=part))
    for number, value in enumerate(root.iter(f"{{{C_NS}}}v"), 1):
        model.add(
            f"{short}#v{number}", BlockKind.CHART_TEXT, [Slot(part, value)], BlockOrigin(part=part)
        )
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
        for value in prop:
            model.add(
                f"custom#{number}",
                BlockKind.METADATA,
                [Slot(part, value)],
                BlockOrigin(part=part, field=f"custom:{prop.get('name', '')}"),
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


def read_other_xml(model: OoxmlModel, part: str, root: etree._Element | None = None) -> None:
    """Every non-blank text node of a part the reader has no specific model for."""
    if root is None:
        root = model.package.xml(part).getroot()
    number = 0
    for element in root.iter():
        if isinstance(element.tag, str) and (element.text or "").strip():
            number += 1
            model.add(
                f"{part}#x{number}",
                BlockKind.OTHER_TEXT,
                [Slot(part, element)],
                BlockOrigin(part=part),
            )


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


def media_warning(count: int) -> ProcessingWarning:
    return ProcessingWarning(
        code="images_not_inspected",
        message=f"{count} image(s) were not inspected: text in images is not detected (OCR "
        "is not available yet). Check them yourself.",
    )


def embedded_warning(count: int) -> ProcessingWarning:
    return ProcessingWarning(
        code="embedded_content",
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
    """Every text node and attribute value of every XML part, one string per part.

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
        for element in root.iter():
            if element.text and element.text.strip():
                values.append(element.text)
            if element.tail and element.tail.strip():
                values.append(element.tail)
            values.extend(v for v in element.attrib.values() if v.strip())
        surfaces.append("\n".join(values))
    return surfaces


def to_document(
    source: SourceFile, model: OoxmlModel, document_format: DocumentFormat
) -> DocumentIR:
    return DocumentIR(
        format=document_format,
        source_name=source.name,
        source_sha256=source.sha256,
        blocks=tuple(
            TextBlock(id=b.id, kind=b.kind, text=b.text, origin=b.origin) for b in model.blocks
        ),
    )
