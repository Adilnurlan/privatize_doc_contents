"""PDF, read with PyMuPDF.

What becomes a block (all of them are analyzed and can be anonymized):

* page text, one block per text block of PyMuPDF's layout analysis, the blocks of one
  paragraph put together (:mod:`engine.parsers.pdf_paragraphs`), lines joined by
  line breaks. Every character keeps its box: the exporter removes text with real
  redaction (``apply_redactions``), never by drawing over it. Invisible text (OCR
  layers, white text) and text in hidden layers is extracted like visible text;
* annotations: contents, subject; their authors are author blocks;
* form field values and tooltips;
* link targets (``mailto:``, URLs with personal data);
* bookmark (outline) titles;
* alternate text of tagged PDFs (``/Alt``, ``/ActualText``, ``/E``);
* document information: title, subject, keywords, creator and producer (which often
  carry the original file name); the author is an author block.

Scanned pages (images without a text layer) are read with OCR when an engine is
installed (ADR 0018): the page is rendered, its words become blocks whose characters
carry boxes on the page, so the exporter removes the image pixels under a value like
it removes text. Pages OCR is unsure about need the user's review (blocking warning).

Images on pages with text are read with OCR one by one, at their own resolution, and
values are removed from the image objects themselves (ADR 0019, :mod:`pdf_images`).
Their metadata (XMP, JPEG EXIF) is removed on export.

Not inspected, and blocking (decision 5 and 6): scanned pages when no OCR engine is
installed, text whose font has no character mapping (it extracts as U+FFFD), embedded
files, JavaScript, multimedia. Images OCR does not read (masks, images too large, or
no OCR engine) are reported as not inspected.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageLayout, PageSize
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.ocr.base import OcrEngine, OcrError, OcrSource, OcrWord
from engine.ocr.image_text import ImageCounts, metadata_warning, read_picture
from engine.ocr.images import ImageError, small_size
from engine.ocr.layout import OcrBlock
from engine.parsers.base import DocumentError, ParseResult, PasswordProtectedError, SourceFile
from engine.parsers.pdf_images import PdfImage, has_metadata, load_picture, page_images
from engine.parsers.pdf_paragraphs import join_lines
from engine.parsers.pdf_tables import (
    MOST_CROSSED,
    SNAP,
    PageTable,
    TableCell,
    find_cell,
    find_tables,
    ruled_lines,
)

__all__ = [
    "OcrSource",
    "PdfModel",
    "PdfParser",
    "TextChar",
    "mupdf_errors",
    "open_pdf",
    "open_shown",
    "read_pdf",
    "restore_layers",
]

MAX_PAGES = 5000
# A page with fewer extracted characters than this and with images is a scan.
SCANNED_MAX_CHARS = 20
# A page's text is unreadable (fonts without a character mapping) when many characters
# extract as U+FFFD, or when one letter makes up much of its letters: in real text no
# letter exceeds about 12% (Russian "о", English "e"), while a font whose glyphs cannot
# be mapped often extracts as one repeated letter.
UNREADABLE_SHARE = 0.1
REPEATED_LETTER_SHARE = 0.3
MIN_LETTERS = 20
REPLACEMENT_CHAR = "\ufffd"

# OCR (ADR 0018). Pages are rendered at this resolution: below about 250 dpi small print
# loses letters, above 300 recognition gets slower without getting better.
OCR_DPI = 300
# Larger pages are rendered at a lower resolution, to bound memory (A2 at 300 dpi).
OCR_MAX_PIXELS = 35_000_000
# When the output is checked, a page whose images cover this share of it is read with
# OCR even if it has text: a processed scan carries the drawn placeholders.
SCAN_COVERAGE = 0.5
# A rendered page with fewer dark pixels than this share is blank.
BLANK_DARK_SHARE = 0.0005

INFO_TEXT_FIELDS = ("title", "subject", "keywords", "creator", "producer")
IMAGE_BLOCK = "img"  # how the ids of blocks read from an image object begin
ALT_TEXT_KEYS = ("Alt", "ActualText", "E")
# Annotation types that carry a file, sound or video.
_EMBEDDING_ANNOTATIONS = frozenset({"FileAttachment", "Sound", "Movie", "RichMedia", "Screen"})


@dataclass(frozen=True, slots=True)
class TextChar:
    """A character of page text, in unrotated page coordinates: the space extraction,
    redaction areas and inserted text all use, whatever the page's rotation."""

    char: str
    box: tuple[float, float, float, float]
    line: int  # number of the line within the page, to join boxes line by line
    origin: tuple[float, float]  # baseline start
    size: float  # font size
    # Writing direction as a page rotation (0, 90, 180, 270); None if not axis-aligned.
    rotate: int | None
    invisible: bool = False  # drawn in render mode 3 (OCR layers)
    # Read by OCR from the page image: the box is where the pixels are, and there is no
    # text to remove, only pixels.
    ocr: bool = False


