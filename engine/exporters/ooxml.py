"""Writing OOXML packages back: replacements onto slots, shared metadata clean-up.

A replacement covering several slots (a name split over runs with different
formatting) puts its text in the first slot, in that run's formatting, and removes the
covered text from the others. A slot reached from several blocks collects edits from
all of them; overlapping edits of one slot are merged into their union, so no covered
character survives.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence

from lxml import etree

from engine.core.anonymization.plan import Replacement, ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentIR
from engine.exporters.image import drawing_warnings, left_under
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageCounts, ImageEdit, read_image, rewrite_image
from engine.ocr.images import ImageError, decode
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.ooxml.model import (
    A_NS,
    APP_IDENTITY_FIELDS,
    APP_NS,
    APP_TYPE,
    CORE_IDENTITY_FIELDS,
    CORE_TYPE,
    THUMBNAIL_REL,
    Block,
    OoxmlModel,
    image_block_id,
    vector_copies,
)
from engine.parsers.ooxml.package import CONTENT_TYPES, CT_NS, REL_NS, OoxmlPackage

__all__ = [
    "Edit",
    "SlotEdit",
    "apply_edits",
    "apply_to_value",
    "check_matches",
    "failed_pictures",
    "media_part",
    "merge_edits",
    "remove_document_identity",
    "remove_thumbnails",
    "removed_values_warning",
    "replacement_edits",
    "rewrite_media",
    "text_replacements",
]

Edit = tuple[int, int, str]  # start, end, text: characters of one slot
SlotEdit = tuple[int, int, int, str]  # slot index, start, end, text

_EMPTY_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'


def check_matches(model: OoxmlModel, document: DocumentIR) -> dict[str, Block]:
    """The model's blocks, after checking the analyzed document was read from this file
    (text blocks and the OCR blocks of its images)."""
    blocks = model.block_map()
    for ir_block in document.blocks:
        image = model.image_blocks.get(ir_block.id)
        text = (
            image.block.text
            if image
            else (blocks[ir_block.id].text if ir_block.id in blocks else None)
        )
        if text != ir_block.text:
            raise DocumentError("the file changed since it was parsed")
    return blocks


def text_replacements(model: OoxmlModel, plan: ReplacementPlan) -> list[Replacement]:
    """The replacements in XML text; those in images go to :func:`rewrite_media`."""
    return [r for r in plan.replacements if r.block_id not in model.image_blocks]


def rewrite_media(
    model: OoxmlModel, plan: ReplacementPlan, changed: set[str]
) -> tuple[dict[str, bytes], list[ProcessingWarning]]:
    """New bytes of every PNG and JPEG part: values removed from the pixels where found, QR
    codes painted over (ADR 0033), metadata removed from all (ADR 0019). XML parts that
    change with them are added to ``changed``."""
    edits: dict[str, list[ImageEdit]] = defaultdict(list)
    for replacement in plan.replacements:
        image = model.image_blocks.get(replacement.block_id)
        if image is not None:
            edits[image.part].append(
                ImageEdit(image.block, replacement.start, replacement.end, replacement.text)
            )
    blackout = plan.mode.value == "blackout"
    replaced = {}
    small = undrawable = 0
    for part in model.rasters:
        areas = plan.pictures.get(part, ())
        data, (s, u) = rewrite_image(model.package.read(part), edits.get(part, []), blackout, areas)
        replaced[part] = data
        small += s
        undrawable += u
    vectors = _drop_vector_copies(model.package, {*edits, *plan.pictures}, changed)
    replaced.update(dict.fromkeys(vectors, _EMPTY_SVG))
    return replaced, [*drawing_warnings(small, undrawable), *_vectors_warning(len(vectors))]


def _drop_vector_copies(package: OoxmlPackage, parts: set[str], changed: set[str]) -> set[str]:
    """What was removed from the PNG of a picture is still in its SVG, which is the one
    shown: the document is left with the PNG only. Returns the SVG parts, unused now."""
    copies = vector_copies(package) if parts else []
    vectors = {copy.vector for copy in copies if copy.raster in parts}
    for copy in copies:
        if copy.vector in vectors:
            extension = next(copy.element.iterancestors(f"{{{A_NS}}}ext"), copy.element)
            _remove(extension, emptied=f"{{{A_NS}}}extLst")
            changed.add(copy.part)
    return vectors


def _remove(element: etree._Element, emptied: str) -> None:
    """Remove an element, and its parent of the tag ``emptied`` when nothing is left in it."""
    parent = element.getparent()
    if parent is None:
        return
    parent.remove(element)
    if parent.tag == emptied and len(parent) == 0:
        _remove(parent, "")


def _vectors_warning(count: int) -> list[ProcessingWarning]:
    if not count:
        return []
    return [
        ProcessingWarning(
            code="images_vector_removed",
            count=count,
            message=f"{count} picture(s) were kept both as SVG and as PNG, and had something "
            "to hide: the SVG is removed, and the document shows the PNG.",
        )
    ]


def failed_pictures(output: SourceFile, pictures: Mapping[str, Sequence[PageArea]]) -> list[str]:
    """The image parts of an exported package where something is left under an area."""
    package = OoxmlPackage.open(output.data)
    failed = []
    for part, areas in pictures.items():
        try:
            if left_under(decode(package.read(part)), areas):
                failed.append(part)
        except (ImageError, KeyError):
            failed.append(part)
    return failed


def media_part(data: bytes, part: str, ocr: OcrSource, plan: ReplacementPlan) -> bytes:
    """One image part as :func:`rewrite_media` writes it, without reading the others."""
    own = [r for r in plan.replacements if r.block_id.startswith(image_block_id(part, ""))]
    blocks = {}
    if own:
        read = read_image(data, ocr(), ImageCounts()) or ()
        blocks = {image_block_id(part, b.number): b for b in read}
    if any(r.block_id not in blocks or r.end > len(blocks[r.block_id].text) for r in own):
        raise DocumentError("the image reads differently than it did")
    edits = [ImageEdit(blocks[r.block_id], r.start, r.end, r.text) for r in own]
    areas = plan.pictures.get(part, ())
    return rewrite_image(data, edits, plan.mode.value == "blackout", areas)[0]


def replacement_edits(
    block: Block, replacement: Replacement, model: OoxmlModel
) -> Iterator[SlotEdit]:
    first = True
    for segment in block.segments:
        if segment.end <= replacement.start or segment.start >= replacement.end:
            continue
        start = max(replacement.start, segment.start) - segment.start + segment.offset
        end = min(replacement.end, segment.end) - segment.start + segment.offset
        text = model.slots[segment.slot].escape(replacement.text) if first else ""
        yield segment.slot, start, end, text
        first = False


def merge_edits(edits: Iterable[Edit]) -> list[Edit]:
    """Union of overlapping edits, in order; the earliest (then longest) keeps its text."""
    merged: list[Edit] = []
    for start, end, text in sorted(edits, key=lambda e: (e[0], -e[1])):
        if merged and start < merged[-1][1]:
            previous_start, previous_end, previous_text = merged[-1]
            merged[-1] = (previous_start, max(previous_end, end), previous_text)
        else:
            merged.append((start, end, text))
    return merged


def apply_to_value(value: str, edits: Iterable[Edit]) -> str:
    for start, end, text in reversed(merge_edits(edits)):
        value = value[:start] + text + value[end:]
    return value


def apply_edits(model: OoxmlModel, edits: Iterable[SlotEdit]) -> set[str]:
    """Apply slot edits to the cached XML trees; returns the parts that changed."""
    by_slot: dict[int, list[Edit]] = defaultdict(list)
    for index, start, end, text in edits:
        by_slot[index].append((start, end, text))
    changed: set[str] = set()
    for index, slot_edits in by_slot.items():
        slot = model.slots[index]
        slot.set(apply_to_value(slot.get(), slot_edits))
        changed.add(slot.part)
    return changed


def removed_values_warning(
    prefix: str, model: OoxmlModel, slots: Iterable[int]
) -> list[ProcessingWarning]:
    """How many values that must stay dates or numbers were removed, not replaced."""
    count = sum(1 for index in set(slots) if model.slots[index].removable)
    if not count:
        return []
    return [
        ProcessingWarning(
            code=f"{prefix}_values_removed",
            count=count,
            message=f"{count} value(s) that must stay dates or numbers (when the file, a "
            "revision or a comment was made, a date picker's date, a chart's cached point) "
            "held what was anonymized and were removed instead of replaced.",
        )
    ]


def remove_document_identity(model: OoxmlModel) -> set[str]:
    """Author, last modified by, company and manager from the document properties."""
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
    return changed


def remove_thumbnails(model: OoxmlModel, changed: set[str]) -> frozenset[str]:
    """Remove the preview images with their relationship and content type."""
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
