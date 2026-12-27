"""XLSX (SpreadsheetML), read at the XML level.

openpyxl drops what it does not understand when it saves (shapes, threaded comments,
some extensions) and re-serializes every part, so the workbook is read and patched with
:mod:`ooxml.package` and lxml (Phase 2, decision 2). openpyxl only checks that an
exported file opens.

What becomes a block (all of them are analyzed and can be anonymized):

* every cell with a value on every sheet, hidden ones included: shared strings (with
  rich text and phonetic runs), inline strings, numbers (an IIN is often stored as a
  number), dates (a number in a date format, or an ISO date of type ``d``, is read as
  ``1998-03-13``, the way the sheet shows it; an edited one is written back as text),
  and cached results of formulas (``=A1`` keeps a copy of A1). Cells are table cells
  with sheet, row and column, for column hints. Formulas saved without a result are
  counted in a warning;
* text literals in formulas: cell formulas, defined names, data validation lists,
  conditional formats, table formulas. Only the inside of ``"..."`` literals is a
  block, so a replacement can never change a reference or a function;
* comments and threaded comments (their authors are removed on export instead);
* page headers and footers, without their formatting codes;
* hyperlink display text and tooltips, external link targets, data validation prompts,
  filter values, table column names, text in number formats;
* text in shapes, charts (titles, cached series values; a cache in a date format is
  read as dates, and an edited point is removed) and alt text;
* pivot caches (copies of cell data, their dates included), connections, cached values
  of external links;
* document properties as in DOCX, the file's own dates (created, saved, printed,
  threaded comments' dates) as ``timestamp`` blocks, and any text node of any other
  XML part.

Sheet names, defined names and table names are blocks too, but they are identifiers
that formulas refer to: a replacement in one refuses the export (renaming them is not
in Phase 2). So do the dates of a pivot cache (``<d v="1998-03-13T00:00:00"/>``,
``minDate``): they must stay dates for Excel to open the file.

Images: PNG and JPEG parts are read with OCR (ADR 0019). Not inspected: other image
formats; embedded objects, macros and shared-workbook
revision logs, which are blocking warnings (decision 5).
"""

from __future__ import annotations

import io
import re
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field