Setter = Callable[[str], None]


@dataclass
class _Block:
    id: str
    kind: BlockKind
    text: str
    origin: BlockOrigin
    page: int | None = None  # page index (0-based) for page text
    chars: list[TextChar | None] = field(default_factory=list)  # None for separators
    setter: Setter | None = None  # for values: writes the new value
    author: bool = False
    # Text read with OCR from an image object of a page with text: the image and the
    # OCR paragraph, whose boxes are in the image's pixels.
    image: PdfImage | None = None
    ocr: OcrBlock | None = None


@dataclass
class PdfModel:
    document: Any  # pymupdf.Document
    blocks: list[_Block] = field(default_factory=list)
    warnings: list[ProcessingWarning] = field(default_factory=list)
    # What the file says of its layers, taken out while it is read and put back on save.
    layers: str | None = None
    image_counts: ImageCounts = field(default_factory=ImageCounts)
    # Images whose metadata is removed on export, by xref.
    image_metadata: dict[int, PdfImage] = field(default_factory=dict)
    _ids: set[str] = field(default_factory=set, repr=False)
    _images_read: set[int] = field(default_factory=set, repr=False)
    _metadata_checked: set[int] = field(default_factory=set, repr=False)

    def block_map(self) -> dict[str, _Block]:
        return {block.id: block for block in self.blocks}

    def add(self, block: _Block) -> None:
        if not block.text.strip():
            return
        if block.id in self._ids:
            raise DocumentError(f"the file has two elements at the same place ({block.id})")
        self._ids.add(block.id)
        self.blocks.append(block)

    def add_value(
        self,
        block_id: str,
        kind: BlockKind,
        value: str | None,
        setter: Setter,
        origin: BlockOrigin,
        *,
        author: bool = False,
    ) -> None:
        if value:
            self.add(_Block(block_id, kind, value, origin, setter=setter, author=author))


@contextmanager
def mupdf_errors() -> Iterator[None]:
    """MuPDF's errors on a damaged file, raised anywhere while reading it, as a document
    error: found by the fuzzer (ADR 0023). OCR's own errors are left alone."""
    import pymupdf

    try:
        yield
    except (DocumentError, OcrError):
        raise
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
        # PyMuPDF raises ValueError too, on a damaged file: an outline entry pointing
        # past the last page, a document left with no page.
        raise DocumentError("the PDF is damaged: part of it cannot be read") from error


def open_pdf(data: bytes) -> Any:
    import pymupdf

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:  # MuPDF raises its own error types
        raise DocumentError("the file is not a readable PDF") from error
    if document.needs_pass:
        document.close()
        raise PasswordProtectedError(
            "password-protected PDF: not supported. Remove the password first."
        )
    if document.page_count > MAX_PAGES:
        document.close()
        raise DocumentError(f"the PDF has more than {MAX_PAGES} pages")
    if document.is_repaired:
        pass  # MuPDF repaired a damaged file; what it reads is what is checked
    return document


def open_shown(data: bytes) -> tuple[Any, str | None]:
    """The PDF with everything in its layers (optional content) shown, hidden or not, and
    what :func:`restore_layers` puts back.

    MuPDF decides what is shown when it opens a file, and switching layers on afterwards
    changes nothing (PyMuPDF's ``set_layer`` only writes it down). Nor would all layers
    on be enough: content can be shown just while a layer is off. So the file is opened
    again without its list of layers, and all of it is then plain content.
    """
    import pymupdf

    document = open_pdf(data)
    catalog = document.pdf_catalog()
    kind, layers = document.xref_get_key(catalog, "OCProperties")
    if kind == "null":
        return document, None
    try:
        document.xref_set_key(catalog, "OCProperties", "null")
        shown = document.tobytes(encryption=pymupdf.mupdf.PDF_ENCRYPT_KEEP)
    except Exception as error:  # MuPDF raises its own error types
        raise DocumentError("the layers of the PDF cannot be read") from error
    finally:
        document.close()
    return open_pdf(shown), str(layers)


def restore_layers(document: Any, layers: str | None) -> None:
    """Put back what :func:`open_shown` took out: it holds again once the file is saved."""
    if layers is not None:
        document.xref_set_key(document.pdf_catalog(), "OCProperties", layers)


def read_pdf(
    data: bytes,
    ocr: OcrSource | None = None,
    *,
    output: bool = False,
    only: int | None = None,
) -> PdfModel:
    """Read a PDF; scanned pages are read with the engine ``ocr`` gives, if any (it is
    asked only when there is a scanned page).

    ``output``: the file is an exported one being checked, so pages that look like scans
    are read with OCR even when they have some text (the placeholders drawn on them).

    ``only``: one page (from 0), without what belongs to the whole document.
    """
    document, layers = open_shown(data)
    model = PdfModel(document, layers=layers)
    if layers is not None:
        model.warnings.append(_layers_warning())
    counts = _Counts()
    if only is not None:
        _read_page(model, only, counts, ocr, output)
        return model
    for index in range(document.page_count):
        _read_page(model, index, counts, ocr, output)
    _read_outline(model)
    _read_alt_texts(model)
    _read_info(model)
    counts.embedded += document.embfile_count()
    counts.javascript = _has_javascript(document)
    _warnings(model, counts)
    return model


