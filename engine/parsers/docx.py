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
* any text node in any other XML part (custom XML data, unknown parts);
* the file's own dates, one ``timestamp`` block per part: when the file was created,
  saved and printed, when revisions and comments were made, the date a date picker
  stores. One that holds a replaced value is removed on export (it must stay a date).

A block is a sequence of *segments*, each the whole text of one XML text node or
attribute ("slot"), joined by virtual separators for tabs and breaks. The exporter maps
replacements back onto slots.

Images: PNG and JPEG parts are read with OCR (ADR 0019); other image formats are
reported as not inspected. Not inspected: binary embedded content - OLE
objects, embedded files, ActiveX, macros. The latter is a *blocking* warning: export is
refused unless explicitly allowed (decision 5).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from lxml import etree

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import BlockKind, BlockOrigin, DocumentFormat
from engine.ocr.base import OcrSource
from engine.parsers.base import DocumentError, ParseResult, SourceFile
from engine.parsers.docx_pages import pages_of
from engine.parsers.ooxml.model import (
    APP_TYPE,
    CORE_TYPE,
    CUSTOM_TYPE,
    DRAWING_TYPES,
    RELS_TYPE,
    OoxmlModel,
    Slot,
    SlotSlice,
    add_authors,
    add_timestamps,
    all_xml_text,
    embedded_warning,
    find_thumbnails,
    is_font,
    is_media,
    media_warnings,
    read_app,
    read_core,
    read_custom,
    read_drawing,
    read_media,
    read_other_xml,
    read_relationships,
    short_name,
    thumbnail_warning,
    to_document,
)
from engine.parsers.ooxml.package import OoxmlPackage

__all__ = ["DocxModel", "DocxParser", "PlacedPicture", "read_docx"]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
W16CEX_NS = "http://schemas.microsoft.com/office/word/2018/wordml/cex"
W16DU_NS = "http://schemas.microsoft.com/office/word/2023/wordml/word16du"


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
PEOPLE_TYPE = f"{_WML}.people+xml"
COMMENTS_EXTENSIBLE_TYPE = f"{_WML}.commentsExtensible+xml"
SETTINGS_TYPE = f"{_WML}.settings+xml"

_TEXT = {w("t"), w("delText")}
_FIELD = {w("instrText"), w("delInstrText")}
_SEPARATORS = {w("tab"): "\t", w("br"): "\n", w("cr"): "\n", w("noBreakHyphen"): "-"}
_INSERTED = {w("ins"), w("moveTo")}
_DELETED = {w("del"), w("moveFrom")}
_ALT_TEXT_ATTRIBUTES = ("descr", "title")


@dataclass(frozen=True, slots=True)
class PlacedPicture:
    """A picture in the text, for the review (:mod:`docx_format`)."""

    story: str  # the part it is in
    relationship: str  # the image, by its id there
    width: float | None  # points
    origin: BlockOrigin
    at: int  # how many blocks come before it
    paragraph: etree._Element = field(repr=False)


@dataclass
class DocxModel(OoxmlModel):
    main_part: str = ""
    pictures: list[PlacedPicture] = field(default_factory=list)


