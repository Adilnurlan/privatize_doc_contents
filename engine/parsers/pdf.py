"""PDF, read with PyMuPDF.

What becomes a block (all of them are analyzed and can be anonymized):

* page text, one block per text block of PyMuPDF's layout analysis, lines joined by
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

Not inspected, and blocking (decision 5 and 6): scanned pages (images without a text
layer, OCR is Phase 4), text whose font has no character mapping (it extracts as
U+FFFD), embedded files, JavaScript, multimedia. Images are reported as not inspected.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.parsers.base import DocumentError, ParseResult, SourceFile

__all__ = ["PdfModel", "PdfParser", "TextChar", "open_pdf", "read_pdf"]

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

INFO_TEXT_FIELDS = ("title", "subject", "keywords", "creator", "producer")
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


@dataclass
class PdfModel:
    document: Any  # pymupdf.Document
    blocks: list[_Block] = field(default_factory=list)
    warnings: list[ProcessingWarning] = field(default_factory=list)
    # Layer configuration as found: (on, off) lists of OCG xrefs, restored on save.
    layers: tuple[list[int], list[int]] | None = None
    _ids: set[str] = field(default_factory=set, repr=False)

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


def open_pdf(data: bytes) -> Any:
    import pymupdf

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:  # MuPDF raises its own error types
        raise DocumentError("the file is not a readable PDF") from error
    if document.needs_pass:
        document.close()
        raise DocumentError("password-protected PDF: not supported. Remove the password first.")
    if document.page_count > MAX_PAGES:
        document.close()
        raise DocumentError(f"the PDF has more than {MAX_PAGES} pages")
    if document.is_repaired:
        pass  # MuPDF repaired a damaged file; what it reads is what is checked
    return document


def read_pdf(data: bytes) -> PdfModel:
    document = open_pdf(data)
    model = PdfModel(document)
    _show_all_layers(model)
    counts = _Counts()
    for index in range(document.page_count):
        _read_page(model, index, counts)
    _read_outline(model)
    _read_alt_texts(model)
    _read_info(model)
    counts.embedded += document.embfile_count()
    counts.javascript = _has_javascript(document)
    _warnings(model, counts)
    return model


@dataclass
class _Counts:
    images: int = 0
    scanned: list[int] = field(default_factory=list)
    unreadable: list[int] = field(default_factory=list)
    embedded: int = 0
    javascript: bool = False
    annotations: int = 0
    widgets: int = 0
    redactions: int = 0
    invisible: bool = False


def _show_all_layers(model: PdfModel) -> None:
    """Text in hidden layers (optional content) is extracted only while shown."""
    document = model.document
    if not document.get_ocgs():
        return
    state = document.get_layer(-1)
    model.layers = (list(state.get("on") or []), list(state.get("off") or []))
    document.set_layer(-1, on=list(document.get_ocgs()), off=[])
    model.warnings.append(
        ProcessingWarning(
            code="pdf_layers",
            message="The PDF has layers (optional content). Text in hidden layers is "
            "analyzed and anonymized like visible text; layers keep their visibility.",
        )
    )


# --- pages ---------------------------------------------------------------------------


def _read_page(model: PdfModel, index: int, counts: _Counts) -> None:
    import pymupdf

    page = model.document[index]
    number = index + 1
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    raw, invisible = content_rawdict(page, flags)
    total = unreadable = 0
    letters: Counter[str] = Counter()
    line_number = 0
    for block_number, block in enumerate(raw["blocks"], 1):
        if block.get("type") != 0:
            continue
        text: list[str] = []
        chars: list[TextChar | None] = []
        for line in block["lines"]:
            if text:
                text.append("\n")
                chars.append(None)
            line_number += 1
            rotate = _DIRECTIONS.get((round(line["dir"][0]), round(line["dir"][1])))
            if rotate is not None and abs(abs(line["dir"][0]) + abs(line["dir"][1]) - 1) > 1e-3:
                rotate = None
            for span in line["spans"]:
                for char in span["chars"]:
                    value = char["c"]
                    text.append(value)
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
        model.add(
            _Block(
                f"p{number}#b{block_number}",
                BlockKind.PARAGRAPH,
                "".join(text),
                BlockOrigin(page=number),
                page=index,
                chars=chars,
            )
        )
    images = len(page.get_images(full=True))
    counts.images += images
    if total < SCANNED_MAX_CHARS and images:
        counts.scanned.append(number)
    if _unreadable(total, unreadable, letters):
        counts.unreadable.append(number)
    counts.invisible |= bool(invisible)
    _read_annotations(model, page, number, counts)
    _read_widgets(model, page, number, counts)
    _read_links(model, page, number)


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
                "layer. Their text cannot be detected or removed (OCR is not available "
                "yet). Export is refused unless unsupported content is explicitly allowed; "
                "those pages are then kept unchanged.",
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
    if counts.images:
        add(
            ProcessingWarning(
                code="images_not_inspected",
                count=counts.images,
                message=f"{counts.images} image(s) were not inspected: text in images is "
                "not detected (OCR is not available yet). Check them yourself.",
            )
        )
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


class PdfParser:
    def parse(self, source: SourceFile) -> ParseResult:
        model = read_pdf(source.data)
        try:
            return ParseResult(to_document(source, model), list(model.warnings))
        finally:
            model.document.close()

    def surfaces(self, source: SourceFile) -> list[str]:
        """Everything readable from the output: blocks, plain page text, XMP, file names."""
        if source.data.count(b"%%EOF") > 1:
            raise DocumentError("the output keeps incremental updates")
        model = read_pdf(source.data)
        document = model.document
        try:
            surfaces = [b.text for b in model.blocks]
            surfaces.extend(page.get_text() for page in document)
            surfaces.append(document.get_xml_metadata() or "")
            surfaces.extend(document.embfile_names())
            return surfaces
        finally:
            document.close()