@dataclass
class _Counts:
    scanned: list[int] = field(default_factory=list)  # not read: no OCR engine
    ocr_pages: list[int] = field(default_factory=list)
    ocr_unsure: list[int] = field(default_factory=list)
    ocr_failed: list[int] = field(default_factory=list)
    ocr_engine: str = ""
    unreadable: list[int] = field(default_factory=list)
    embedded: int = 0
    javascript: bool = False
    annotations: int = 0
    widgets: int = 0
    redactions: int = 0
    invisible: bool = False


def _layers_warning() -> ProcessingWarning:
    return ProcessingWarning(
        code="pdf_layers",
        message="The PDF has layers (optional content). Text in hidden layers is "
        "analyzed and anonymized like visible text; layers keep their visibility.",
    )


# --- pages ---------------------------------------------------------------------------


def _read_page(
    model: PdfModel, index: int, counts: _Counts, ocr: OcrSource | None, output: bool
) -> None:
    import pymupdf

    page = model.document[index]
    number = index + 1
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    raw, invisible = content_rawdict(page, flags)
    total = unreadable = 0
    letters: Counter[str] = Counter()
    line_number = 0
    paragraphs: list[tuple[int, list[list[TextChar]]]] = []  # block number, its lines
    for block_number, block in enumerate(raw["blocks"], 1):
        if block.get("type") != 0:
            continue
        lines: list[list[TextChar]] = []
        for line in block["lines"]:
            chars: list[TextChar] = []
            line_number += 1
            rotate = _DIRECTIONS.get((round(line["dir"][0]), round(line["dir"][1])))
            if rotate is not None and abs(abs(line["dir"][0]) + abs(line["dir"][1]) - 1) > 1e-3:
                rotate = None
            for span in line["spans"]:
                for char in span["chars"]:
                    value = char["c"]
                    chars.append(
                        TextChar(
                            value,
                            tuple(char["bbox"]),
                            line_number,
                            tuple(char["origin"]),
                            float(span["size"]),
                            rotate,
                            _inside(char["origin"], invisible),
                        )
                    )
                    total += 1
                    unreadable += value == REPLACEMENT_CHAR
                    if value.isalpha():
                        letters[value.casefold()] += 1
            lines.append(chars)
        paragraphs.append((block_number, lines))
    _add_page_text(model, page, index, paragraphs)
    images = page_images(page)
    for image in images:
        if image.xref not in model._metadata_checked:
            model._metadata_checked.add(image.xref)
            if has_metadata(model.document, image):
                model.image_metadata[image.xref] = image
    scanned = total < SCANNED_MAX_CHARS and bool(images)
    if output and not scanned and images:
        scanned = _image_coverage(page) >= SCAN_COVERAGE
    engine = ocr() if scanned and ocr is not None else None
    if engine is not None:
        _read_ocr(model, page, index, engine, counts)
    elif scanned:
        counts.scanned.append(number)
    else:
        _read_images(model, images, number, ocr)
    if _unreadable(total, unreadable, letters):
        counts.unreadable.append(number)
    counts.invisible |= bool(invisible)
    _read_annotations(model, page, number, counts)
    _read_widgets(model, page, number, counts)
    _read_links(model, page, number)


def _add_page_text(
    model: PdfModel,
    page: Any,
    index: int,
    paragraphs: list[tuple[int, list[list[TextChar]]]],
) -> None:
    """The text of a page as blocks: the cells of its tables (ADR 0034), each table where
    its first word was, and MuPDF's blocks without them."""
    number = index + 1
    tables = _page_tables(page) if paragraphs else []
    words = [w for _, lines in paragraphs for line in lines for w in _words(line)]
    tables = _true_tables(tables, words)
    in_cells: dict[int, dict[TableCell, list[list[TextChar]]]] = {}
    pieces: list[int | _Block] = []  # a table's number, or a paragraph
    # MuPDF's blocks since the last table, without the words in cells.
    between: list[tuple[int, list[list[TextChar]]]] = []

    def close() -> None:
        for block_number, lines in join_lines(between):
            text, chars = _text_of(lines)
            pieces.append(
                _Block(
                    f"p{number}#b{block_number}",
                    BlockKind.PARAGRAPH,
                    text,
                    BlockOrigin(page=number),
                    page=index,
                    chars=chars,
                )
            )
        between.clear()

    for block_number, lines in paragraphs:
        outside: list[list[TextChar]] = []
        for line in lines:
            rest: list[TextChar] = []
            before: list[TextChar] | None = None  # where the line's last word went
            for word in _words(line):
                found = find_cell(tables, *_middle(word)) if tables else None
                if found is None:
                    rest += word
                    before = None
                    continue
                table, cell = found
                if table not in in_cells:
                    in_cells[table] = {}
                    close()
                    pieces.append(table)
                fragments = in_cells[table].setdefault(cell, [])
                if before is None or not fragments or fragments[-1] is not before:
                    before = []
                    fragments.append(before)
                before += word
            if rest or not line:
                outside.append(rest)
        between.append((block_number, outside))
    close()
    for piece in pieces:
        if isinstance(piece, _Block):
            model.add(piece)
            continue
        name = f"p{number}t{piece + 1}"
        for cell in tables[piece].cells:
            text, chars = _text_of(_in_reading_order(in_cells[piece].get(cell, [])))
            model.add(
                _Block(
                    f"{name}r{cell.row}c{cell.column}",
                    BlockKind.TABLE_CELL,
                    text,
                    BlockOrigin(
                        page=number,
                        table=name,
                        row=cell.row,
                        column=cell.column,
                        row_span=cell.row_span if cell.row_span > 1 else None,
                        column_span=cell.column_span if cell.column_span > 1 else None,
                    ),
                    page=index,
                    chars=chars,
                )
            )


