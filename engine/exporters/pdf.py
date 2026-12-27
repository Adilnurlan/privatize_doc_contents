"""PDF: real removal of page text, rewritten values, saved without edit history.

Page text is removed with redaction annotations that are *applied*
(``apply_redactions``): the characters are deleted from the content streams, and image
pixels under them are blanked (an OCR layer sits on top of a scanned image of the same
text). A black rectangle alone would leave the text extractable, which CLAUDE.md forbids.

* **Blackout**: the removed text's lines get solid black bars (one per line, so the
  gaps between removed words do not show how many there were).
* **Placeholder**: the area keeps its background; after the removal the placeholder is
  written on the removed text's baseline (invisibly, if the text was invisible), in
  Helvetica at the original size, shrunk to the width of the removed text if needed.
  A placeholder below 4 pt, replacement text Helvetica cannot draw (outside Latin-1)
  and text that is not horizontal or vertical are reported.

Redaction removes every character whose box overlaps the area, so the areas are inset
a little from the character boxes, one area per word (spaces stay). Afterwards every
character that should have stayed is looked for again at its position: a lost or moved
character is reported with its page.

Text read by OCR from a scanned page (ADR 0018) has no characters to delete: the area
of each line of a value, grown by a margin because OCR boxes are tight and approximate,
is removed from the image pixels by the same applied redaction, and the placeholder or
bar is drawn there. The check for moved characters skips such text.

Text read by OCR from an image on a page with text (ADR 0019) is removed from the
pixels of the image object itself, before the page redaction, so the text around it is
not touched; the placeholder is drawn into the pixels, or the area filled black. The
image is stored anew, without its metadata; other images lose their metadata (XMP,
JPEG EXIF) losslessly.

Areas painted over by hand lose everything under them, drawings and annotations too, and
get a black bar (:mod:`engine.exporters.pdf_areas`).

Values outside the page text (annotations, form fields, links, bookmarks, alternate
text, document information) are rewritten. Identity: the author is emptied,
annotation authors become "Author", XMP metadata and page thumbnails are removed. The
file is saved whole (no incremental update), unused objects are dropped, so old
revisions and the original text do not survive in the file.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from engine.core.anonymization.plan import Replacement, ReplacementPlan
from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentIR
from engine.exporters.base import ExportResult
from engine.exporters.image import drawing_warnings
from engine.exporters.ooxml import apply_to_value
from engine.exporters.pdf_areas import (
    clear_areas,
    draw_bars,
    failed_areas,
    page_areas,
    remove_annotations,
    subtract,
)
from engine.ocr.image_text import ImageEdit, rewrite_picture
from engine.ocr.images import ImageError
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.pdf import (
    IMAGE_BLOCK,
    OcrSource,
    PdfModel,
    TextChar,
    _Block,
    content_rawdict,
    mupdf_errors,
    open_pdf,
    read_pdf,
)
from engine.parsers.pdf_images import PdfImage, load_picture, remove_metadata, write_picture

__all__ = ["PdfExporter", "failed_pdf_areas", "redacted_page"]

AUTHOR = "Author"
MIN_FONT_SIZE = 4.0
# Share of a character box kept clear of the redaction area on each side.
_INSET_X = 0.15
_INSET_Y = 0.25
_FILL = 0.95  # share of the removed text's width a placeholder may take
_TOLERANCE = 1.0  # points a kept character may move before it counts as moved
# Margin around OCR text removed from the image, as a share of the line height.
_OCR_MARGIN = 0.2

Position = tuple[str, float, float]  # character, x, baseline y


class PdfExporter:
    """``ocr`` must give the engine the parser used: scanned pages are read again and
    must read the same (the engine caches its results by image)."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        with mupdf_errors():
            return self._export(source, document, plan)

    def _export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        model = read_pdf(source.data, self._ocr)
        try:
            blocks = model.block_map()
            for ir_block in document.blocks:
                if ir_block.id not in blocks or blocks[ir_block.id].text != ir_block.text:
                    raise DocumentError("the file changed since it was parsed")
            by_block: dict[str, list[Replacement]] = defaultdict(list)
            for replacement in plan.replacements:
                by_block[replacement.block_id].append(replacement)

            done = _redact(model, by_block, plan.areas, plan.mode.value == "blackout")
            data = model.document.tobytes(
                garbage=4, deflate=True, encryption=_constant("PDF_ENCRYPT_KEEP")
            )
        finally:
            model.document.close()

        warnings = _warnings(done.small, done.undrawable, _changed_pages(data, done.expected))
        warnings.extend(drawing_warnings(*done.in_images))
        if done.drawings_lost:
            pages = ", ".join(str(p) for p in done.drawings_lost[:10])
            warnings.append(
                ProcessingWarning(
                    code="pdf_area_drawings_removed",
                    pages=tuple(done.drawings_lost),
                    message=f"On page(s) {pages}, a drawing that reached outside an area "
                    "painted over was removed whole. Check those pages.",
                )
            )
        return ExportResult(data, warnings)