def read_docx(data: bytes, ocr: OcrSource | None = None) -> DocxModel:
    package = OoxmlPackage.open(data)
    model = DocxModel(package)
    main = [name for name in package.names if package.content_type(name) in MAIN_TYPES]
    if len(main) != 1:
        raise DocumentError("not a Word document (no single main document part)")
    model.main_part = main[0]
    if package.xml(model.main_part).getroot().tag != w("document"):
        raise DocumentError("Strict Open XML or unknown Word format: not supported")

    embedded = 0
    model.thumbnails = find_thumbnails(package)
    for name in package.names:
        content_type = package.content_type(name)
        if name in model.thumbnails:
            pass  # removed on export
        elif content_type in STORY_KINDS:
            _read_story(model, name, STORY_KINDS[content_type])
        elif content_type in DRAWING_TYPES:
            read_drawing(model, name)
        elif content_type == CORE_TYPE:
            read_core(model, name)
        elif content_type == APP_TYPE:
            read_app(model, name)
        elif content_type == CUSTOM_TYPE:
            read_custom(model, name)
        elif content_type == SETTINGS_TYPE:
            _read_settings(model, name)
        elif content_type == RELS_TYPE or name.endswith(".rels"):
            read_relationships(model, name)
        elif content_type == PEOPLE_TYPE:
            root = package.xml(name).getroot()
            add_authors(
                model,
                name,
                (Slot(name, p, f"{{{W15_NS}}}author") for p in root.iter(f"{{{W15_NS}}}person")),
                "people",
            )
        elif content_type == COMMENTS_EXTENSIBLE_TYPE:
            root = package.xml(name).getroot()
            read_other_xml(model, name, root)
            date = f"{{{W16CEX_NS}}}dateUtc"
            add_timestamps(
                model,
                f"{short_name(name)}#dates",
                name,
                (Slot(name, e, date, removable=True) for e in root.iter() if e.get(date)),
                "comment dates",
            )
        elif package.is_xml(name):
            root = package.xml(name).getroot()
            read_other_xml(model, name, root)
            if is_wordprocessing(root):
                # Styles and numbering keep formatting revisions (w:rPrChange) too.
                _read_revisions(model, name, root)
        elif is_media(package, name):
            read_media(model, name, ocr)
        elif is_font(package, name):
            pass
        else:
            embedded += 1
    _warnings(model, embedded)
    return model


# --- stories -------------------------------------------------------------------------


def _read_story(model: DocxModel, part: str, story_kind: BlockKind) -> None:
    root = model.package.xml(part).getroot()
    # Keyed by the element itself: that keeps lxml's proxy alive, so it stays the same.
    tables: dict[etree._Element, _Table] = {}
    pages = pages_of(root) if part == model.main_part else {}
    for number, paragraph in enumerate(root.iter(w("p")), 1):
        base = f"{short_name(part)}#p{number}"
        kind, origin = _paragraph_context(paragraph, story_kind, part, number, tables)
        if paragraph in pages:
            origin = origin.model_copy(update={"about_page": pages[paragraph]})
        items = list(_paragraph_items(paragraph))
        has_deleted = any(deleted for _, _, deleted in items)
        current = [piece for piece, inserted, deleted in items if not deleted and _is_text(piece)]
        model.add(base, kind, [_slot(part, p) for p in current], origin)
        if has_deleted:
            previous = [
                piece for piece, inserted, deleted in items if not inserted and _is_text(piece)
            ]
            model.add(
                f"{base}:del", BlockKind.DELETED_TEXT, [_slot(part, p) for p in previous], origin
            )
        codes = [piece for piece, _, _ in items if _is_field(piece)]
        model.add(f"{base}:fld", BlockKind.FIELD_CODE, [_slot(part, p) for p in codes], origin)
        model.pictures.extend(
            PlacedPicture(part, relationship, width, origin, len(model.blocks), paragraph)
            for relationship, width in _pictures(paragraph)
        )

    _read_revisions(model, part, root)
    for number, element in enumerate(_attribute_holders(root), 1):
        for attribute in element.attrib:
            local = etree.QName(attribute).localname
            caption = element.tag in _CAPTIONS and attribute == w("val")
            if local in _ALT_TEXT_ATTRIBUTES or attribute in _ATTRIBUTE_BLOCKS or caption:
                kind = BlockKind.FIELD_CODE if attribute == w("instr") else BlockKind.ALT_TEXT
                model.add(
                    f"{short_name(part)}#a{number}.{local}",
                    kind,
                    [Slot(part, element, attribute)],
                    BlockOrigin(part=part),
                )