def _page_tables(page: Any) -> list[PageTable]:
    """The tables drawn on a page, where its characters are: on the unrotated page."""
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        return find_tables(*ruled_lines(page.get_cdrawings()))
    finally:
        if rotation:
            page.set_rotation(rotation)


def _words(line: list[TextChar]) -> list[list[TextChar]]:
    """The words of a line, each with the spaces after it; the first one also with those
    before it. A word is never cut between two cells."""
    words: list[list[TextChar]] = []
    for char in line:
        starts = not char.char.isspace() and words and words[-1][-1].char.isspace()
        if not words or (starts and any(not c.char.isspace() for c in words[-1])):
            words.append([])
        words[-1].append(char)
    return words


def _word_box(word: list[TextChar]) -> tuple[float, float, float, float]:
    boxes = [c.box for c in word if not c.char.isspace()] or [c.box for c in word]
    x0, y0, x1, y1 = zip(*boxes, strict=True)
    return min(x0), min(y0), max(x1), max(y1)


def _middle(word: list[TextChar]) -> tuple[float, float]:
    x0, y0, x1, y1 = _word_box(word)
    return (x0 + x1) / 2, (y0 + y1) / 2


def _true_tables(tables: list[PageTable], words: list[list[TextChar]]) -> list[PageTable]:
    """Without the grids whose lines run through words: those are drawings, and their
    lines would part a value."""
    if not tables:
        return []
    inside, crossed = [0] * len(tables), [0] * len(tables)
    for word in words:
        found = find_cell(tables, *_middle(word))
        if found is None or (word[0].char.isspace() and len(word) == 1):
            continue
        table, cell = found
        inside[table] += 1
        upright = word[0].rotate in (90, 270)
        box = _word_box(word)
        start, end = box[upright], box[upright + 2]
        # Borders are drawn over the blank edge of a letter's box.
        slack = max(SNAP, word[0].size / 3)
        if cell.box[upright] - start > slack or end - cell.box[upright + 2] > slack:
            crossed[table] += 1
    return [t for t, n, c in zip(tables, inside, crossed, strict=True) if c <= n * MOST_CROSSED]


def _in_reading_order(lines: list[list[TextChar]]) -> list[list[TextChar]]:
    """The lines of a cell from the top; as they come if the text is turned."""
    if any(line[0].rotate != 0 for line in lines):
        return lines
    ordered = sorted(lines, key=lambda line: line[0].origin[1])
    result: list[list[TextChar]] = []
    row: list[list[TextChar]] = []  # pieces of one line, from the left
    for line in ordered:
        if row and line[0].origin[1] - row[0][0].origin[1] > line[0].size / 3:
            result += sorted(row, key=lambda piece: piece[0].origin[0])
            row = []
        row.append(line)
    return result + sorted(row, key=lambda piece: piece[0].origin[0])


def _text_of(lines: list[list[TextChar]]) -> tuple[str, list[TextChar | None]]:
    text: list[str] = []
    chars: list[TextChar | None] = []
    for number, line in enumerate(lines):
        if number:
            text.append("\n")
            chars.append(None)
        text += [c.char for c in line]
        chars += line
    return "".join(text), chars


def _read_images(
    model: PdfModel, images: list[PdfImage], number: int, ocr: OcrSource | None
) -> None:
    """Read each image object once with OCR; its paragraphs become image text blocks."""
    counts = model.image_counts
    for image in images:
        if image.xref in model._images_read:
            continue
        model._images_read.add(image.xref)
        if small_size(image.width, image.height):
            counts.small += 1
            continue
        engine = ocr() if ocr is not None else None
        if engine is None:
            counts.not_read += 1
            continue
        try:
            picture = load_picture(model.document, image)
        except ImageError:
            counts.not_read += 1
            continue
        for block in read_picture(picture, engine, counts) or ():
            model.add(
                _Block(
                    f"{IMAGE_BLOCK}{image.xref}#ocr{block.number}",
                    BlockKind.IMAGE_TEXT,
                    block.text,
                    BlockOrigin(page=number),
                    image=image,
                    ocr=block,
                )
            )