@dataclass
class _Done:
    """What the redaction left to say, and to check in the file."""

    expected: dict[int, list[Position]]
    in_images: tuple[int, int]
    small: int = 0
    undrawable: int = 0
    drawings_lost: list[int] = field(default_factory=list)


def _redact(
    model: PdfModel,
    by_block: dict[str, list[Replacement]],
    areas: Sequence[PageArea],
    blackout: bool,
    only: int | None = None,
) -> _Done:
    """Apply the replacements and the areas to the open document; ``only``: to one page
    (from 0), the one page the model was read for."""
    blocks = model.block_map()
    for block_id, replacements in by_block.items():
        block = blocks[block_id]
        if block.setter is not None:
            edits = [(r.start, r.end, r.text) for r in replacements]
            block.setter(apply_to_value(block.text, edits))
    _remove_identity(model)
    # Before the page redaction: it blanks image pixels under removed page text, which
    # writing the image afterwards would bring back.
    in_images = _rewrite_images(model, by_block, blackout)
    pages = [model.document[only]] if only is not None else list(model.document)

    # Areas painted over by hand; their annotations go before anything is read.
    painted: dict[int, list[Any]] = {}
    for page in pages if areas else ():
        boxes = page_areas(page, areas)
        if boxes:
            painted[page.number] = boxes
            remove_annotations(page, boxes)

    done = _Done(_kept_characters(model, by_block, _source_marks(pages), painted), in_images)
    removed: dict[int, list[Any]] = defaultdict(list)
    drawings: dict[int, list[_Drawing]] = defaultdict(list)
    for block_id, replacements in by_block.items():
        block = blocks[block_id]
        if block.page is None:
            continue
        for replacement in replacements:
            drawing = _plan_redaction(block, replacement, blackout, removed[block.page])
            if drawing is not None:
                drawings[block.page].append(drawing)
    for page in pages:
        boxes = painted.get(page.number, [])
        if removed.get(page.number):
            _mark(page, removed[page.number])
        # Marks the source left unapplied go too, as the parser's warning says.
        if page.first_annot is not None and any(a.type[1] == "Redact" for a in page.annots()):
            page.apply_redactions(
                images=_constant("PDF_REDACT_IMAGE_PIXELS"),
                graphics=_constant("PDF_REDACT_LINE_ART_NONE"),
                text=_constant("PDF_REDACT_TEXT_REMOVE"),
            )
        if boxes and clear_areas(page, boxes, _mark, _character_boxes):
            done.drawings_lost.append(page.number + 1)
        for drawing in drawings.get(page.number, ()):
            s, u = _draw(page, _outside(drawing, boxes) if boxes else drawing)
            done.small += s
            done.undrawable += u
        draw_bars(page, boxes)
    _restore_layers(model)
    _remove_thumbnails(model)
    return done


def redacted_page(
    data: bytes,
    ocr: OcrSource | None,
    number: int,
    replacements: Sequence[Replacement],
    areas: Sequence[PageArea],
    blackout: bool,
) -> Any:
    """An open document whose page ``number`` (from 1) is as the export would leave it,
    by the export's own code, for a picture of it. The other pages are not changed, and
    nothing is checked or written.

    ``replacements``: those of the page's blocks, and those of images. An image that
    several pages show has its blocks on the first one, so some may not be here.
    """
    with mupdf_errors():
        model = read_pdf(data, ocr, only=number - 1)
        blocks = model.block_map()
        by_block: dict[str, list[Replacement]] = defaultdict(list)
        for replacement in replacements:
            if replacement.block_id in blocks:
                by_block[replacement.block_id].append(replacement)
            elif not replacement.block_id.startswith(IMAGE_BLOCK):
                raise DocumentError("the page does not read as it did")
        _redact(model, by_block, areas, blackout, only=number - 1)
        model.document.reload_page(model.document[number - 1])
        return model.document


# --- images on pages with text -------------------------------------------------------


