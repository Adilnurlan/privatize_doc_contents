"""DOCX: apply replacements to XML text nodes, remove identity metadata, keep the rest.

Replacements are mapped onto slots by :mod:`engine.exporters.ooxml`: a value split
over runs keeps the first run's formatting, and a text node reached from a paragraph
and from its previous version (tracked deletions) is edited once, with the union of
both blocks' edits.

Only parts that change are serialized again; every other part is copied unchanged.
"""

from __future__ import annotations

from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.exporters.ooxml import (
    apply_edits,
    check_matches,
    remove_document_identity,
    remove_thumbnails,
    replacement_edits,
)
from engine.parsers.base import SourceFile
from engine.parsers.docx import PEOPLE_TYPE, STORY_KINDS, W15_NS, DocxModel, read_docx, w

__all__ = ["DocxExporter"]

AUTHOR = "Author"
INITIALS = "A"


class DocxExporter:
    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_docx(source.data)
        blocks = check_matches(model, document)
        changed = apply_edits(
            model,
            (
                edit
                for replacement in plan.replacements
                for edit in replacement_edits(blocks[replacement.block_id], replacement, model)
            ),
        )
        changed |= remove_document_identity(model)
        changed |= _remove_authors(model)
        removed = remove_thumbnails(model, changed)
        return ExportResult(model.package.rebuild(changed, removed))


def _remove_authors(model: DocxModel) -> set[str]:
    """Revision and comment authors become "Author"; people.xml loses presence info."""
    package = model.package
    changed: set[str] = set()
    for name in package.names:
        content_type = package.content_type(name)
        if content_type in STORY_KINDS:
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