def _image_coverage(page: Any) -> float:
    """Share of the page covered by images (overlaps counted twice, capped at 1)."""
    import pymupdf

    area = abs(page.rect)
    if not area:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        covered += abs(pymupdf.Rect(info["bbox"]) & page.rect)
    return min(covered / area, 1.0)


def _read_ocr(model: PdfModel, page: Any, index: int, ocr: OcrEngine, counts: _Counts) -> None:
    """Render the page as shown, read it with OCR, add its text blocks.

    Annotations are not rendered: they are read and rewritten through their own values.
    Word boxes are mapped from image pixels to unrotated page space, where redaction
    areas are given. A word's box is shared evenly among its characters.
    """
    import pymupdf

    number = index + 1
    zoom = min(OCR_DPI / 72, (OCR_MAX_PIXELS / max(abs(page.rect), 1.0)) ** 0.5)
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, annots=False
    )
    counts.ocr_engine = ocr.name
    try:
        result = ocr.recognize(pixmap.tobytes("png"))
    except OcrError:
        counts.ocr_failed.append(number)
        return
    counts.ocr_pages.append(number)
    if not result.words:
        if not _blank(pixmap.samples):
            counts.ocr_unsure.append(number)
        return
    if result.unsure:
        counts.ocr_unsure.append(number)
    scale_x = page.rect.width / result.width
    scale_y = page.rect.height / result.height
    to_page = pymupdf.Matrix(scale_x, scale_y) * page.derotation_matrix
    rotate = page.rotation if page.rotation in (0, 90, 180, 270) else None
    blocks: dict[int, list[OcrWord]] = {}
    for word in result.words:
        blocks.setdefault(word.block, []).append(word)
    for block_number, words in blocks.items():
        text, chars = _ocr_block(words, to_page, scale_y, rotate)
        model.add(
            _Block(
                f"p{number}#ocr{block_number}",
                BlockKind.PARAGRAPH,
                text,
                BlockOrigin(page=number),
                page=index,
                chars=chars,
            )
        )


def _ocr_block(
    words: list[OcrWord], to_page: Any, scale: float, rotate: int | None
) -> tuple[str, list[TextChar | None]]:
    text: list[str] = []
    chars: list[TextChar | None] = []
    previous: OcrWord | None = None
    for word in words:
        x0, y0, x1, y1 = word.box
        if previous is not None:
            if word.line != previous.line:
                text.append("\n")
                chars.append(None)
            else:
                gap = (previous.box[2], y0, max(x0, previous.box[2]), y1)
                text.append(" ")
                chars.append(_ocr_char(" ", gap, to_page, scale, word.line, rotate))
        width = (x1 - x0) / max(len(word.text), 1)
        for position, char in enumerate(word.text):
            left = x0 + position * width
            text.append(char)
            chars.append(
                _ocr_char(char, (left, y0, left + width, y1), to_page, scale, word.line, rotate)
            )
        previous = word
    return "".join(text), chars


def _ocr_char(
    char: str,
    box: tuple[float, float, float, float],
    to_page: Any,
    scale: float,
    line: int,
    rotate: int | None,
) -> TextChar:
    import pymupdf

    x0, y0, x1, y1 = box
    height = y1 - y0
    rect = pymupdf.Rect(x0, y0, x1, y1) * to_page
    origin = pymupdf.Point(x0, y1 - 0.2 * height) * to_page
    return TextChar(
        char,
        (rect.x0, rect.y0, rect.x1, rect.y1),
        line,
        (origin.x, origin.y),
        height * scale,
        rotate,
        ocr=True,
    )


def _blank(samples: bytes) -> bool:
    """Whether a greyscale rendering has (almost) no dark pixels."""
    dark = len(samples) - len(samples.translate(None, bytes(range(128))))
    return dark <= BLANK_DARK_SHARE * len(samples)


# Line direction (cos, sin) -> rotation for inserted text, as PyMuPDF counts it.
_DIRECTIONS = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}