from lxml import etree

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import BlockKind, BlockOrigin, DocumentFormat
from engine.ocr.base import OcrSource
from engine.parsers.base import DocumentError, ParseResult, SourceFile
from engine.parsers.ooxml.model import (
    APP_TYPE,
    CORE_TYPE,
    CUSTOM_TYPE,
    DRAWING_TYPES,
    RELS_TYPE,
    X_NS,
    OoxmlModel,
    Slot,
    SlotSlice,
    Syntax,
    add_authors,
    add_timestamps,
    all_xml_text,
    embedded_warning,
    find_thumbnails,
    is_date_code,
    is_font,
    is_media,
    is_vml,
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

__all__ = [
    "XlsxModel",
    "XlsxParser",
    "formula_literals",
    "header_footer_text",
    "read_xlsx",
]

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
TC_NS = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
STRICT_NS = "http://purl.oclc.org/ooxml/spreadsheetml/main"


def x(tag: str) -> str:
    return f"{{{X_NS}}}{tag}"


_SML = "application/vnd.openxmlformats-officedocument.spreadsheetml"
WORKBOOK_TYPES = frozenset(
    {
        f"{_SML}.sheet.main+xml",
        f"{_SML}.template.main+xml",
        "application/vnd.ms-excel.sheet.macroEnabled.main+xml",
        "application/vnd.ms-excel.template.macroEnabled.main+xml",
    }
)
SHEET_TYPES = frozenset(
    {f"{_SML}.worksheet+xml", f"{_SML}.chartsheet+xml", f"{_SML}.dialogsheet+xml"}
)
SHARED_STRINGS_TYPE = f"{_SML}.sharedStrings+xml"
STYLES_TYPE = f"{_SML}.styles+xml"
COMMENTS_TYPE = f"{_SML}.comments+xml"
THREADED_COMMENTS_TYPE = "application/vnd.ms-excel.threadedcomments+xml"
PERSONS_TYPE = "application/vnd.ms-excel.person+xml"
TABLE_TYPE = f"{_SML}.table+xml"
PIVOT_TYPES = frozenset(
    {
        f"{_SML}.pivotCacheDefinition+xml",
        f"{_SML}.pivotCacheRecords+xml",
        f"{_SML}.pivotTable+xml",
    }
)
CONNECTIONS_TYPE = f"{_SML}.connections+xml"
EXTERNAL_LINK_TYPE = f"{_SML}.externalLink+xml"
CALC_CHAIN_TYPE = f"{_SML}.calcChain+xml"
REVISION_TYPES = frozenset(
    {f"{_SML}.revisionHeaders+xml", f"{_SML}.revisionLog+xml", f"{_SML}.userNames+xml"}
)
PRINTER_SETTINGS_TYPE = f"{_SML}.printerSettings"
SHEET_DRAWING_TYPE = "application/vnd.openxmlformats-officedocument.drawing+xml"

_HEADER_FOOTER = {
    "oddHeader": BlockKind.HEADER,
    "evenHeader": BlockKind.HEADER,
    "firstHeader": BlockKind.HEADER,
    "oddFooter": BlockKind.FOOTER,
    "evenFooter": BlockKind.FOOTER,
    "firstFooter": BlockKind.FOOTER,
}
_FORMULAS = frozenset(
    {"f", "formula", "formula1", "formula2", "calculatedColumnFormula", "totalsRowFormula"}
)
_REFERENCES = frozenset({"sqref", "ref"})  # cell ranges in text nodes (x14 extensions)
# Attributes that hold text, by element local name.
_TEXT_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "hyperlink": ("display", "tooltip"),
    "dataValidation": ("prompt", "promptTitle", "error", "errorTitle"),
    "filter": ("val",),
    "customFilter": ("val",),
    "tableColumn": ("name", "totalsRowLabel"),
    "scenario": ("name", "comment", "user"),
    "inputCells": ("val",),
    # connections.xml
    "connection": ("name", "description", "odcFile", "sourceFile"),
    "dbPr": ("connection", "command"),
    "webPr": ("url", "post", "editPage"),
    "textPr": ("sourceFile",),
}
_PIVOT_ATTRIBUTES = ("n", "caption", "name")
# Dates of a pivot cache: items, the range of a date field, date grouping.
_PIVOT_DATES: dict[str, tuple[str, ...]] = {
    "d": ("v",),
    "sharedItems": ("minDate", "maxDate"),
    "rangePr": ("startDate", "endDate"),
}
# What a block outside the cells is, for the reviewer (BlockOrigin.field).
_FIELD_NAMES = {
    "oddHeader": "header",
    "evenHeader": "header (even pages)",
    "firstHeader": "header (first page)",
    "oddFooter": "footer",
    "evenFooter": "footer (even pages)",
    "firstFooter": "footer (first page)",
    "f": "formula",
    "formula": "conditional format",
    "formula1": "data validation",
    "formula2": "data validation",
    "dataValidation": "data validation",
    "calculatedColumnFormula": "table formula",
    "totalsRowFormula": "table formula",
    "tableColumn": "table column",
    "filter": "filter",
    "customFilter": "filter",
}
_PIVOT_SKIPPED = frozenset({"cacheSource", "worksheetSource", "pivotTableStyleInfo"})
_REF = re.compile(r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})")
_NUMBER_FORMAT_LITERAL = re.compile(r'"([^"]*)"')
# Cell types whose <v> holds a number or a date: anonymizing one makes it text.
_VALUE_TYPES = frozenset({"n", "d"})
# Comment authors of the form "tc={id}" link a legacy comment to its threaded comment.
THREADED_AUTHOR_PREFIX = "tc="


@dataclass(frozen=True, slots=True)
class SharedCell:
    block_id: str
    cell: etree._Element = field(repr=False)
    part: str


@dataclass
class XlsxModel(OoxmlModel):
    workbook_part: str = ""
    shared_strings_part: str | None = None
    shared_strings: list[etree._Element] = field(default_factory=list, repr=False)
    # Shared string index -> the cells that show it.
    shared_cells: dict[int, list[SharedCell]] = field(default_factory=dict)
    # Slot of a number or date cell's <v> -> (cell, has a formula).
    value_cells: dict[int, tuple[etree._Element, bool]] = field(default_factory=dict)
    formula_slots: set[int] = field(default_factory=set)
    # Slot of a formula cell's cached result -> the cell, whatever the result's type.
    formula_cells: dict[int, etree._Element] = field(default_factory=dict)
    # Formula cells saved without a result (written by a program, not by Excel).
    uncalculated: int = 0
    # The workbook's dates count days from 1904-01-01 (old Mac Excel), not from 1900.
    date1904: bool = False
    # Block id -> what the identifier is ("a sheet name").
    identifiers: dict[str, str] = field(default_factory=dict)
    sheet_names: dict[str, str] = field(default_factory=dict, repr=False)  # part -> name
    # Block id -> its cell, for how it looks.
    cells: dict[str, etree._Element] = field(default_factory=dict, repr=False)

    def shared_block_ids(self) -> set[str]:
        return {cell.block_id for cells in self.shared_cells.values() for cell in cells}