def _rewrite_images(
    model: PdfModel, by_block: dict[str, list[Replacement]], blackout: bool
) -> tuple[int, int]:
    """Remove values from the image objects they were read from, and the metadata of
    the others; returns placeholders (drawn small, not drawn)."""
    blocks = model.block_map()
    images: dict[int, PdfImage] = {}
    edits: dict[int, list[ImageEdit]] = defaultdict(list)
    for block_id, replacements in by_block.items():
        block = blocks[block_id]
        if block.image is None or block.ocr is None:
            continue
        images[block.image.xref] = block.image
        edits[block.image.xref].extend(
            ImageEdit(block.ocr, r.start, r.end, r.text) for r in replacements
        )
    small = undrawable = 0
    for xref, image in images.items():
        try:
            picture = load_picture(model.document, image)
        except ImageError as error:  # it was decoded when read
            raise DocumentError("an image of the file cannot be decoded again") from error
        drawn_small, not_drawn = rewrite_picture(picture, edits[xref], blackout)
        write_picture(model.document, image, picture)
        small += drawn_small
        undrawable += not_drawn
    for xref, image in model.image_metadata.items():
        if xref not in images:
            remove_metadata(model.document, image)
    return small, undrawable


# --- redaction -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Drawing:
    """What to draw once the text under it is removed: a placeholder, or bars."""

    text: str
    first: TextChar
    length: float  # room along the writing direction
    bars: tuple[Any, ...] = ()  # blackout: one bar per line, gaps between words closed
    room: Any = None  # the first line's box, where a placeholder is written


def _plan_redaction(
    block: _Block, replacement: Replacement, blackout: bool, areas: list[Any]
) -> _Drawing | None:
    """Add the areas one replacement removes; returns what to draw in their place."""
    import pymupdf

    lines: dict[int, list[TextChar]] = defaultdict(list)
    start, end = _ocr_word_span(block, replacement.start, replacement.end)
    for char in block.chars[start:end]:
        if char is not None:
            lines[char.line].append(char)
    drawing = None
    bars = []
    for chars in lines.values():
        full = pymupdf.Rect()
        for char in chars:
            full |= pymupdf.Rect(char.box)
        if chars[0].ocr:
            # Pixels, not characters: the whole line of the value goes, with a margin.
            area = _grow(full, chars[0].rotate)
            areas.append(area)
            bars.append(area)
            if drawing is None:
                vertical = chars[0].rotate in (90, 270)
                drawing = _Drawing(
                    replacement.text,
                    chars[0],
                    full.height if vertical else full.width,
                    room=full,
                )
            continue
        if not chars[0].invisible:
            bars.append(_inset(full, chars[0].rotate, along=0.0))
        # One area per word: the spaces between stay, as removing a space also removes
        # the word spacing it carries and would shift the rest of the line.
        for word in _words(chars):
            area = pymupdf.Rect()
            for char in word:
                area |= _inset(pymupdf.Rect(char.box), char.rotate)
            areas.append(area)
        if drawing is None:
            vertical = chars[0].rotate in (90, 270)
            drawing = _Drawing(
                replacement.text,
                chars[0],
                full.height if vertical else full.width,
                room=full,
            )
    if drawing is not None and blackout:
        drawing = _Drawing("", drawing.first, drawing.length, tuple(bars))
    return drawing


def _outside(drawing: _Drawing, painted: list[Any]) -> _Drawing:
    """The drawing without what would be under an area painted over by hand."""
    import pymupdf

    cuts = [tuple(area) for area in painted]
    bars = tuple(
        pymupdf.Rect(piece) for bar in drawing.bars for piece in subtract(tuple(bar), cuts)
    )
    covered = drawing.room is not None and any(drawing.room.intersects(a) for a in painted)
    return replace(drawing, text="" if covered else drawing.text, bars=bars)


def _ocr_word_span(block: _Block, start: int, end: int) -> tuple[int, int]:
    """For OCR text, the span grown over punctuation stuck to it in the same word.

    An OCR word's box is shared evenly among its characters, so the edge between "123"
    and "," in "900101300123," is a guess: taking the comma too keeps the cut off the
    last digit. Letters and digits are never added.
    """
    chars = block.chars
    if not any(c is not None and c.ocr for c in chars[start:end]):
        return start, end

    def punctuation(position: int) -> bool:
        char = chars[position]
        return char is not None and not char.char.isspace() and not char.char.isalnum()

    while start > 0 and punctuation(start - 1):
        start -= 1
    while end < len(chars) and punctuation(end):
        end += 1
    return start, end


