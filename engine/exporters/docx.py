"""DOCX: apply replacements to XML text nodes, remove identity metadata, keep the rest.

Replacements are mapped onto slots by :mod:`engine.exporters.ooxml`: a value split
over runs keeps the first run's formatting, and a text node reached from a paragraph
and from its previous version (tracked deletions) is edited once, with the union of
both blocks' edits.

Only parts that change are serialized again; every other part is copied unchanged.
"""

from __future__ import annotations

from engine.core.anonymization.plan import ReplacementPlan
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.exporters.ooxml import (
    apply_edits,
    check_matches,
    media_part,
    remove_document_identity,
    remove_thumbnails,
    removed_values_warning,
    replacement_edits,
    rewrite_media,
    text_replacements,
)
from engine.ocr.base import OcrSource
from engine.ocr.images import preview
from engine.parsers.base import SourceFile
from engine.parsers.docx import (
    PEOPLE_TYPE,
    STORY_KINDS,
    W15_NS,
    DocxModel,
    is_wordprocessing,
    read_docx,
    w,
)
from engine.parsers.ooxml.package import OoxmlPackage

__all__ = ["DocxExporter", "docx_picture"]

AUTHOR = "Author"
INITIALS = "A"


class DocxExporter:
    """``ocr`` must give the engine the parser used (images are read again)."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_docx(source.data, self._ocr)
        blocks = check_matches(model, document)
        edits = [
            edit
            for replacement in text_replacements(model, plan)
            for edit in replacement_edits(blocks[replacement.block_id], replacement, model)
        ]
        changed = apply_edits(model, edits)
        changed |= remove_document_identity(model)
        changed |= _remove_authors(model)
        removed = remove_thumbnails(model, changed)
        warnings = removed_values_warning("docx", model, (edit[0] for edit in edits))
        media, drawn = rewrite_media(model, plan, changed)
        return ExportResult(model.package.rebuild(changed, removed, media), warnings + drawn)


def docx_picture(
    ocr: OcrSource, source: SourceFile, part: str, width: int, plan: ReplacementPlan | None
) -> bytes:
    """A JPEG of an image in the text; with ``plan``, as its export leaves the image."""
    data = OoxmlPackage.open(source.data).read(part)
    return preview(media_part(data, part, ocr, plan) if plan is not None else data, width)


def _remove_authors(model: DocxModel) -> set[str]:
    """Revision and comment authors become "Author", in every WordprocessingML part
    (styles and numbering keep formatting revisions); people.xml loses presence info."""
    package = model.package
    changed: set[str] = set()
    for name in package.names:
        content_type = package.content_type(name)
        word = content_type in STORY_KINDS or (
            package.is_xml(name) and is_wordprocessing(package.xml(name).getroot())
        )
        if word:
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