@dataclass
class _Counts:
    embedded: int = 0
    printer_settings: int = 0
    revisions: int = 0
    pivots: int = 0
    external_links: int = 0
    hidden_sheets: int = 0
    hidden_rows: bool = False
    comments: int = 0


def read_xlsx(data: bytes, ocr: OcrSource | None = None) -> XlsxModel:
    package = OoxmlPackage.open(data)
    model = XlsxModel(package)
    workbooks = [n for n in package.names if package.content_type(n) in WORKBOOK_TYPES]
    if len(workbooks) != 1:
        raise DocumentError("not an Excel workbook (no single workbook part)")
    model.workbook_part = workbooks[0]
    root = package.xml(model.workbook_part).getroot()
    if root.tag == f"{{{STRICT_NS}}}workbook":
        raise DocumentError("Strict Open XML workbooks are not supported")
    if root.tag != x("workbook"):
        raise DocumentError("unknown workbook format")

    properties = root.find(x("workbookPr"))
    model.date1904 = properties is not None and properties.get("date1904") in ("1", "true")
    counts = _Counts()
    sheets = _sheets(model, root, counts)
    owners = _owners(package, sheets)
    _read_shared_strings(model)
    date_styles = _date_styles(package)
    model.thumbnails = find_thumbnails(package)

    for name in package.names:
        content_type = package.content_type(name)
        if name in model.thumbnails:
            pass  # removed on export
        elif name == model.workbook_part:
            _read_workbook(model, name)
        elif content_type in SHEET_TYPES:
            _read_sheet(model, name, sheets.get(name), date_styles, counts)
        elif content_type in (SHARED_STRINGS_TYPE, CALC_CHAIN_TYPE):
            pass  # strings are read through their cells
        elif content_type == PERSONS_TYPE:
            _read_persons(model, name)
        elif content_type == COMMENTS_TYPE:
            counts.comments += _read_comments(model, name, owners.get(name))
        elif content_type == THREADED_COMMENTS_TYPE:
            counts.comments += _read_threaded_comments(model, name, owners.get(name))
        elif content_type == TABLE_TYPE:
            _read_table(model, name, owners.get(name))
        elif content_type in PIVOT_TYPES:
            counts.pivots += 1
            _read_pivot(model, name)
        elif content_type == CONNECTIONS_TYPE:
            _read_attributes(model, name, owners.get(name))
        elif content_type == STYLES_TYPE:
            _read_number_formats(model, name)
        elif content_type == SHEET_DRAWING_TYPE:
            read_drawing(model, name, BlockKind.TEXT_BOX, model.date1904)
        elif content_type in DRAWING_TYPES:
            read_drawing(model, name, date1904=model.date1904)
        elif content_type in REVISION_TYPES:
            counts.revisions += 1
        elif content_type == CORE_TYPE:
            read_core(model, name)
        elif content_type == APP_TYPE:
            read_app(model, name)
        elif content_type == CUSTOM_TYPE:
            read_custom(model, name)
        elif content_type == RELS_TYPE or name.endswith(".rels"):
            read_relationships(model, name)
        elif is_vml(package, name):
            try:
                read_other_xml(model, name)
            except DocumentError:  # legacy VML that is not well-formed XML
                counts.embedded += 1
        elif content_type == EXTERNAL_LINK_TYPE:
            counts.external_links += 1
            read_other_xml(model, name)
        elif package.is_xml(name):
            read_other_xml(model, name, date1904=model.date1904)
        elif content_type == PRINTER_SETTINGS_TYPE:
            counts.printer_settings += 1
        elif is_media(package, name):
            read_media(model, name, ocr)
        elif is_font(package, name):
            pass
        else:
            counts.embedded += 1
    _read_unused_strings(model)
    _warnings(model, counts)
    return model


# --- workbook ------------------------------------------------------------------------


