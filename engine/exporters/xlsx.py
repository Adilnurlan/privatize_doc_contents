"""XLSX: patch the workbook's XML in place; untouched parts stay byte-identical.

* **Shared strings.** One shared string can be shown by many cells, and the reviewer
  decides per cell. Cells whose edits agree share the edited string; when they differ
  (a value approved in one cell, rejected in another), the string is split: the other
  cells get a copy of it, appended to the shared-string table, with their own edits.
* **Numbers and dates.** A number cell (an IIN stored as a number) that is anonymized
  becomes an inline text cell with the same style; a formula's cached number becomes a
  cached text result. Reported as an export warning. A formula that holds the value
  itself (``=DATE(1998,3,13)``, ``=35867``, ``=IF(A1,35867)``, ``=TEXT(35867,"…")``)
  refuses the export: Excel would calculate the original value again when the file is
  opened (see ``_check_formula``).
* **Dates that must stay dates.** A file date or a chart's cached point that holds a
  replaced value is removed, not rewritten; reported as an export warning.
* **Formulas** change only inside their text literals (the parser exposes nothing
  else); replacement text is escaped (``"`` -> ``""``). Reported as an export warning.
* **Identifiers.** A replacement in a sheet, defined or table name refuses the export:
  formulas, charts and pivot tables refer to them by name. So does one in a date of a
  pivot cache, which must stay a date.
* **Identity.** Document properties as in DOCX; comment authors become "Author";
  threaded-comment persons lose their names and account ids; the saved folder path and
  the shared-workbook user name are removed.
"""

from __future__ import annotations

import ast
import copy
import datetime as dt
import math
import operator
from collections import defaultdict

import regex
from lxml import etree

from engine.core.anonymization.plan import Replacement, ReplacementPlan
from engine.core.detection.entity_types import DATE_OF_BIRTH
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.exporters.ooxml import (
    SlotEdit,
    apply_edits,
    apply_to_value,
    check_matches,
    remove_document_identity,
    remove_thumbnails,
    removed_values_warning,
    replacement_edits,
    rewrite_media,
    text_replacements,
)
from engine.ocr.base import OcrSource
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.ooxml.model import Block, serial_to_text
from engine.parsers.xlsx import (
    COMMENTS_TYPE,
    PERSONS_TYPE,
    THREADED_AUTHOR_PREFIX,
    XlsxModel,
    formula_literals,
    read_xlsx,
    x,
)
from engine.recognizers.common.dates import date_keys

__all__ = ["XlsxExporter"]