def _mark(page: Any, areas: list[Any]) -> None:
    """Mark the areas for redaction: their text and image pixels go, line art stays.

    One redaction annotation carries every area of the page as a quad: PyMuPDF names
    each new annotation by scanning all the others, so one annotation per word makes a
    dense page quadratic. MuPDF removes text and pixels by the quads, not the overall
    rectangle, so what lies between two areas stays (a test checks it).
    """
    import pymupdf
    from pymupdf import mupdf

    annot = page.add_redact_annot(areas[0], fill=False, cross_out=False)
    handle = annot.this
    # The areas are in unrotated page space, as add_redact_annot takes them: MuPDF maps
    # page space through the page's rotation, so it is set to 0 meanwhile, as there.
    rotation = page.rotation
    page.set_rotation(0)
    try:
        mupdf.pdf_clear_annot_quad_points(handle)
        whole = pymupdf.Rect()
        for area in areas:
            quad = mupdf.fz_quad_from_rect(mupdf.FzRect(*area))
            mupdf.pdf_add_annot_quad_point(handle, quad)
            whole |= area
        mupdf.pdf_set_annot_rect(handle, mupdf.FzRect(whole.x0, whole.y0, whole.x1, whole.y1))
        mupdf.pdf_update_annot(handle)
    finally:
        page.set_rotation(rotation)


def _words(chars: list[TextChar]) -> list[list[TextChar]]:
    words: list[list[TextChar]] = [[]]
    for char in chars:
        if char.char.isspace():
            if words[-1]:
                words.append([])
        else:
            words[-1].append(char)
    return [word for word in words if word]


def _draw(page: Any, drawing: _Drawing) -> tuple[int, int]:
    """Write a placeholder; returns (drawn too small, could not be drawn)."""
    import pymupdf

    for bar in drawing.bars:
        page.draw_rect(bar, color=None, fill=(0, 0, 0), overlay=True)
    text, first = drawing.text, drawing.first
    if not text:
        return 0, 0
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return 0, 1
    if first.rotate is None:
        return 0, 1
    width = pymupdf.get_text_length(text, fontname="helv", fontsize=1)
    size = min(first.size, _FILL * drawing.length / max(width, 1e-6))
    page.insert_text(
        first.origin,
        text,
        fontname="helv",
        fontsize=max(size, 1.0),
        rotate=first.rotate,
        render_mode=3 if first.invisible else 0,  # an OCR layer stays invisible
    )
    return int(size < MIN_FONT_SIZE), 0


def _constant(name: str) -> int:
    """A PyMuPDF constant its type stubs do not declare."""
    import pymupdf

    return int(getattr(pymupdf, name))


def _inset(box: Any, rotate: int | None, along: float = _INSET_X) -> Any:
    """The box minus a margin, more across the line than along it."""
    across = _INSET_Y
    if rotate in (90, 270):
        along, across = across, along
    width, height = box.width, box.height
    return type(box)(
        box.x0 + width * along,
        box.y0 + height * across,
        box.x1 - width * along,
        box.y1 - height * across,
    )


def _grow(box: Any, rotate: int | None) -> Any:
    """An OCR box plus a margin on every side, in proportion to the line height."""
    height = box.width if rotate in (90, 270) else box.height
    margin = height * _OCR_MARGIN
    return type(box)(box.x0 - margin, box.y0 - margin, box.x1 + margin, box.y1 + margin)


def _character_boxes(page: Any) -> list[tuple[float, float, float, float]]:
    """Where the page's characters are, spaces aside."""
    import pymupdf

    raw, _ = content_rawdict(page, pymupdf.TEXT_PRESERVE_LIGATURES)
    return [
        tuple(char["bbox"])
        for block in raw["blocks"]
        for line in block.get("lines", ())
        for span in line["spans"]
        for char in span["chars"]
        if not char["c"].isspace()
    ]


def failed_pdf_areas(output: SourceFile, areas: Sequence[PageArea]) -> list[int]:
    """The pages of an exported PDF where something is left under an area."""

    with mupdf_errors():
        document = open_pdf(output.data)
        try:
            # Hidden layers are checked too.
            if document.get_ocgs():
                document.set_layer(-1, on=list(document.get_ocgs()), off=[])
            return failed_areas(document, areas, _mark, _character_boxes)
        finally:
            document.close()


