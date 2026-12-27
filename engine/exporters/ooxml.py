"""Writing OOXML packages back: replacements onto slots, shared metadata clean-up.

A replacement covering several slots (a name split over runs with different
formatting) puts its text in the first slot, in that run's formatting, and removes the
covered text from the others. A slot reached from several blocks collects edits from
all of them; overlapping edits of one slot are merged into their union, so no covered
character survives.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator

from engine.core.anonymization.plan import Replacement, ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.exporters.image import drawing_warnings
from engine.ocr.base import OcrSource
from engine.ocr.image_text import ImageCounts, ImageEdit, read_image, rewrite_image
from engine.parsers.base import DocumentError
from engine.parsers.ooxml.model import (
    APP_IDENTITY_FIELDS,
    APP_NS,
    APP_TYPE,
    CORE_IDENTITY_FIELDS,
    CORE_TYPE,
    THUMBNAIL_REL,
    Block,
    OoxmlModel,
    image_block_id,
)
from engine.parsers.ooxml.package import CONTENT_TYPES, CT_NS, REL_NS

__all__ = [
    "Edit",
    "SlotEdit",
    "apply_edits",
    "apply_to_value",
    "check_matches",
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
    model: OoxmlModel, plan: ReplacementPlan
) -> tuple[dict[str, bytes], list[ProcessingWarning]]:
    """New bytes of every PNG and JPEG part: values removed from the pixels where found,
    metadata removed from all (ADR 0019)."""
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
        data, (s, u) = rewrite_image(model.package.read(part), edits.get(part, []), blackout)
        replaced[part] = data
        small += s
        undrawable += u
    return replaced, drawing_warnings(small, undrawable)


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
    return rewrite_image(data, edits, plan.mode.value == "blackout")[0]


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