def _sheets(model: XlsxModel, root: etree._Element, counts: _Counts) -> dict[str, str]:
    """Sheet part -> sheet name; sheet names become identifier blocks."""
    targets = {r.id: r.target for r in model.package.relationships(model.workbook_part)}
    result: dict[str, str] = {}
    for number, sheet in enumerate(root.iter(x("sheet")), 1):
        name = sheet.get("name", "")
        part = targets.get(sheet.get(f"{{{R_NS}}}id", ""))
        if part is not None:
            result[part] = name
        hidden = sheet.get("state") in ("hidden", "veryHidden")
        counts.hidden_sheets += hidden
        block_id = f"workbook#sheet{number}"
        if model.add(
            block_id,
            BlockKind.METADATA,
            [Slot(model.workbook_part, sheet, "name")],
            BlockOrigin(
                part=model.workbook_part,
                sheet=name,
                field="hidden sheet name" if hidden else "sheet name",
            ),
        ):
            model.identifiers[block_id] = "a sheet name"
    model.sheet_names = result
    return result


def _owners(package: OoxmlPackage, sheets: dict[str, str]) -> dict[str, str]:
    """Part -> name of the sheet it belongs to (comments, tables, drawings)."""
    owners: dict[str, str] = {}
    for part, name in sheets.items():
        for relationship in package.relationships(part):
            if not relationship.external:
                owners.setdefault(relationship.target, name)
    return owners