def content_rawdict(page: Any, flags: int) -> tuple[dict[str, Any], list[Any]]:
    """Characters of the page's own content, without annotations and form fields, and
    the boxes of its invisible text.

    ``page.get_text`` also runs annotation appearances; their text is read and rewritten
    through the annotations instead, and redaction would not remove it anyway. Like
    PyMuPDF, extraction runs on the unrotated page.
    """
    import weakref

    import pymupdf

    mupdf = pymupdf.mupdf
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        fz_page = page.this if isinstance(page.this, mupdf.FzPage) else page.this.super()
        stext = mupdf.FzStextPage(mupdf.fz_bound_page(fz_page))
        device = mupdf.fz_new_stext_device(stext, mupdf.FzStextOptions(flags))
        mupdf.fz_run_page_contents(fz_page, device, mupdf.FzMatrix(), mupdf.FzCookie())
        mupdf.fz_close_device(device)
        invisible = [
            pymupdf.Rect(span["bbox"]) for span in page.get_texttrace() if span.get("type") == 3
        ]
    finally:
        if rotation:
            page.set_rotation(rotation)
    textpage = pymupdf.TextPage(stext)
    textpage.parent = weakref.proxy(page)
    result: dict[str, Any] = page.get_text("rawdict", textpage=textpage, flags=flags)
    return result, invisible


def _inside(point: tuple[float, float], boxes: list[Any]) -> bool:
    x, y = point
    return any(b.x0 - 0.5 <= x <= b.x1 + 0.5 and b.y0 - 0.5 <= y <= b.y1 + 0.5 for b in boxes)


def _unreadable(total: int, replacement: int, letters: Counter[str]) -> bool:
    if total and replacement / total > UNREADABLE_SHARE:
        return True
    count = sum(letters.values())
    return count >= MIN_LETTERS and max(letters.values()) / count > REPEATED_LETTER_SHARE


def _read_annotations(model: PdfModel, page: Any, number: int, counts: _Counts) -> None:
    for annotation_number, annotation in enumerate(page.annots() or [], 1):
        kind = annotation.type[1]
        if kind == "Redact":
            counts.redactions += 1
        if kind in _EMBEDDING_ANNOTATIONS:
            counts.embedded += 1
        if kind in ("Link", "Widget"):
            continue
        counts.annotations += 1
        info = annotation.info
        base = f"p{number}#annot{annotation_number}"
        origin = BlockOrigin(page=number, field="annotation")
        xref = annotation.xref
        for key, kind_of in (("content", BlockKind.COMMENT), ("subject", BlockKind.COMMENT)):
            model.add_value(
                f"{base}.{key}",
                kind_of,
                info.get(key),
                _annotation_setter(model, number - 1, xref, key),
                origin,
            )
        model.add_value(
            f"{base}.title",
            BlockKind.AUTHOR,
            info.get("title"),
            _annotation_setter(model, number - 1, xref, "title"),
            BlockOrigin(page=number, field="annotation author"),
            author=True,
        )


def _annotation_setter(model: PdfModel, page_index: int, xref: int, key: str) -> Setter:
    def setter(value: str) -> None:
        page = model.document[page_index]
        annotation = page.load_annot(xref)
        annotation.set_info(**{key: value})
        if key == "content":  # rich-text copy of the contents
            model.document.xref_set_key(xref, "RC", "null")
        annotation.update()

    return setter


def _read_widgets(model: PdfModel, page: Any, number: int, counts: _Counts) -> None:
    for widget_number, widget in enumerate(page.widgets() or [], 1):
        counts.widgets += 1
        base = f"p{number}#field{widget_number}"
        origin = BlockOrigin(page=number, field="form field")
        xref = widget.xref
        value = widget.field_value
        if isinstance(value, str):
            model.add_value(
                f"{base}.value",
                BlockKind.OTHER_TEXT,
                value,
                _widget_setter(model, number - 1, xref, "field_value"),
                origin,
            )
        model.add_value(
            f"{base}.label",
            BlockKind.ALT_TEXT,
            widget.field_label,
            _widget_setter(model, number - 1, xref, "field_label"),
            origin,
        )


def _widget_setter(model: PdfModel, page_index: int, xref: int, attribute: str) -> Setter:
    def setter(value: str) -> None:
        page = model.document[page_index]
        for widget in page.widgets() or []:
            if widget.xref == xref:
                setattr(widget, attribute, value)
                widget.update()
                return
        raise DocumentError("a form field changed since the file was parsed")

    return setter


def _read_links(model: PdfModel, page: Any, number: int) -> None:
    for link_number, link in enumerate(page.get_links(), 1):
        uri = link.get("uri")
        if uri:
            model.add_value(
                f"p{number}#link{link_number}",
                BlockKind.HYPERLINK,
                uri,
                _link_setter(model, number - 1, link_number - 1),
                BlockOrigin(page=number, field="link"),
            )


def _link_setter(model: PdfModel, page_index: int, position: int) -> Setter:
    def setter(value: str) -> None:
        page = model.document[page_index]
        link = page.get_links()[position]
        link["uri"] = value
        page.update_link(link)

    return setter


# --- document level ------------------------------------------------------------------


def _read_outline(model: PdfModel) -> None:
    toc = model.document.get_toc(simple=False)
    for number, entry in enumerate(toc, 1):
        model.add_value(
            f"outline#{number}",
            BlockKind.OTHER_TEXT,
            entry[1],
            _outline_setter(model, number - 1),
            BlockOrigin(field="bookmark"),
        )