def _pictures(paragraph: etree._Element) -> Iterator[tuple[str, float | None]]:
    """The pictures of a paragraph (not of the text boxes in it) with their width."""
    stack = list(reversed(paragraph))
    while stack:
        element = stack.pop()
        # The copy for old programs shows the same picture again.
        if element.tag in (w("p"), f"{{{MC_NS}}}Fallback"):
            continue
        if element.tag == f"{{{A_NS}}}blip":
            embedded = element.get(f"{{{R_NS}}}embed") or element.get(f"{{{R_NS}}}link")
            if embedded:
                yield embedded, _drawing_width(element)
        elif element.tag == f"{{{V_NS}}}imagedata":
            embedded = element.get(f"{{{R_NS}}}id")
            if embedded:
                yield embedded, _shape_width(element)
        else:
            stack.extend(reversed(element))


def _drawing_width(blip: etree._Element) -> float | None:
    # Its own size, for one of several in a group; else that of the drawing.
    for holder, size in (
        (f"{{{PIC_NS}}}pic", f"{{{A_NS}}}ext"),
        (w("drawing"), f"{{{WP_NS}}}extent"),
    ):
        around = next(blip.iterancestors(holder), None)
        for element in around.iter(size) if around is not None else ():
            if re.fullmatch(r"[0-9]{1,10}", element.get("cx", "")):
                return int(element.get("cx", "")) / 12700
    return None


def _shape_width(image: etree._Element) -> float | None:
    parent = image.getparent()
    style = parent.get("style", "") if parent is not None else ""
    match = re.search(r"(?:^|;)\s*width:\s*([0-9]{1,5}(?:\.[0-9]{1,6})?)(pt|in|cm|px)", style)
    return float(match[1]) * _POINTS[match[2]] if match else None


_POINTS = {"pt": 1.0, "in": 72.0, "cm": 28.35, "px": 0.75}


def is_wordprocessing(root: etree._Element) -> bool:
    """A WordprocessingML part (document, styles, numbering, settings …)."""
    return etree.QName(root).namespace == W_NS


def _read_revisions(model: DocxModel, part: str, root: etree._Element) -> None:
    """Who made a part's revisions and comments, and when."""
    add_authors(
        model,
        part,
        (Slot(part, e, w("author")) for e in root.iter() if e.get(w("author")) is not None),
        "revision or comment author",
    )
    _read_timestamps(model, part, root)


def _read_timestamps(model: DocxModel, part: str, root: etree._Element) -> None:
    """When revisions and comments were made (TIMESTAMP), and the dates date pickers
    store (OTHER_TEXT: they are the document's content)."""
    short = short_name(part)
    add_timestamps(
        model,
        f"{short}#dates",
        part,
        (
            Slot(part, e, attribute, removable=True)
            for e in root.iter()
            for attribute in _REVISION_DATES
            if e.get(attribute) is not None
        ),
        "revision and comment dates",
    )
    add_timestamps(
        model,
        f"{short}#datepickers",
        part,
        (
            Slot(part, e, w("fullDate"), removable=True)
            for e in root.iter(w("date"))
            if e.get(w("fullDate")) is not None
        ),
        "date picker values",
        # Content, not the file's own date: counted among the dates without a label
        # when nothing marks it (a picker that shows "13 марта" holds the year too).
        BlockKind.OTHER_TEXT,
    )


# Word writes a revision's local time, and Microsoft 365 its UTC time too.
_REVISION_DATES = (w("date"), f"{{{W16DU_NS}}}dateUtc")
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


def _slot(part: str, element: etree._Element) -> Slot | SlotSlice | str:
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
    tables: dict[etree._Element, _Table],
) -> tuple[BlockKind, BlockOrigin]:
    for ancestor in paragraph.iterancestors():
        if ancestor.tag == w("txbxContent"):
            return BlockKind.TEXT_BOX, BlockOrigin(part=part, paragraph=number)
        if ancestor.tag == w("tc"):
            element = next(ancestor.iterancestors(w("tbl")), None)
            if element is None:
                break
            table = tables.get(element)
            if table is None:
                table = tables[element] = _Table(
                    f"{short_name(part)}#t{len(tables) + 1}", _places(element)
                )
            place = table.places.get(ancestor)
            if place is None:
                break
            return BlockKind.TABLE_CELL, BlockOrigin(
                part=part,
                paragraph=number,
                table=table.id,
                row=place.row,
                column=place.column,
                row_span=place.rows if place.rows > 1 else None,
                column_span=place.columns if place.columns > 1 else None,
            )
    return story_kind, BlockOrigin(part=part, paragraph=number)