def _read_workbook(model: XlsxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    add_authors(
        model,
        part,
        (Slot(part, e, "userName") for e in root.iter(x("fileSharing")) if e.get("userName")),
        "shared workbook user",
    )
    for number, defined in enumerate(root.iter(x("definedName")), 1):
        name = defined.get("name", "")
        block_id = f"workbook#name{number}"
        if not name.startswith("_xlnm.") and model.add(
            block_id,
            BlockKind.METADATA,
            [Slot(part, defined, "name")],
            BlockOrigin(part=part, field="defined name"),
        ):
            model.identifiers[block_id] = "a defined name"
        _add_formula(
            model,
            f"{block_id}:f",
            Slot(part, defined),
            BlockOrigin(part=part, field="defined name"),
        )


# --- cells ---------------------------------------------------------------------------


def _read_shared_strings(model: XlsxModel) -> None:
    package = model.package
    parts = [n for n in package.names if package.content_type(n) == SHARED_STRINGS_TYPE]
    if not parts:
        return
    model.shared_strings_part = parts[0]
    model.shared_strings = list(package.xml(parts[0]).getroot().iterchildren(x("si")))


def _read_unused_strings(model: XlsxModel) -> None:
    """Shared strings no cell shows are still in the file."""
    part = model.shared_strings_part
    if part is None:
        return
    for index, item in enumerate(model.shared_strings):
        if index not in model.shared_cells:
            model.add(
                f"sharedStrings#si{index}",
                BlockKind.OTHER_TEXT,
                _rich_pieces(part, item),
                BlockOrigin(part=part),
            )


def _rich_pieces(part: str, element: etree._Element) -> list[Slot | SlotSlice | str]:
    """Text of a string item (<si>, <is>, comment <text>): runs, then phonetic runs."""
    pieces: list[Slot | SlotSlice | str] = []
    for text in element.iter(x("t")):
        parent = text.getparent()
        if parent is not None and parent.tag == x("rPh"):
            pieces.append("\n")
        pieces.append(Slot(part, text))
    return pieces


def _cell_position(reference: str | None, row: int, previous_column: int) -> tuple[int, int]:
    if reference is None:
        return row, previous_column + 1
    match = _REF.fullmatch(reference.upper())
    if match is None:
        raise DocumentError("the workbook has a cell with an invalid reference")
    column = 0
    for letter in match.group(1):
        column = column * 26 + ord(letter) - ord("A") + 1
    return int(match.group(2)), column


def _read_sheet(
    model: XlsxModel,
    part: str,
    sheet: str | None,
    date_styles: frozenset[int],
    counts: _Counts,
) -> None:
    root = model.package.xml(part).getroot()
    short = short_name(part).removeprefix("worksheets/")
    data = root.find(x("sheetData"))
    if data is not None:
        _read_cells(model, part, short, sheet, data, date_styles, _merged(root))
    counts.hidden_rows |= any(
        element.get("hidden") in ("1", "true") for element in root.iter(x("row"), x("col"))
    )
    _read_extras(
        model,
        part,
        short,
        sheet,
        (node for child in root if child is not data for node in child.iter()),
    )


def _merged(root: etree._Element) -> dict[tuple[int, int], tuple[int, int]]:
    """First cell of a merged range (row, column) -> rows and columns it takes."""
    result: dict[tuple[int, int], tuple[int, int]] = {}
    for element in root.iterfind(f"{x('mergeCells')}/{x('mergeCell')}"):
        ends = [_REF.fullmatch(end) for end in element.get("ref", "").upper().split(":")]
        if len(ends) != 2 or None in ends:
            continue  # only how the review draws it depends on this
        (top, left), (bottom, right) = (_cell_position(m[0], 0, 0) for m in ends if m)
        if bottom >= top and right >= left:
            result[top, left] = (bottom - top + 1, right - left + 1)
    return result


def _read_cells(
    model: XlsxModel,
    part: str,
    short: str,
    sheet: str | None,
    data: etree._Element,
    date_styles: frozenset[int],
    merged: dict[tuple[int, int], tuple[int, int]],
) -> None:
    row_number = 0
    for row in data.iterchildren(x("row")):
        row_number = _int(row.get("r"), row_number + 1)
        column = 0
        for cell in row.iterchildren(x("c")):
            row_number, column = _cell_position(cell.get("r"), row_number, column)
            reference = _column_letters(column) + str(row_number)
            rows, columns = merged.get((row_number, column), (1, 1))
            origin = BlockOrigin(
                part=part,
                sheet=sheet,
                cell=reference,
                row=row_number,
                column=column,
                row_span=rows if rows > 1 else None,
                column_span=columns if columns > 1 else None,
            )
            block_id = f"{short}!{reference}"
            model.cells[block_id] = cell
            formula = cell.find(x("f"))
            cell_type = cell.get("t", "n")
            value = cell.find(x("v"))
            if cell_type == "s":
                _add_shared_cell(model, part, block_id, cell, value, origin)
            elif cell_type == "inlineStr":
                inline = cell.find(x("is"))
                if inline is not None:
                    model.add(block_id, BlockKind.TABLE_CELL, _rich_pieces(part, inline), origin)
            elif value is not None and cell_type in (*_VALUE_TYPES, "str"):
                slot = Slot(part, value)
                if cell_type == "n" and _int(cell.get("s"), 0) in date_styles:
                    # Shown as a date: read as one, so a date of birth can be found.
                    slot = Slot(part, value, syntax=Syntax.DATE_SERIAL, date1904=model.date1904)
                elif cell_type == "d":
                    slot = Slot(part, value, syntax=Syntax.ISO_DATE)
                block = model.add(block_id, BlockKind.TABLE_CELL, [slot], origin)
                if block is not None and cell_type in _VALUE_TYPES:
                    model.value_cells[block.segments[0].slot] = (cell, formula is not None)
                if block is not None and formula is not None:
                    model.formula_cells[block.segments[0].slot] = cell
            # An empty text result is a result (t="str"); no value at all is none.
            empty = value is None or not (value.text or "").strip()
            if formula is not None and empty and (value is None or cell_type != "str"):
                model.uncalculated += 1
            if formula is not None:
                _add_formula(
                    model,
                    f"{block_id}:f",
                    Slot(part, formula),
                    origin.model_copy(update={"field": "formula"}),
                )


def _add_shared_cell(
    model: XlsxModel,
    part: str,
    block_id: str,
    cell: etree._Element,
    value: etree._Element | None,
    origin: BlockOrigin,
) -> None:
    index = _int(value.text if value is not None else None, -1)
    if not 0 <= index < len(model.shared_strings) or model.shared_strings_part is None:
        raise DocumentError("the workbook has a cell that refers to a missing shared string")
    pieces = _rich_pieces(model.shared_strings_part, model.shared_strings[index])
    if model.add(block_id, BlockKind.TABLE_CELL, pieces, origin):
        model.shared_cells.setdefault(index, []).append(SharedCell(block_id, cell, part))


def _add_formula(model: XlsxModel, block_id: str, slot: Slot, origin: BlockOrigin) -> None:
    """A block of the formula's text literals, joined by line breaks."""
    slot = Slot(slot.part, slot.element, slot.attribute, Syntax.FORMULA)
    pieces: list[Slot | SlotSlice | str] = []
    for start, end in formula_literals(slot.get()):
        if pieces:
            pieces.append("\n")
        pieces.append(SlotSlice(slot, start, end))
    block = model.add(block_id, BlockKind.FIELD_CODE, pieces, origin)
    if block is not None:
        model.formula_slots.add(block.segments[0].slot)


def formula_literals(formula: str) -> list[tuple[int, int]]:
    """Inner ranges of the ``"..."`` text literals of a formula.

    Quoted sheet names (``'My sheet'!A1``) and structured references
    (``Table1[[#This Row],[Name]]``) are skipped; ``""`` inside a literal is an escaped
    quote and stays part of it.
    """
    literals: list[tuple[int, int]] = []
    index, length, depth = 0, len(formula), 0
    while index < length:
        char = formula[index]
        if char == "'" and depth:  # escapes the next character in a structured ref
            index += 2
            continue
        if char in "'\"" and not depth:
            end = index + 1
            while end < length:
                if formula[end] == char:
                    if end + 1 < length and formula[end + 1] == char:
                        end += 2
                        continue
                    break
                end += 1
            if char == '"' and end > index + 1:
                literals.append((index + 1, min(end, length)))
            index = end + 1
            continue
        if char == "[":
            depth += 1
        elif char == "]" and depth:
            depth -= 1
        index += 1
    return literals


def header_footer_text(value: str) -> list[tuple[int, int]]:
    """Ranges of plain text in a page header or footer, between formatting codes.

    Codes: ``&L &C &R`` (sections), ``&P &N &D &T &F &A &Z &G`` (fields), ``&B &I &U
    &E &S &X &Y`` (styles), ``&"Font,Style"``, ``&12`` (size), ``&KRRGGBB`` (colour),
    ``&&`` (an ampersand).
    """
    ranges: list[tuple[int, int]] = []
    index = start = 0
    length = len(value)
    while index < length:
        if value[index] != "&":
            index += 1
            continue
        if index > start:
            ranges.append((start, index))
        end = index + 1
        if end < length:
            code = value[end]
            if code == '"':
                close = value.find('"', end + 1)
                end = length if close < 0 else close + 1
            elif code.isdigit():
                while end < length and value[end].isdigit():
                    end += 1
            elif code in "Kk":
                end = min(length, end + 7)
            else:
                end += 1
        index = start = end
    if start < length:
        ranges.append((start, length))
    return ranges


# --- the rest of a sheet, and other parts ---------------------------------------------


def _read_extras(
    model: XlsxModel,
    part: str,
    short: str,
    sheet: str | None,
    nodes: Iterable[etree._Element],
) -> None:
    number = 0
    for node in nodes:
        if not isinstance(node.tag, str):
            continue
        local = etree.QName(node).localname
        number += 1
        field_name = _FIELD_NAMES.get(local, local)
        origin = BlockOrigin(part=part, sheet=sheet, cell=_cell_of(node), field=field_name)
        if local in _HEADER_FOOTER:
            slot = Slot(part, node, syntax=Syntax.HEADER_FOOTER)
            pieces: list[Slot | SlotSlice | str] = []
            for start, end in header_footer_text(slot.get()):
                if pieces:
                    pieces.append("\n")
                pieces.append(SlotSlice(slot, start, end))
            model.add(f"{short}#{local}", _HEADER_FOOTER[local], pieces, origin)
            continue
        if local in _FORMULAS:
            _add_formula(model, f"{short}#{local}{number}", Slot(part, node), origin)
            continue
        _add_attributes(model, part, f"{short}#{local}{number}", node, local, origin)
        if local not in _REFERENCES and (node.text or "").strip():
            model.add(f"{short}#x{number}", BlockKind.OTHER_TEXT, [Slot(part, node)], origin)


def _cell_of(node: etree._Element) -> str | None:
    reference = node.get("ref")
    return reference if reference and _REF.fullmatch(reference.upper()) else None


def _add_attributes(
    model: XlsxModel,
    part: str,
    base: str,
    node: etree._Element,
    local: str,
    origin: BlockOrigin,
) -> None:
    kind = BlockKind.HYPERLINK if local == "hyperlink" else BlockKind.OTHER_TEXT
    for attribute in _TEXT_ATTRIBUTES.get(local, ()):
        model.add(f"{base}.{attribute}", kind, [Slot(part, node, attribute)], origin)


def _read_attributes(model: XlsxModel, part: str, sheet: str | None) -> None:
    root = model.package.xml(part).getroot()
    short = short_name(part)
    for number, node in enumerate(root.iter(), 1):
        if isinstance(node.tag, str):
            local = etree.QName(node).localname
            origin = BlockOrigin(part=part, sheet=sheet, field="connection")
            _add_attributes(model, part, f"{short}#{local}{number}", node, local, origin)


def _read_comments(model: XlsxModel, part: str, sheet: str | None) -> int:
    root = model.package.xml(part).getroot()
    short = short_name(part)
    add_authors(
        model,
        part,
        (
            Slot(part, author)
            for author in root.iter(x("author"))
            if not (author.text or "").startswith(THREADED_AUTHOR_PREFIX)
        ),
        "comment author",
    )
    count = 0
    for number, comment in enumerate(root.iter(x("comment")), 1):
        text = comment.find(x("text"))
        if text is None:
            continue
        reference = comment.get("ref", "").upper()
        origin = _comment_origin(part, sheet, reference, "comment")
        if model.add(f"{short}#c{number}", BlockKind.COMMENT, _rich_pieces(part, text), origin):
            count += 1
    return count


def _read_threaded_comments(model: XlsxModel, part: str, sheet: str | None) -> int:
    root = model.package.xml(part).getroot()
    short = short_name(part)
    count = 0
    for number, comment in enumerate(root.iter(f"{{{TC_NS}}}threadedComment"), 1):
        text = comment.find(f"{{{TC_NS}}}text")
        if text is None:
            continue
        origin = _comment_origin(part, sheet, comment.get("ref", "").upper(), "threaded comment")
        if model.add(f"{short}#c{number}", BlockKind.COMMENT, [Slot(part, text)], origin):
            count += 1
    add_timestamps(
        model,
        f"{short}#dates",
        part,
        (
            Slot(part, c, "dT", removable=True)
            for c in root.iter(f"{{{TC_NS}}}threadedComment")
            if c.get("dT")
        ),
        "threaded comment dates",
    )
    return count


def _comment_origin(part: str, sheet: str | None, reference: str, what: str) -> BlockOrigin:
    match = _REF.fullmatch(reference)
    if match is None:
        return BlockOrigin(part=part, sheet=sheet, field=what)
    row, column = _cell_position(reference, 0, 0)
    return BlockOrigin(part=part, sheet=sheet, cell=reference, row=row, column=column, field=what)


def _read_persons(model: XlsxModel, part: str) -> None:
    """Threaded-comment authors: display names, and account ids (often an e-mail)."""
    root = model.package.xml(part).getroot()
    people = [p for p in root if isinstance(p.tag, str)]
    add_authors(model, part, (Slot(part, p, "displayName") for p in people), "person")
    for number, person in enumerate(people, 1):
        model.add(
            f"{short_name(part)}#user{number}",
            BlockKind.OTHER_TEXT,
            [Slot(part, person, "userId")],
            BlockOrigin(part=part, field="person account"),
        )


def _read_table(model: XlsxModel, part: str, sheet: str | None) -> None:
    root = model.package.xml(part).getroot()
    short = short_name(part)
    for attribute in ("name", "displayName"):
        block_id = f"{short}#{attribute}"
        if model.add(
            block_id,
            BlockKind.METADATA,
            [Slot(part, root, attribute)],
            BlockOrigin(part=part, sheet=sheet, field="table name"),
        ):
            model.identifiers[block_id] = "a table name"
    _read_extras(model, part, short, sheet, root.iter())


def _read_pivot(model: XlsxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    short = short_name(part)
    for number, node in enumerate(root.iter(), 1):
        if not isinstance(node.tag, str):
            continue
        local = etree.QName(node).localname
        if local in _PIVOT_SKIPPED:
            continue
        attributes = ("v",) if local == "s" else _PIVOT_ATTRIBUTES
        for attribute in attributes:
            model.add(
                f"{short}#{local}{number}.{attribute}",
                BlockKind.OTHER_TEXT,
                [Slot(part, node, attribute)],
                BlockOrigin(part=part, field="pivot cache"),
            )
        for attribute in _PIVOT_DATES.get(local, ()):
            block_id = f"{short}#{local}{number}.{attribute}"
            if model.add(
                block_id,
                BlockKind.OTHER_TEXT,
                [Slot(part, node, attribute)],
                BlockOrigin(part=part, field="pivot cache"),
            ):
                model.identifiers[block_id] = "a pivot table's cached date"


def _read_number_formats(model: XlsxModel, part: str) -> None:
    root = model.package.xml(part).getroot()
    for number, element in enumerate(root.iter(x("numFmt")), 1):
        slot = Slot(part, element, "formatCode", Syntax.NUMBER_FORMAT)
        pieces: list[Slot | SlotSlice | str] = []
        for match in _NUMBER_FORMAT_LITERAL.finditer(slot.get()):
            if match.end(1) > match.start(1):
                if pieces:
                    pieces.append("\n")
                pieces.append(SlotSlice(slot, match.start(1), match.end(1)))
        model.add(f"styles#numFmt{number}", BlockKind.OTHER_TEXT, pieces, BlockOrigin(part=part))


def _date_styles(package: OoxmlPackage) -> frozenset[int]:
    """Indices of cell styles that show numbers as dates."""
    from openpyxl.styles.numbers import BUILTIN_FORMATS

    parts = [n for n in package.names if package.content_type(n) == STYLES_TYPE]
    if not parts:
        return frozenset()
    root = package.xml(parts[0]).getroot()
    custom = {_int(f.get("numFmtId"), -1): f.get("formatCode", "") for f in root.iter(x("numFmt"))}
    xfs = root.find(x("cellXfs"))
    if xfs is None:
        return frozenset()
    dates = set()
    for index, xf in enumerate(xfs.iterchildren(x("xf"))):
        format_id = _int(xf.get("numFmtId"), 0)
        code = custom.get(format_id) or BUILTIN_FORMATS.get(format_id, "")
        if code and is_date_code(code):
            dates.add(index)
    return frozenset(dates)


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _column_letters(column: int) -> str:
    letters = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


# --- warnings ------------------------------------------------------------------------


def _warnings(model: XlsxModel, counts: _Counts) -> None:
    add = model.warnings.append
    if counts.hidden_sheets:
        add(
            ProcessingWarning(
                code="xlsx_hidden_sheets",
                count=counts.hidden_sheets,
                message=f"{counts.hidden_sheets} hidden sheet(s) are analyzed and anonymized "
                "like visible ones; they stay hidden.",
            )
        )
    if counts.hidden_rows:
        add(
            ProcessingWarning(
                code="xlsx_hidden_rows_columns",
                message="The workbook has hidden rows or columns. They are analyzed and "
                "anonymized like visible ones; they stay hidden.",
            )
        )
    if counts.comments:
        add(
            ProcessingWarning(
                code="xlsx_comments",
                count=counts.comments,
                message=f"{counts.comments} comment(s) are analyzed and anonymized; their "
                "authors are replaced by 'Author'.",
            )
        )
    if counts.pivots:
        add(
            ProcessingWarning(
                code="xlsx_pivot_caches",
                message="Pivot tables keep a cached copy of their source data. Its text is "
                "analyzed and anonymized; its dates are analyzed but cannot be changed, so a "
                "date to anonymize there refuses the export. Refresh pivot tables after "
                "opening the file.",
            )
        )
    if model.uncalculated:
        add(
            ProcessingWarning(
                code="xlsx_formulas_without_values",
                count=model.uncalculated,
                message=f"{model.uncalculated} formula cell(s) were saved without their "
                "calculated value (the file was written by a program, not by Excel), so "
                "their results are not analyzed. Open the file in Excel, save it, and "
                "analyze it again.",
            )
        )
    if counts.external_links:
        add(
            ProcessingWarning(
                code="xlsx_external_links",
                count=counts.external_links,
                message=f"{counts.external_links} link(s) to other workbooks: the values "
                "cached from them are analyzed, the linked files themselves are not.",
            )
        )
    if counts.printer_settings:
        add(
            ProcessingWarning(
                code="xlsx_printer_settings",
                message="Printer settings are binary and kept unchanged; they can contain "
                "the printer's name.",
            )
        )
    if counts.revisions:
        add(
            ProcessingWarning(
                code="xlsx_revision_log",
                message="The workbook keeps a shared-workbook change history, which cannot "
                "be anonymized. Turn off change tracking or sharing in Excel and save the "
                "file again. Export is refused unless unsupported content is explicitly "
                "allowed; the history is then kept unchanged.",
                blocking=True,
            )
        )
    model.warnings.extend(media_warnings(model))
    if counts.embedded:
        add(embedded_warning(counts.embedded))
    if model.thumbnails:
        add(thumbnail_warning("xlsx", "workbook"))
    add(
        ProcessingWarning(
            code="xlsx_identity_removed",
            message="Author, last modified by, company, manager, comment authors and the "
            "workbook's saved folder path are removed on export.",
        )
    )


# --- parser --------------------------------------------------------------------------


class XlsxParser:
    """``ocr`` gives the OCR engine for images, or None (images are then not inspected)."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def parse(self, source: SourceFile) -> ParseResult:
        model = read_xlsx(source.data, self._ocr)
        return ParseResult(to_document(source, model, DocumentFormat.XLSX), list(model.warnings))

    def surfaces(self, source: SourceFile) -> list[str]:
        _check_opens(source.data)
        model = read_xlsx(source.data, self._ocr)
        return [
            *(b.text for b in model.blocks),
            *(b.block.text for b in model.image_blocks.values()),
            *all_xml_text(model.package),
        ]


def _check_opens(data: bytes) -> None:
    """The exported file must open as a workbook (openpyxl, which parses via defusedxml)."""
    import openpyxl

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # unsupported extensions are not an error
            openpyxl.load_workbook(io.BytesIO(data)).close()
    except Exception as error:  # any failure means a broken output
        raise DocumentError("the output does not open as an Excel workbook") from error
