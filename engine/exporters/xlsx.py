"""XLSX: patch the workbook's XML in place; untouched parts stay byte-identical.

* **Shared strings.** One shared string can be shown by many cells, and the reviewer
  decides per cell. Cells whose edits agree share the edited string; when they differ
  (a value approved in one cell, rejected in another), the string is split: the other
  cells get a copy of it, appended to the shared-string table, with their own edits.
* **Numbers and dates.** A number cell (an IIN stored as a number) that is anonymized
  becomes an inline text cell with the same style; a formula's cached number becomes a
  cached text result. Reported as an export warning.
* **Formulas** change only inside their text literals (the parser exposes nothing
  else); replacement text is escaped (``"`` -> ``""``). Reported as an export warning.
* **Identifiers.** A replacement in a sheet, defined or table name refuses the export:
  formulas, charts and pivot tables refer to them by name.
* **Identity.** Document properties as in DOCX; comment authors become "Author";
  threaded-comment persons lose their names and account ids; the saved folder path and
  the shared-workbook user name are removed.
"""

from __future__ import annotations

import copy
from collections import defaultdict

from lxml import etree

from engine.core.anonymization.anonymizer import ReplacementPlan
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
    replacement_edits,
)
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.xlsx import (
    COMMENTS_TYPE,
    PERSONS_TYPE,
    THREADED_AUTHOR_PREFIX,
    XlsxModel,
    read_xlsx,
    x,
)

__all__ = ["XlsxExporter"]

AUTHOR = "Author"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class XlsxExporter:
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_xlsx(source.data)
        blocks = check_matches(model, document)
        by_block: dict[str, list[SlotEdit]] = defaultdict(list)
        for replacement in plan.replacements:
            what = model.identifiers.get(replacement.block_id)
            if what is not None:
                raise DocumentError(
                    f"{what} contains a value to anonymize, and names cannot be changed: "
                    "formulas refer to them. Rename it in Excel and analyze the file again, "
                    "or reject that detection."
                )
            block = blocks[replacement.block_id]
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

        warnings: list[ProcessingWarning] = []
        if converted:
            warnings.append(
                ProcessingWarning(
                    code="xlsx_numbers_to_text",
                    message=f"{converted} number or date cell(s) were anonymized and now "
                    "hold text; formulas that calculate with them see text.",
                )
            )
        if formulas:
            warnings.append(
                ProcessingWarning(
                    code="xlsx_formula_text_changed",
                    message=f"Text literals in {formulas} formula(s) were anonymized; "
                    "references and functions are unchanged.",
                )
            )
        return ExportResult(model.package.rebuild(changed, removed), warnings)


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