def _outline_setter(model: PdfModel, position: int) -> Setter:
    def setter(value: str) -> None:
        document = model.document
        toc = document.get_toc(simple=False)
        toc[position][1] = value
        document.set_toc(toc)

    return setter


def _read_alt_texts(model: PdfModel) -> None:
    document = model.document
    for xref in range(1, document.xref_length()):
        for key in ALT_TEXT_KEYS:
            kind, value = _key(document, xref, key)
            if kind == "string" and value:
                model.add_value(
                    f"obj{xref}#{key}",
                    BlockKind.ALT_TEXT,
                    value,
                    _object_setter(model, xref, key),
                    BlockOrigin(field="alternate text"),
                )


def _object_setter(model: PdfModel, xref: int, key: str) -> Setter:
    def setter(value: str) -> None:
        import pymupdf

        model.document.xref_set_key(xref, key, pymupdf.get_pdf_str(value))

    return setter


def _read_info(model: PdfModel) -> None:
    metadata = model.document.metadata or {}
    for key in INFO_TEXT_FIELDS:
        model.add_value(
            f"info#{key}",
            BlockKind.METADATA,
            metadata.get(key),
            _info_setter(model, key),
            BlockOrigin(field=f"info:{key}"),
        )
    model.add_value(
        "info#author",
        BlockKind.AUTHOR,
        metadata.get("author"),
        _info_setter(model, "author"),
        BlockOrigin(field="info:author"),
        author=True,
    )


def _info_setter(model: PdfModel, key: str) -> Setter:
    def setter(value: str) -> None:
        metadata = dict(model.document.metadata or {})
        metadata[key] = value
        model.document.set_metadata(metadata)

    return setter


def _has_javascript(document: Any) -> bool:
    for xref in range(1, document.xref_length()):
        if _key(document, xref, "JS")[0] != "null":
            return True
        if _key(document, xref, "S") == ("name", "/JavaScript"):
            return True
    return False


def _key(document: Any, xref: int, key: str) -> tuple[str, str]:
    """An object's dictionary entry as (type, value); ("null", "null") if unreadable."""
    try:
        kind, value = document.xref_get_key(xref, key)
    except (RuntimeError, ValueError):  # a damaged or free object
        return "null", "null"
    return str(kind), str(value)


# --- warnings ------------------------------------------------------------------------


def _pages(numbers: list[int]) -> str:
    shown = ", ".join(str(n) for n in numbers[:10])
    return shown + (", ..." if len(numbers) > 10 else "")


def _warnings(model: PdfModel, counts: _Counts) -> None:
    add = model.warnings.append
    if counts.scanned:
        add(
            ProcessingWarning(
                code="pdf_scanned_pages",
                pages=tuple(counts.scanned),
                message=f"Page(s) {_pages(counts.scanned)} are scanned images without a text "
                "layer. Their text cannot be detected or removed: no OCR engine is "
                "installed. Export is refused unless unsupported content is explicitly "
                "allowed; those pages are then kept unchanged.",
                blocking=True,
            )
        )
    if counts.ocr_pages:
        add(
            ProcessingWarning(
                code="pdf_ocr_pages",
                pages=tuple(counts.ocr_pages),
                message=f"Page(s) {_pages(counts.ocr_pages)} are scanned images; their text "
                f"was read with OCR ({counts.ocr_engine}). Values found in it are removed "
                "from the image itself. OCR can misread or miss text: check these pages.",
            )
        )
    if counts.ocr_unsure:
        add(
            ProcessingWarning(
                code="pdf_ocr_low_confidence",
                pages=tuple(counts.ocr_unsure),
                message=f"OCR is unsure of the text on page(s) {_pages(counts.ocr_unsure)} "
                "(poor scan, handwriting or an unsupported script), so personal data on "
                "them may be missed. Check those pages yourself: export is refused until "
                "you confirm that you have.",
                blocking=True,
            )
        )
    if counts.ocr_failed:
        add(
            ProcessingWarning(
                code="pdf_ocr_failed",
                pages=tuple(counts.ocr_failed),
                message=f"OCR failed on page(s) {_pages(counts.ocr_failed)}: their text "
                "cannot be detected or removed. Export is refused unless unsupported content "
                "is explicitly allowed; those pages are then kept unchanged.",
                blocking=True,
            )
        )
    if counts.unreadable:
        add(
            ProcessingWarning(
                code="pdf_unreadable_text",
                pages=tuple(counts.unreadable),
                message=f"Text on page(s) {_pages(counts.unreadable)} uses fonts without a "
                "character mapping and cannot be read, so personal data in it cannot be "
                "found. Export is refused unless unsupported content is explicitly allowed.",
                blocking=True,
            )
        )
    if counts.embedded:
        add(
            ProcessingWarning(
                code="embedded_content",
                count=counts.embedded,
                message=f"{counts.embedded} embedded file(s) or media cannot be inspected. "
                "Export is refused unless unsupported content is explicitly allowed; they "
                "are then kept unchanged.",
                blocking=True,
            )
        )
    if counts.javascript:
        add(
            ProcessingWarning(
                code="pdf_javascript",
                message="The PDF contains JavaScript, which cannot be inspected. Export is "
                "refused unless unsupported content is explicitly allowed; it is then kept "
                "unchanged.",
                blocking=True,
            )
        )
    model.warnings.extend(model.image_counts.warnings())
    if model.image_metadata:
        add(metadata_warning(len(model.image_metadata)))
    if counts.invisible:
        add(
            ProcessingWarning(
                code="pdf_invisible_text",
                message="The PDF has invisible text (for example an OCR layer). It is "
                "analyzed and removed like visible text.",
            )
        )
    if counts.annotations:
        add(
            ProcessingWarning(
                code="pdf_annotations",
                count=counts.annotations,
                message=f"{counts.annotations} annotation(s) are analyzed and anonymized; "
                "their authors are replaced by 'Author'.",
            )
        )
    if counts.redactions:
        add(
            ProcessingWarning(
                code="pdf_pending_redactions",
                count=counts.redactions,
                message=f"The PDF has {counts.redactions} redaction mark(s) that were never "
                "applied: the text under them is still in the file. They are applied on "
                "export.",
            )
        )
    add(
        ProcessingWarning(
            code="pdf_identity_removed",
            message="The author, annotation authors, XMP metadata and page thumbnails are "
            "removed on export; the file is rewritten without its edit history.",
        )
    )


