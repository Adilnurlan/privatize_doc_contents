"""DOCX: apply replacements to XML text nodes, remove identity metadata, keep the rest.

A replacement covering several slots (a name split over runs with different
formatting) puts its text in the first slot, in that run's formatting, and removes the
covered text from the others. The same text node can be reached from two blocks (a
paragraph and its previous version); overlapping edits of one slot are merged into
their union, so no covered character survives.

Only parts that change are serialized again; every other part is copied unchanged.
"""

from __future__ import annotations

from collections import defaultdict

from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.docx import (
    APP_IDENTITY_FIELDS,
    APP_NS,
    APP_TYPE,
    CORE_IDENTITY_FIELDS,
    CORE_TYPE,
    PEOPLE_TYPE,
    STORY_KINDS,
    THUMBNAIL_REL,
    W15_NS,
    DocxModel,
    read_docx,
    w,
)
from engine.parsers.ooxml.package import CONTENT_TYPES, CT_NS, REL_NS

__all__ = ["DocxExporter", "apply_slot_edits"]

AUTHOR = "Author"
INITIALS = "A"

Edit = tuple[int, int, str]


class DocxExporter:
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_docx(source.data)
        blocks = model.block_map()
        for ir_block in document.blocks:
            if ir_block.id not in blocks or blocks[ir_block.id].text != ir_block.text:
                raise DocumentError("the file changed since it was parsed")

        edits: dict[int, list[Edit]] = defaultdict(list)
        for replacement in plan.replacements:
            block = blocks[replacement.block_id]
            first = True
            for segment in block.segments:
                if segment.end <= replacement.start or segment.start >= replacement.end:
                    continue
                start = max(replacement.start, segment.start) - segment.start
                end = min(replacement.end, segment.end) - segment.start
                edits[segment.slot].append((start, end, replacement.text if first else ""))
                first = False

        changed = apply_slot_edits(model, edits)
        changed |= _remove_identity(model)
        removed = _remove_thumbnails(model, changed)
        return ExportResult(model.package.rebuild(changed, removed))


def apply_slot_edits(model: DocxModel, edits: dict[int, list[Edit]]) -> set[str]:
    changed: set[str] = set()
    for index, slot_edits in edits.items():
        slot = model.slots[index]
        value = slot.get()
        for start, end, text in reversed(_merge(slot_edits)):
            value = value[:start] + text + value[end:]
        slot.set(value)
        changed.add(slot.part)
    return changed


def _merge(edits: list[Edit]) -> list[Edit]:
    """Union of overlapping edits, in order; the earliest (then longest) keeps its text."""
    merged: list[Edit] = []
    for start, end, text in sorted(edits, key=lambda e: (e[0], -e[1])):
        if merged and start < merged[-1][1]:
            previous_start, previous_end, previous_text = merged[-1]
            merged[-1] = (previous_start, max(previous_end, end), previous_text)
        else:
            merged.append((start, end, text))
    return merged


def _remove_identity(model: DocxModel) -> set[str]:
    package = model.package
    changed: set[str] = set()
    for name in package.names:
        content_type = package.content_type(name)
        if content_type == CORE_TYPE:
            root = package.xml(name).getroot()
            for namespace, local in CORE_IDENTITY_FIELDS:
                for element in root.findall(f"{{{namespace}}}{local}"):
                    root.remove(element)
                    changed.add(name)
        elif content_type == APP_TYPE:
            root = package.xml(name).getroot()
            for local in APP_IDENTITY_FIELDS:
                for element in root.findall(f"{{{APP_NS}}}{local}"):
                    root.remove(element)
                    changed.add(name)
        elif content_type in STORY_KINDS:
            for element in package.xml(name).getroot().iter():
                if element.get(w("author")) not in (None, AUTHOR):
                    element.set(w("author"), AUTHOR)
                    changed.add(name)
                if element.tag == w("comment") and element.get(w("initials")) not in (
                    None,
                    INITIALS,
                ):
                    element.set(w("initials"), INITIALS)
                    changed.add(name)
        elif content_type == PEOPLE_TYPE:
            root = package.xml(name).getroot()
            for person in root.iter(f"{{{W15_NS}}}person"):
                person.set(f"{{{W15_NS}}}author", AUTHOR)
                for info in person.findall(f"{{{W15_NS}}}presenceInfo"):
                    person.remove(info)
                changed.add(name)
    return changed


def _remove_thumbnails(model: DocxModel, changed: set[str]) -> frozenset[str]:
    if not model.thumbnails:
        return frozenset()
    package = model.package
    targets = set(model.thumbnails)
    rels = package.xml("_rels/.rels").getroot()
    for element in list(rels):
        if element.tag == f"{{{REL_NS}}}Relationship" and element.get("Type") == THUMBNAIL_REL:
            rels.remove(element)
    changed.add("_rels/.rels")
    types = package.xml(CONTENT_TYPES).getroot()
    for element in list(types):
        if (
            element.tag == f"{{{CT_NS}}}Override"
            and element.get("PartName", "").lstrip("/") in targets
        ):
            types.remove(element)
            changed.add(CONTENT_TYPES)
    return frozenset(targets)