AUTHOR = "Author"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class XlsxExporter:
    """``ocr`` must give the engine the parser used (images are read again)."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_xlsx(source.data, self._ocr)
        blocks = check_matches(model, document)
        by_block: dict[str, list[SlotEdit]] = defaultdict(list)
        for replacement in text_replacements(model, plan):
            what = model.identifiers.get(replacement.block_id)
            if what is not None:
                raise DocumentError(_UNCHANGEABLE.get(what, _NAME_MESSAGE).format(what=what))
            block = blocks[replacement.block_id]
            _check_formula(model, block, replacement)
            by_block[replacement.block_id].extend(replacement_edits(block, replacement, model))

        shared = model.shared_block_ids()
        edits = [
            e for block_id, e_list in by_block.items() if block_id not in shared for e in e_list
        ]
        changed = _split_shared_strings(model, by_block, edits)
        changed |= apply_edits(model, edits)
        edited_slots = {edit[0] for edit in edits}
        converted = _numbers_to_text(model, edited_slots)
        formulas = len(edited_slots & model.formula_slots)
        changed |= remove_document_identity(model)
        changed |= _remove_authors(model)
        removed = remove_thumbnails(model, changed)

        warnings = removed_values_warning("xlsx", model, edited_slots)
        if converted:
            warnings.append(
                ProcessingWarning(
                    code="xlsx_numbers_to_text",
                    count=converted,
                    message=f"{converted} number or date cell(s) were anonymized and now "
                    "hold text; formulas that calculate with them see text.",
                )
            )
        if formulas:
            warnings.append(
                ProcessingWarning(
                    code="xlsx_formula_text_changed",
                    count=formulas,
                    message=f"Text literals in {formulas} formula(s) were anonymized; "
                    "references and functions are unchanged.",
                )
            )
        media, drawn = rewrite_media(model, plan, changed)
        return ExportResult(model.package.rebuild(changed, removed, media), warnings + drawn)


_NAME_MESSAGE = (
    "{what} contains a value to anonymize, and names cannot be changed: formulas refer to "
    "them. Rename it in Excel and analyze the file again, or reject that detection."
)
_UNCHANGEABLE = {
    "a pivot table's cached date": (
        "{what} is a value to anonymize, and the dates of a pivot cache must stay dates for "
        "Excel to open the file. The cache keeps every column of the pivot table's source "
        "range, used in the table or not. In Excel, leave the column out of the source range "
        "and refresh the pivot table, or delete the pivot tables, then analyze the file "
        "again; or reject that detection."
    ),
}


# Outside text literals: a number that is not part of a reference ("B2", "$B$2", "2:2",
# "Sheet1!A1") or a name.
_FORMULA_NUMBER = regex.compile(r"(?<![\w.$:!\]])\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.(:!\[])")
# DATE() with constant arguments: numbers, operators and brackets.
_DATE_CALL = regex.compile(
    r"(?<![\w.])DATE\s*\(\s*([\d.+\-*/()\s]+?)\s*[,;]\s*([\d.+\-*/()\s]+?)\s*[,;]"
    r"\s*([\d.+\-*/()\s]+?)\s*\)",
    regex.I,
)
_CONSTANT = regex.compile(r"[\d.+\-*/()\s]+")
_SHEET_NAME = regex.compile(r"'(?:[^']|'')*'")
_BRACKETS = regex.compile(r"\[[^\[\]]*\]")
_OPERATORS = regex.compile(r"[\s,;+\-*/^()%&=<>]*")


def _check_formula(model: XlsxModel, block: Block, replacement: Replacement) -> None:
    """Refuse a cell whose anonymized value its formula writes out.

    Excel calculates a formula again when the file is opened, so replacing the result
    is not enough when the formula holds the value itself: as a constant (``=35867``,
    ``=1+1``), a number equal to the result (``=IF(A1,35867)``, ``=TEXT(35867,"…")``,
    ``=VALUE("35867")``), a date of birth as a date serial or as ``DATE(…)`` with
    constant arguments. A formula that refers to other cells (``=C2``) is kept: those
    cells are anonymized themselves.
    """
    cell = model.formula_cells.get(block.segments[0].slot)
    if cell is None:
        return
    formula_element = cell.find(x("f"))
    formula = formula_element.text or "" if formula_element is not None else ""
    if not formula.strip():
        return  # a shared formula's other cells carry no text: they refer to the first
    code = _without_literals(formula)
    cached = _number(model.slots[block.segments[0].slot].element.text)
    value = block.text[replacement.start : replacement.end]
    dates = date_keys(value) if replacement.entity_type == DATE_OF_BIRTH else frozenset()
    numbers = [m.group() for m in _FORMULA_NUMBER.finditer(code)]
    numbers += [formula[s:e].strip() for s, e in formula_literals(formula)]
    writes_value = _OPERATORS.fullmatch(_FORMULA_NUMBER.sub("", code)) is not None
    targets = {n for n in (cached, _number(value.replace(" ", ""))) if n is not None}
    if cached is not None:
        dates |= {d for d in (_serial_date(str(cached), model.date1904),) if d is not None}
    for number in numbers:
        found = _number(number)
        if found is not None and (
            found in targets or _serial_date(number, model.date1904) in dates
        ):
            writes_value = True
    for call in _DATE_CALL.finditer(code):
        if _date_call(*call.groups()) in dates:
            writes_value = True
    if writes_value:
        origin = block.origin
        where = f"{origin.sheet}!{origin.cell}" if origin.sheet else (origin.cell or "a cell")
        raise DocumentError(
            f"The formula of cell {where} writes out the value to anonymize: Excel would "
            "calculate it again when the file is opened. Replace the formula with its value "
            "in Excel and analyze the file again, or reject that detection."
        )


def _serial_date(number: str, date1904: bool) -> str | None:
    """The date a number literal stands for as a date serial, ``YYYY-MM-DD``."""
    text = serial_to_text(number, date1904)
    return text[:10] if text != number else None


def _date_call(year: str, month: str, day: str) -> str | None:
    """``DATE(year, month, day)`` as Excel calculates it, months and days carried over."""
    try:
        y, m, d = (int(_constant(part)) for part in (year, month, day))
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    if 0 <= y < 1900:
        y += 1900
    months = y * 12 + m - 1
    try:
        start = dt.date(months // 12, months % 12 + 1, 1)
        return (start + dt.timedelta(days=d - 1)).isoformat()
    except (ValueError, OverflowError):
        return None


_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _constant(expression: str) -> float:
    """A constant made of numbers, + - * / and brackets; ValueError for anything else."""
    if _CONSTANT.fullmatch(expression) is None or len(expression) > 100:
        raise ValueError(expression)
    expression = regex.sub(r"(?<![\d.])0+(?=\d)", "", expression.strip())  # "03" is 3
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        raise ValueError(expression) from error
    return _evaluate(tree.body)


def _evaluate(node: ast.expr) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd | ast.USub):
        value = _evaluate(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        result: float = _BINARY[type(node.op)](_evaluate(node.left), _evaluate(node.right))
        return result
    raise ValueError("not a constant")


def _without_literals(formula: str) -> str:
    parts: list[str] = []
    index = 0
    for start, end in formula_literals(formula):
        parts.append(formula[index : start - 1])
        index = end + 1
    parts.append(formula[index:])
    code = '""'.join(parts)
    code = _SHEET_NAME.sub("''", code)
    while True:  # structured references, innermost first: Table1[[#This Row],[Col 1]]
        code, count = _BRACKETS.subn("R", code)  # a reference stays one: "[@DOB]"
        if not count:
            return code


def _number(text: str | None) -> float | None:
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _split_shared_strings(
    model: XlsxModel, by_block: dict[str, list[SlotEdit]], edits: list[SlotEdit]
) -> set[str]:
    """Edits of shared strings: in place when the cells agree, on copies otherwise."""
    changed: set[str] = set()
    if model.shared_strings_part is None:
        return changed
    table = model.package.xml(model.shared_strings_part).getroot()
    last = model.shared_strings[-1] if model.shared_strings else None
    added = 0
    for index, cells in model.shared_cells.items():
        groups: dict[tuple[SlotEdit, ...], list[etree._Element]] = defaultdict(list)
        parts: dict[tuple[SlotEdit, ...], set[str]] = defaultdict(set)
        for cell in cells:
            key = tuple(sorted(by_block.get(cell.block_id, ())))
            groups[key].append(cell.cell)
            parts[key].add(cell.part)
        if len(groups) == 1:
            edits.extend(next(iter(groups)))
            continue
        # The string itself goes to the cells without edits, or else the largest group.
        in_place = () if () in groups else max(groups, key=lambda k: len(groups[k]))
        edits.extend(in_place)
        original = model.shared_strings[index]
        for key, group in groups.items():
            if key == in_place:
                continue
            clone = _edited_copy(model, original, key)
            if last is None:  # unreachable: a shared cell implies a shared string
                raise DocumentError("the shared-string table is empty")
            last.addnext(clone)
            last = clone
            new_index = len(model.shared_strings) + added
            added += 1
            for element in group:
                value = element.find(x("v"))
                if value is None:  # unreachable: the parser read the index from it
                    raise DocumentError("a shared-string cell has no value")
                value.text = str(new_index)
            changed |= parts[key]
    if added:
        if table.get("uniqueCount") is not None:
            table.set("uniqueCount", str(len(model.shared_strings) + added))
        changed.add(model.shared_strings_part)
    return changed


def _edited_copy(
    model: XlsxModel, original: etree._Element, edits: tuple[SlotEdit, ...]
) -> etree._Element:
    """A copy of a shared string item with edits applied, made before any in-place edit."""
    texts = list(original.iter(x("t")))
    clone = copy.deepcopy(original)
    clone.tail = None
    clone_texts = list(clone.iter(x("t")))
    by_text: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
    for slot, start, end, text in edits:
        element = model.slots[slot].element
        position = next(i for i, t in enumerate(texts) if t is element)
        by_text[position].append((start, end, text))
    for position, text_edits in by_text.items():
        target = clone_texts[position]
        value = apply_to_value(target.text or "", text_edits)
        target.text = value
        if value != value.strip():
            target.set(_XML_SPACE, "preserve")
    return clone


def _numbers_to_text(model: XlsxModel, edited_slots: set[int]) -> int:
    """Anonymized number and date cells: inline text, or a text result for formulas."""
    converted = 0
    for slot_index in sorted(edited_slots & model.value_cells.keys()):
        cell, has_formula = model.value_cells[slot_index]
        value = model.slots[slot_index].element
        if has_formula:
            cell.set("t", "str")
        else:
            inline = etree.Element(x("is"))
            text = etree.SubElement(inline, x("t"))
            text.text = value.text or ""
            if text.text != text.text.strip():
                text.set(_XML_SPACE, "preserve")
            cell.replace(value, inline)
            cell.set("t", "inlineStr")
        converted += 1
    return converted


def _remove_authors(model: XlsxModel) -> set[str]:
    package = model.package
    changed: set[str] = set()
    for name in package.names:
        content_type = package.content_type(name)
        if content_type == COMMENTS_TYPE:
            for author in package.xml(name).getroot().iter(x("author")):
                text = author.text or ""
                if text != AUTHOR and not text.startswith(THREADED_AUTHOR_PREFIX):
                    author.text = AUTHOR
                    changed.add(name)
        elif content_type == PERSONS_TYPE:
            for person in package.xml(name).getroot():
                if not isinstance(person.tag, str):
                    continue
                person.set("displayName", AUTHOR)
                for attribute in ("userId", "providerId"):
                    if attribute in person.attrib:
                        del person.attrib[attribute]
                changed.add(name)
        elif name == model.workbook_part:
            changed |= _remove_workbook_identity(model, name)
    return changed


def _remove_workbook_identity(model: XlsxModel, part: str) -> set[str]:
    root = model.package.xml(part).getroot()
    changed = False
    for element in list(root.iter()):
        if not isinstance(element.tag, str):
            continue
        local = etree.QName(element).localname
        if local == "absPath":  # the folder the file was saved in, often with a user name
            parent = element.getparent()
            if parent is None:
                continue
            parent.remove(element)
            # mc:AlternateContent/mc:Choice holding only the path goes too.
            while parent is not None and len(parent) == 0 and parent is not root:
                grandparent = parent.getparent()
                if grandparent is None:
                    break
                grandparent.remove(parent)
                parent = grandparent
            changed = True
        elif local == "fileSharing" and "userName" in element.attrib:
            del element.attrib["userName"]
            changed = True
    return {part} if changed else set()