# --- parser --------------------------------------------------------------------------


def to_document(source: SourceFile, model: PdfModel) -> DocumentIR:
    return DocumentIR(
        format=DocumentFormat.PDF,
        source_name=source.name,
        source_sha256=source.sha256,
        blocks=tuple(
            TextBlock(id=b.id, kind=b.kind, text=b.text, origin=b.origin) for b in model.blocks
        ),
    )


def page_layout(model: PdfModel) -> PageLayout:
    """Where the page text is, on the pages as shown."""
    import pymupdf

    pages = list(model.document)
    layout = PageLayout(tuple(PageSize(p.rect.width, p.rect.height) for p in pages))
    for block in model.blocks:
        number = block.origin.page
        if number is None:
            continue
        page = pages[number - 1]
        width, height = max(page.rect.width, 1e-6), max(page.rect.height, 1e-6)
        shown = page.rotation_matrix * pymupdf.Matrix(1 / width, 1 / height)
        if block.image is not None and block.ocr is not None:
            # Boxes in the image's pixels, through where the page first shows it.
            placed = page.get_image_rects(block.image.xref, transform=True)
            if not placed:
                continue
            to_page = pymupdf.Matrix(1 / block.image.width, 1 / block.image.height) * placed[0][1]
            characters = zip(block.ocr.boxes, block.ocr.lines, strict=True)
            matrix = to_page * shown
        elif block.page is not None:
            characters = (  # type: ignore[assignment]
                (None, 0) if c is None else (c.box, c.line) for c in block.chars
            )
            matrix = shown
        else:
            continue
        layout.add(
            block.id,
            number,
            (
                (None if box is None else _transformed(box, matrix), line)
                for box, line in characters
            ),
        )
    return layout


def _transformed(
    box: tuple[float, float, float, float], matrix: Any
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    a, b, c, d, e, f = matrix
    xs = (x0 * a + y0 * c + e, x1 * a + y1 * c + e, x1 * a + y0 * c + e, x0 * a + y1 * c + e)
    ys = (x0 * b + y0 * d + f, x1 * b + y1 * d + f, x1 * b + y0 * d + f, x0 * b + y1 * d + f)
    return min(xs), min(ys), max(xs), max(ys)


class PdfParser:
    """``ocr`` gives the OCR engine for scanned pages, or None when none is installed;
    it is asked only when a document has a scanned page."""

    def __init__(self, ocr: OcrSource | None = None) -> None:
        self._ocr = ocr

    def parse(self, source: SourceFile) -> ParseResult:
        with mupdf_errors():
            model = read_pdf(source.data, self._ocr)
            try:
                return ParseResult(
                    to_document(source, model), list(model.warnings), page_layout(model)
                )
            finally:
                model.document.close()

    def surfaces(self, source: SourceFile) -> list[str]:
        """Everything readable from the output: blocks, plain page text, XMP, file names."""
        if source.data.count(b"%%EOF") > 1:
            raise DocumentError("the output keeps incremental updates")
        with mupdf_errors():
            model = read_pdf(source.data, self._ocr, output=True)
            document = model.document
            try:
                surfaces = [b.text for b in model.blocks]
                surfaces.extend(page.get_text() for page in document)
                surfaces.append(document.get_xml_metadata() or "")
                surfaces.extend(document.embfile_names())
                return surfaces
            finally:
                document.close()