@dataclass
class _Place:
    """Where a cell stands in its table's grid, and how much of it a merged cell takes."""

    row: int
    column: int
    rows: int = 1
    columns: int = 1


@dataclass
class _Table:
    id: str
    places: dict[etree._Element, _Place]


# What may stand between a table and its rows, or a row and its cells.
_WRAPPERS = frozenset({w("sdt"), w("sdtContent"), w("customXml")})
_MAX_COLUMNS = 63  # Word's own limit


def _inside(parent: etree._Element, tag: str) -> Iterator[etree._Element]:
    """The parent's elements of this tag, through content controls and custom XML."""
    for child in parent:
        if child.tag == tag:
            yield child
        elif child.tag in _WRAPPERS:
            yield from _inside(child, tag)


def _places(table: etree._Element) -> dict[etree._Element, _Place]:
    places: dict[etree._Element, _Place] = {}
    merging: dict[int, _Place] = {}  # column -> the cell merged downwards there
    for number, row in enumerate(_inside(table, w("tr")), 1):
        column = 1 + _columns(row.find(f"{w('trPr')}/{w('gridBefore')}"), 0)
        for cell in _inside(row, w("tc")):
            columns = _columns(cell.find(f"{w('tcPr')}/{w('gridSpan')}"), 1)
            places[cell] = place = _Place(number, column, columns=columns)
            merge = cell.find(f"{w('tcPr')}/{w('vMerge')}")
            above = merging.get(column)
            if merge is None:
                merging.pop(column, None)
            elif merge.get(w("val")) == "restart":
                merging[column] = place
            elif above is not None and above.row + above.rows == number:
                above.rows += 1
            column += columns
    return places


def _columns(element: etree._Element | None, default: int) -> int:
    value = element.get(w("val"), "") if element is not None else ""
    if not re.fullmatch(r"[0-9]{1,4}", value):
        return default
    return min(max(int(value), default), _MAX_COLUMNS)


# --- other parts ---------------------------------------------------------------------


def _read_settings(model: DocxModel, part: str) -> None:
    """Document variables and mail-merge settings keep their data in w:val attributes."""
    root = model.package.xml(part).getroot()
    holders = [*root.iter(w("docVar"))]
    for merge in root.iter(w("mailMerge")):
        holders.extend(e for e in merge.iter() if e is not merge)
    for number, element in enumerate(holders, 1):
        if element.get(w("val")):
            model.add(
                f"settings#{number}",
                BlockKind.OTHER_TEXT,
                [Slot(part, element, w("val"))],
                BlockOrigin(part=part),
            )


def _warnings(model: DocxModel, embedded: int) -> None:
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
    model.warnings.extend(media_warnings(model))
    if embedded:
        add(embedded_warning(embedded))
    if model.thumbnails:
        add(thumbnail_warning("docx", "document"))
    add(
        ProcessingWarning(
            code="docx_identity_removed",
            message="Author, last modified by, company and manager are removed from the "
            "document properties on export.",
        )
    )


# --- parser --------------------------------------------------------------------------


class DocxParser:
    """``ocr`` gives the OCR engine for images, or None (images are then not inspected)."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def parse(self, source: SourceFile) -> ParseResult:
        model = read_docx(source.data, self._ocr)
        return ParseResult(to_document(source, model, DocumentFormat.DOCX), list(model.warnings))

    def surfaces(self, source: SourceFile) -> list[str]:
        _check_opens(source.data)
        model = read_docx(source.data, self._ocr)
        return [
            *(b.text for b in model.blocks),
            *(b.block.text for b in model.image_blocks.values()),
            *all_xml_text(model.package),
        ]


def _check_opens(data: bytes) -> None:
    """The exported file must open as a Word document (python-docx)."""
    import io

    import docx

    try:
        docx.Document(io.BytesIO(data))
    except Exception as error:  # any failure means a broken output
        raise DocumentError("the output does not open as a Word document") from error
