"""DOCX (WordprocessingML), read at the XML level.

python-docx exposes paragraphs and tables of the body, but not tracked deletions, field
codes, text boxes, comments' authors or the many other places text hides in, and saving
through it re-serializes every part. So the package is read with :mod:`ooxml.package`
and lxml, and python-docx only checks that an exported file opens.

What becomes a block (all of them are analyzed and can be anonymized):

* every paragraph of every story part: body, headers, footers, footnotes, endnotes,
  comments, glossary (building blocks). Paragraphs inside tables (with row and grid
  column, for column hints), text boxes (both the DrawingML and the VML fallback copy),
  content controls, hyperlinks, smart tags and fields are paragraphs like any other;
* a paragraph with tracked deletions gets a second block, its *previous version*
  (deleted text in its original context, inserted text left out);
* field codes of a paragraph (``HYPERLINK "mailto:..."``, ``fldSimple`` instructions);
* alt text and titles of pictures and shapes, table captions, hyperlink tooltips;
* external relationship targets (hyperlinks, template paths, mail-merge sources);
* chart and SmartArt text (DrawingML paragraphs, chart caches);
* document properties: title, subject, keywords, description, category, template,
  custom properties. Author, "last modified by", company and manager are removed on
  export instead (decision 4);
* any text node in any other XML part (custom XML data, unknown parts).

A block is a sequence of *segments*, each the whole text of one XML text node or
attribute ("slot"), joined by virtual separators for tabs and breaks. The exporter maps
replacements back onto slots.

Not inspected: images (reported, OCR is Phase 4) and binary embedded content - OLE
objects, embedded files, ActiveX, macros. The latter is a *blocking* warning: export is
refused unless explicitly allowed (decision 5).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from lxml import etree

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.parsers.base import DocumentError, ParseResult, SourceFile
from engine.parsers.ooxml.package import CONTENT_TYPES, REL_NS, OoxmlPackage

__all__ = ["DocxModel", "DocxParser", "Segment", "Slot", "read_docx"]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
CUSTOM_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
THUMBNAIL_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


_WML = "application/vnd.openxmlformats-officedocument.wordprocessingml"
STORY_KINDS: dict[str, BlockKind] = {
    f"{_WML}.document.main+xml": BlockKind.PARAGRAPH,
    f"{_WML}.template.main+xml": BlockKind.PARAGRAPH,
    "application/vnd.ms-word.document.macroEnabled.main+xml": BlockKind.PARAGRAPH,
    "application/vnd.ms-word.template.macroEnabledTemplate.main+xml": BlockKind.PARAGRAPH,
    f"{_WML}.document.glossary+xml": BlockKind.PARAGRAPH,
    f"{_WML}.header+xml": BlockKind.HEADER,
    f"{_WML}.footer+xml": BlockKind.FOOTER,
    f"{_WML}.footnotes+xml": BlockKind.FOOTNOTE,
    f"{_WML}.endnotes+xml": BlockKind.ENDNOTE,
    f"{_WML}.comments+xml": BlockKind.COMMENT,
}
MAIN_TYPES = frozenset(t for t in STORY_KINDS if t.endswith("main+xml"))
DRAWING_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml",
        "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
        "application/vnd.ms-office.drawingml.diagramDrawing+xml",
    }
)
CORE_TYPE = "application/vnd.openxmlformats-package.core-properties+xml"
APP_TYPE = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
CUSTOM_TYPE = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
PEOPLE_TYPE = f"{_WML}.people+xml"
SETTINGS_TYPE = f"{_WML}.settings+xml"
RELS_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
FONT_TYPES = ("application/vnd.openxmlformats-officedocument.obfuscatedFont", "font/")

# Document properties that become blocks; identity properties are removed on export.
CORE_TEXT_FIELDS = ("title", "subject", "keywords", "description", "category", "contentStatus")
CORE_IDENTITY_FIELDS = ((DC_NS, "creator"), (CP_NS, "lastModifiedBy"))
APP_TEXT_FIELDS = ("Template", "HyperlinkBase")
APP_IDENTITY_FIELDS = ("Company", "Manager")

_TEXT = {w("t"), w("delText")}
_FIELD = {w("instrText"), w("delInstrText")}
_SEPARATORS = {w("tab"): "\t", w("br"): "\n", w("cr"): "\n", w("noBreakHyphen"): "-"}
_INSERTED = {w("ins"), w("moveTo")}
_DELETED = {w("del"), w("moveFrom")}
_ALT_TEXT_ATTRIBUTES = ("descr", "title")


@dataclass(frozen=True, slots=True)
class Slot:
    """One XML text node (``attribute is None``) or attribute value."""

    part: str
    element: etree._Element = field(repr=False)
    attribute: str | None = None

    def get(self) -> str:
        if self.attribute is None:
            return self.element.text or ""
        return self.element.get(self.attribute) or ""

    def set(self, value: str) -> None:
        if self.attribute is not None:
            self.element.set(self.attribute, value)
            return
        self.element.text = value
        if self.element.tag in _TEXT | _FIELD:
            space = "{http://www.w3.org/XML/1998/namespace}space"
            if value != value.strip():
                self.element.set(space, "preserve")


@dataclass(frozen=True, slots=True)
class Segment:
    start: int  # in the block text
    end: int
    slot: int  # index into DocxModel.slots


@dataclass
class _Block:
    id: str
    kind: BlockKind
    text: str
    segments: list[Segment]
    origin: BlockOrigin


@dataclass
class DocxModel:
    package: OoxmlPackage
    slots: list[Slot] = field(default_factory=list)
    blocks: list[_Block] = field(default_factory=list)
    warnings: list[ProcessingWarning] = field(default_factory=list)
    main_part: str = ""
    thumbnails: list[str] = field(default_factory=list)

    def block_map(self) -> dict[str, _Block]:
        return {block.id: block for block in self.blocks}

    # --- building --------------------------------------------------------------------

    def _add(
        self,
        block_id: str,
        kind: BlockKind,
        pieces: list[Slot | str],
        origin: BlockOrigin,
    ) -> None:
        """A block from slots and separator strings, unless it has no text."""
        text: list[str] = []
        segments: list[Segment] = []
        position = 0
        for piece in pieces:
            value = piece if isinstance(piece, str) else piece.get()
            if not value:
                continue
            if not isinstance(piece, str):
                self.slots.append(piece)
                segments.append(Segment(position, position + len(value), len(self.slots) - 1))
            text.append(value)
            position += len(value)
        joined = "".join(text)
        if segments and joined.strip():
            self.blocks.append(_Block(block_id, kind, joined, segments, origin))


def read_docx(data: bytes) -> DocxModel:
    package = OoxmlPackage.open(data)
    model = DocxModel(package)
    main = [name for name in package.names if package.content_type(name) in MAIN_TYPES]
    if len(main) != 1:
        raise DocumentError("not a Word document (no single main document part)")
    model.main_part = main[0]
    if package.xml(model.main_part).getroot().tag != w("document"):
        raise DocumentError("Strict Open XML or unknown Word format: not supported")

    media = 0
    embedded = 0
    thumbnails = {
        r.target for r in package.relationships("") if r.type == THUMBNAIL_REL and not r.external
    }
    model.thumbnails = sorted(t for t in thumbnails if package.has(t))
    for name in package.names:
        content_type = package.content_type(name)
        if name in thumbnails:
            pass  # removed on export
        elif content_type in STORY_KINDS:
            _read_story(model, name, STORY_KINDS[content_type])
        elif content_type in DRAWING_TYPES:
            _read_drawing(model, name)
        elif content_type == CORE_TYPE:
            _read_core(model, name)
        elif content_type == APP_TYPE:
            _read_app(model, name)
        elif content_type == CUSTOM_TYPE:
            _read_custom(model, name)
        elif content_type == SETTINGS_TYPE:
            _read_settings(model, name)
        elif content_type == RELS_TYPE or name.endswith(".rels"):
            _read_relationships(model, name)
        elif content_type == PEOPLE_TYPE:
            pass  # authors only: replaced on export
        elif package.is_xml(name):
            _read_other_xml(model, name)
        elif content_type.startswith("image/") or name.lower().endswith((".emf", ".wmf")):
            media += 1
        elif content_type.startswith(FONT_TYPES):
            pass
        else:
            embedded += 1
    _warnings(model, media, embedded)
    return model


# --- stories -------------------------------------------------------------------------


def _short(part: str) -> str:
    return part.removeprefix("word/").removesuffix(".xml")


def _read_story(model: DocxModel, part: str, story_kind: BlockKind) -> None:
    root = model.package.xml(part).getroot()
    # Keyed by the element itself: that keeps lxml's proxy alive, so it stays the same.
    tables: dict[etree._Element, str] = {}
    for number, paragraph in enumerate(root.iter(w("p")), 1):
        base = f"{_short(part)}#p{number}"
        kind, origin = _paragraph_context(paragraph, story_kind, part, number, tables)
        items = list(_paragraph_items(paragraph))
        has_deleted = any(deleted for _, _, deleted in items)
        current = [piece for piece, inserted, deleted in items if not deleted and _is_text(piece)]
        model._add(base, kind, [_slot(part, p) for p in current], origin)
        if has_deleted:
            previous = [
                piece for piece, inserted, deleted in items if not inserted and _is_text(piece)
            ]
            model._add(
                f"{base}:del", BlockKind.DELETED_TEXT, [_slot(part, p) for p in previous], origin
            )
        codes = [piece for piece, _, _ in items if _is_field(piece)]
        model._add(f"{base}:fld", BlockKind.FIELD_CODE, [_slot(part, p) for p in codes], origin)

    for number, element in enumerate(_attribute_holders(root), 1):
        for attribute in element.attrib:
            local = etree.QName(attribute).localname
            caption = element.tag in _CAPTIONS and attribute == w("val")
            if local in _ALT_TEXT_ATTRIBUTES or attribute in _ATTRIBUTE_BLOCKS or caption:
                kind = BlockKind.FIELD_CODE if attribute == w("instr") else BlockKind.ALT_TEXT
                model._add(
                    f"{_short(part)}#a{number}.{local}",
                    kind,
                    [Slot(part, element, attribute)],
                    BlockOrigin(part=part),
                )


_ATTRIBUTE_BLOCKS = {
    w("instr"),  # fldSimple
    w("tooltip"),  # hyperlink
    f"{{{V_NS}}}alt",
    "alt",
    f"{{{O_NS}}}title",
}
_ATTRIBUTE_ELEMENTS = {"docPr", "cNvPr", "fldSimple", "hyperlink", "shape", "imagedata"}
_CAPTIONS = {w("tblCaption"), w("tblDescription")}


def _attribute_holders(root: etree._Element) -> Iterator[etree._Element]:
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        local = etree.QName(element).localname
        if local in _ATTRIBUTE_ELEMENTS or element.tag in _CAPTIONS:
            yield element


def _is_text(piece: etree._Element) -> bool:
    return piece.tag in _TEXT or piece.tag in _SEPARATORS


def _is_field(piece: etree._Element) -> bool:
    return piece.tag in _FIELD


def _slot(part: str, element: etree._Element) -> Slot | str:
    if element.tag in _SEPARATORS:
        return _SEPARATORS[element.tag]
    return Slot(part, element)


def _paragraph_items(
    paragraph: etree._Element,
) -> Iterator[tuple[etree._Element, bool, bool]]:
    """Text, separator and field elements of a paragraph, in order, without nested
    paragraphs (text boxes are paragraphs of their own); with (inserted, deleted)."""
    stack = list(reversed(paragraph))
    while stack:
        element = stack.pop()
        if element.tag == w("p"):
            continue
        is_item = element.tag in _TEXT or element.tag in _FIELD
        separator = element.tag in _SEPARATORS and element.getparent() is not None
        if separator and element.getparent().tag != w("r"):  # type: ignore[union-attr]
            separator = False  # w:tab in w:tabs is a tab stop, not a character
        if is_item or separator:
            inserted = deleted = False
            for ancestor in element.iterancestors():
                if ancestor is paragraph:
                    break
                if ancestor.tag in _INSERTED:
                    inserted = True
                elif ancestor.tag in _DELETED:
                    deleted = True
            yield element, inserted, deleted
            continue
        stack.extend(reversed(element))


def _paragraph_context(
    paragraph: etree._Element,
    story_kind: BlockKind,
    part: str,
    number: int,
    tables: dict[etree._Element, str],
) -> tuple[BlockKind, BlockOrigin]:
    for ancestor in paragraph.iterancestors():
        if ancestor.tag == w("txbxContent"):
            return BlockKind.TEXT_BOX, BlockOrigin(part=part, paragraph=number)
        if ancestor.tag == w("tc"):
            row = ancestor.getparent()
            table = row.getparent() if row is not None else None
            if row is None or table is None:
                break
            rows = [r for r in table if r.tag == w("tr")]
            column = 1
            for cell in row:
                if cell is ancestor:
                    break
                if cell.tag == w("tc"):
                    span = cell.find(f"{w('tcPr')}/{w('gridSpan')}")
                    column += int(span.get(w("val"), "1")) if span is not None else 1
            table_id = tables.setdefault(table, f"{_short(part)}#t{len(tables) + 1}")
            return BlockKind.TABLE_CELL, BlockOrigin(
                part=part,
                paragraph=number,
                table=table_id,
                row=rows.index(row) + 1,
                column=column,
            )
    return story_kind, BlockOrigin(part=part, paragraph=number)


# --- other parts ---------------------------------------------------------------------


def _read_drawing(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for number, paragraph in enumerate(root.iter(f"{{{A_NS}}}p"), 1):
        pieces: list[Slot | str] = []
        for element in paragraph.iter(f"{{{A_NS}}}t", f"{{{A_NS}}}br"):
            pieces.append("\n" if element.tag == f"{{{A_NS}}}br" else Slot(part, element))
        model._add(
            f"{_short(part)}#p{number}", BlockKind.CHART_TEXT, pieces, BlockOrigin(part=part)
        )
    for number, value in enumerate(root.iter(f"{{{C_NS}}}v"), 1):
        model._add(
            f"{_short(part)}#v{number}",
            BlockKind.CHART_TEXT,
            [Slot(part, value)],
            BlockOrigin(part=part),
        )


def _read_core(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for element in root:
        if not isinstance(element.tag, str):
            continue
        local = etree.QName(element).localname
        if local in CORE_TEXT_FIELDS:
            model._add(
                f"core#{local}",
                BlockKind.METADATA,
                [Slot(part, element)],
                BlockOrigin(part=part, field=f"core:{local}"),
            )


def _read_app(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for local in APP_TEXT_FIELDS:
        element = root.find(f"{{{APP_NS}}}{local}")
        if element is not None:
            model._add(
                f"app#{local}",
                BlockKind.METADATA,
                [Slot(part, element)],
                BlockOrigin(part=part, field=f"app:{local}"),
            )
    titles = root.find(f"{{{APP_NS}}}TitlesOfParts")
    if titles is not None:
        for number, element in enumerate(titles.iter(), 1):
            if element is not titles and (element.text or "").strip():
                model._add(
                    f"app#TitlesOfParts{number}",
                    BlockKind.METADATA,
                    [Slot(part, element)],
                    BlockOrigin(part=part, field="app:TitlesOfParts"),
                )


def _read_custom(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for number, prop in enumerate(root.iter(f"{{{CUSTOM_NS}}}property"), 1):
        for value in prop:
            model._add(
                f"custom#{number}",
                BlockKind.METADATA,
                [Slot(part, value)],
                BlockOrigin(part=part, field=f"custom:{prop.get('name', '')}"),
            )


def _read_settings(model: DocxModel, part: str) -> None:
    """Document variables and mail-merge settings keep their data in w:val attributes."""
    root = model.package.xml(part).getroot()
    holders = [*root.iter(w("docVar"))]
    for merge in root.iter(w("mailMerge")):
        holders.extend(e for e in merge.iter() if e is not merge)
    for number, element in enumerate(holders, 1):
        if element.get(w("val")):
            model._add(
                f"settings#{number}",
                BlockKind.OTHER_TEXT,
                [Slot(part, element, w("val"))],
                BlockOrigin(part=part),
            )


def _read_relationships(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for element in root:
        if element.tag == f"{{{REL_NS}}}Relationship" and element.get("TargetMode") == "External":
            model._add(
                f"{part}#{element.get('Id', '')}",
                BlockKind.HYPERLINK,
                [Slot(part, element, "Target")],
                BlockOrigin(part=part),
            )


def _read_other_xml(model: DocxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    number = 0
    for element in root.iter():
        if isinstance(element.tag, str) and (element.text or "").strip():
            number += 1
            model._add(
                f"{part}#x{number}",
                BlockKind.OTHER_TEXT,
                [Slot(part, element)],
                BlockOrigin(part=part),
            )


def _warnings(model: DocxModel, media: int, embedded: int) -> None:
    package = model.package
    stories = [n for n in package.names if package.content_type(n) in STORY_KINDS]
    tracked = hidden = comments = False
    for name in stories:
        root = package.xml(name).getroot()
        tracked |= any(True for _ in root.iter(*(_INSERTED | _DELETED)))
        hidden |= any(
            v.get(w("val"), "true") not in ("0", "false", "off") for v in root.iter(w("vanish"))
        )
        comments |= root.tag == w("comments") and len(root) > 0
    add = model.warnings.append
    if tracked:
        add(
            ProcessingWarning(
                code="docx_tracked_changes",
                message="The document has tracked changes. Inserted and deleted text are both "
                "analyzed and anonymized; the changes are kept.",
            )
        )
    if hidden:
        add(
            ProcessingWarning(
                code="docx_hidden_text",
                message="The document has hidden text. It is analyzed and anonymized like "
                "visible text.",
            )
        )
    if comments:
        add(
            ProcessingWarning(
                code="docx_comments",
                message="The document has comments. They are analyzed and anonymized; their "
                "authors are replaced by 'Author'.",
            )
        )
    if media:
        add(
            ProcessingWarning(
                code="images_not_inspected",
                message=f"{media} image(s) were not inspected: text in images is not "
                "detected (OCR is not available yet). Check them yourself.",
            )
        )
    if embedded:
        add(
            ProcessingWarning(
                code="embedded_content",
                message=f"{embedded} embedded object(s) (embedded files, OLE objects, ActiveX "
                "or macros) cannot be inspected. Export is refused unless unsupported content "
                "is explicitly allowed; it is then kept unchanged.",
                blocking=True,
            )
        )
    if model.thumbnails:
        add(
            ProcessingWarning(
                code="docx_thumbnail_removed",
                message="The document's preview image is removed on export: it shows the "
                "original first page.",
            )
        )
    add(
        ProcessingWarning(
            code="docx_identity_removed",
            message="Author, last modified by, company and manager are removed from the "
            "document properties on export.",
        )
    )


# --- parser --------------------------------------------------------------------------


def to_document(source: SourceFile, model: DocxModel) -> DocumentIR:
    return DocumentIR(
        format=DocumentFormat.DOCX,
        source_name=source.name,
        source_sha256=source.sha256,
        blocks=tuple(
            TextBlock(id=b.id, kind=b.kind, text=b.text, origin=b.origin) for b in model.blocks
        ),
    )


def all_xml_text(package: OoxmlPackage) -> list[str]:
    """Every text node and attribute value of every XML part, one string per part."""
    surfaces = []
    for name in package.names:
        if not (package.is_xml(name) or name.endswith(".rels") or name == CONTENT_TYPES):
            continue
        values: list[str] = []
        for element in package.xml(name).getroot().iter():
            if element.text and element.text.strip():
                values.append(element.text)
            values.extend(v for v in element.attrib.values() if v.strip())
        surfaces.append("\n".join(values))
    return surfaces


class DocxParser:
    def parse(self, source: SourceFile) -> ParseResult:
        model = read_docx(source.data)
        return ParseResult(to_document(source, model), list(model.warnings))

    def surfaces(self, source: SourceFile) -> list[str]:
        _check_opens(source.data)
        model = read_docx(source.data)
        return [*(b.text for b in model.blocks), *all_xml_text(model.package)]


def _check_opens(data: bytes) -> None:
    """The exported file must open as a Word document (python-docx)."""
    import io

    import docx

    try:
        docx.Document(io.BytesIO(data))
    except Exception as error:  # any failure means a broken output
        raise DocumentError("the output does not open as a Word document") from error