def _source_marks(pages: Sequence[Any]) -> dict[int, list[Any]]:
    """Per page, the areas of redaction marks the source left unapplied (unrotated)."""
    marks: dict[int, list[Any]] = defaultdict(list)
    for page in pages:
        if page.first_annot is None:
            continue
        for annot in page.annots():
            if annot.type[1] == "Redact":
                marks[page.number].append(annot.rect)
    return marks


def _kept_characters(
    model: PdfModel,
    by_block: dict[str, list[Replacement]],
    marks: dict[int, list[Any]],
    painted: dict[int, list[Any]],
) -> dict[int, list[Position]]:
    """Per page, the visible characters that must still be there, where they were.

    Text under the source's own redaction marks goes when they are applied, and a
    character an area painted over by hand touches goes with it.
    """
    import pymupdf

    kept: dict[int, list[Position]] = defaultdict(list)
    for block in model.blocks:
        if block.page is None:
            continue
        removed = [(r.start, r.end) for r in by_block.get(block.id, ())]
        for position, char in enumerate(block.chars):
            if char is None or char.char.isspace() or char.ocr:
                continue
            if any(s <= position < e for s, e in removed):
                continue
            x0, y0, x1, y1 = char.box
            centre = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if any(centre in mark for mark in marks.get(block.page, ())):
                continue
            if any(area.intersects(char.box) for area in painted.get(block.page, ())):
                continue
            kept[block.page].append((char.char, char.origin[0], char.origin[1]))
    return kept


def _changed_pages(data: bytes, expected: dict[int, list[Position]]) -> list[int]:
    """Pages where characters that should have stayed are gone or have moved."""
    import pymupdf

    document = open_pdf(data)
    try:
        changed = []
        for index, kept in sorted(expected.items()):
            raw, _ = content_rawdict(document[index], pymupdf.TEXT_PRESERVE_LIGATURES)
            now: dict[str, list[tuple[float, float]]] = defaultdict(list)
            for block in raw["blocks"]:
                for line in block.get("lines", ()):
                    for span in line["spans"]:
                        for char in span["chars"]:
                            now[char["c"]].append(char["origin"])
            if any(not _near(x, y, now.get(c, ())) for c, x, y in kept):
                changed.append(index + 1)
        return changed
    finally:
        document.close()


def _near(x: float, y: float, points: Any) -> bool:
    return any(abs(x - px) <= _TOLERANCE and abs(y - py) <= _TOLERANCE for px, py in points)


# --- document level ------------------------------------------------------------------


def _remove_identity(model: PdfModel) -> None:
    document = model.document
    metadata = dict(document.metadata or {})
    if metadata.get("author"):
        metadata["author"] = ""
        document.set_metadata(metadata)
    for page in document:
        for annotation in page.annots() or []:
            if annotation.type[1] in ("Link", "Widget", "Redact"):
                continue
            if annotation.info.get("title") not in ("", AUTHOR):
                annotation.set_info(title=AUTHOR)
                annotation.update()
    if document.get_xml_metadata():
        document.del_xml_metadata()


def _remove_thumbnails(model: PdfModel) -> None:
    document = model.document
    for page in document:
        if document.xref_get_key(page.xref, "Thumb")[0] != "null":
            document.xref_set_key(page.xref, "Thumb", "null")


def _restore_layers(model: PdfModel) -> None:
    if model.layers is not None:
        on, off = model.layers
        model.document.set_layer(-1, on=on, off=off)


def _warnings(small: int, undrawable: int, changed_pages: list[int]) -> list[ProcessingWarning]:
    warnings = []
    if small:
        warnings.append(
            ProcessingWarning(
                code="pdf_placeholder_small",
                count=small,
                message=f"{small} placeholder(s) had to be drawn smaller than "
                f"{MIN_FONT_SIZE:g} pt to fit the space of the removed text.",
            )
        )
    if undrawable:
        warnings.append(
            ProcessingWarning(
                code="pdf_replacement_not_drawn",
                count=undrawable,
                message=f"{undrawable} replacement text(s) could not be drawn (characters "
                "outside the built-in PDF font, or text that is neither horizontal nor "
                "vertical); the text was removed and the area left blank.",
            )
        )
    if changed_pages:
        pages = ", ".join(str(p) for p in changed_pages[:10])
        warnings.append(
            ProcessingWarning(
                code="pdf_layout_changed",
                pages=tuple(changed_pages),
                message=f"On page(s) {pages}, text next to removed values was removed or "
                "moved by the redaction. Check those pages.",
            )
        )
    return warnings
