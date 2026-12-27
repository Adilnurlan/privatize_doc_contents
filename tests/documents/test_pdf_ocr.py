"""Scanned PDF pages read with OCR (Phase 4, step 6).

An OCR stand-in returns the words of the page the scan was made from, in pixels of
whatever image it is given: the tests check what the parser and exporter do with OCR
words, not how well an engine reads (``test_ocr_tesseract.py`` and the benchmark do).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf
import pytest

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import (
    LoadedDocument,
    UnsupportedContentError,
    export_document,
)
from engine.core.pipeline.review import add_manual_entity
from engine.exporters.pdf import PdfExporter, failed_pdf_areas
from engine.formats import FormatHandler
from engine.ocr.base import OcrError, OcrPage, OcrWord
from engine.parsers.base import SourceFile
from engine.parsers.pdf import OCR_MAX_PIXELS, PdfParser

NAME = "Омаров Тимур"
IIN = "900101300123"
LINES = (f"Исполнитель: {NAME}", f"ИИН {IIN}", "Срок: 30 дней")
PAGE = pymupdf.Rect(0, 0, 400, 200)


@dataclass(frozen=True)
class Scan:
    data: bytes
    words: tuple[tuple[str, pymupdf.Rect, int], ...]  # text, box on the page, line
    # Unrotated page space -> the page as shown (what a rendering shows), and its size.
    display: pymupdf.Matrix = field(default_factory=lambda: pymupdf.Matrix(1, 1))
    shown: pymupdf.Rect = field(default_factory=lambda: pymupdf.Rect(PAGE))


def make_scan(rotation: int = 0, lines: tuple[str, ...] = LINES) -> Scan:
    """A page with only an image of text, and where that text's words are."""
    original = pymupdf.open()
    page = original.new_page(width=PAGE.width, height=PAGE.height)
    font = pymupdf.Font(fontfile="/System/Library/Fonts/Supplemental/Arial.ttf")
    page.insert_font(fontname="F0", fontbuffer=font.buffer)
    for number, line in enumerate(lines):
        page.insert_text((30, 50 + 30 * number), line, fontname="F0", fontsize=14)
    words = tuple(
        (w[4], pymupdf.Rect(w[:4]), w[5] * 100 + w[6] + 1) for w in page.get_text("words")
    )
    image = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY).tobytes("png")
    original.close()
    scan = pymupdf.open()
    scan_page = scan.new_page(width=PAGE.width, height=PAGE.height)
    scan_page.insert_image(scan_page.rect, stream=image)
    scan_page.set_rotation(rotation)
    display, shown = scan_page.rotation_matrix, scan_page.rect
    data = scan.tobytes()
    scan.close()
    return Scan(data, words, display, shown)


class FakeOcr:
    """Reads the scan's words where they are in the image it is given, as long as they
    look as they did in the first image it read (the source): a word whose pixels were
    removed, or drawn over, is not read. ``blind`` reads them whatever is there."""

    name = "fake"

    def __init__(self, scan: Scan, confidence: float = 0.95, blind: bool = False) -> None:
        self.scan = scan
        self.confidence = confidence
        self.blind = blind
        self.seen: dict[str, bytes] = {}

    def recognize(self, image: bytes) -> OcrPage:
        pixmap = pymupdf.Pixmap(image)
        width, height = pixmap.width, pixmap.height
        sx, sy = width / self.scan.shown.width, height / self.scan.shown.height
        words = []
        for text, box, line in self.scan.words:
            rect = box * self.scan.display
            pixels = (rect.x0 * sx, rect.y0 * sy, rect.x1 * sx, rect.y1 * sy)
            crop = region(pixmap, pixels)
            original = self.seen.setdefault(text, crop)
            if not self.blind and not similar(crop, original):
                continue
            words.append(OcrWord(text, pixels, self.confidence, block=1, line=line))
        return OcrPage(width, height, tuple(words))


def region(pixmap: pymupdf.Pixmap, box: tuple[float, float, float, float]) -> bytes:
    x0, y0, x1, y1 = (int(v) for v in box)
    return bytes(
        pixmap.pixel(x, y)[0]
        for y in range(max(y0, 0), min(y1, pixmap.height))
        for x in range(max(x0, 0), min(x1, pixmap.width))
    )


def similar(a: bytes, b: bytes) -> bool:
    return len(a) == len(b) and sum(abs(x - y) for x, y in zip(a, b, strict=True)) < 20 * len(a)


class BrokenOcr:
    name = "broken"

    def recognize(self, image: bytes) -> OcrPage:
        raise OcrError("engine crashed")


def handler(ocr: object | None) -> FormatHandler:
    def source() -> object | None:
        return ocr

    return FormatHandler(
        DocumentFormat.PDF,
        PdfParser(source),  # type: ignore[arg-type]
        PdfExporter(source),  # type: ignore[arg-type]
        ".pdf",
        failed_pdf_areas,
    )


def load(data: bytes, ocr: object | None) -> LoadedDocument:
    source = SourceFile("scan.pdf", data)
    chosen = handler(ocr)
    parsed = chosen.parser.parse(source)
    return LoadedDocument(source, chosen, parsed.document, parsed.warnings, parsed.layout)


def manual(loaded: LoadedDocument, *values: tuple[str, str]) -> AnalysisResult:
    document = loaded.document
    analysis = AnalysisResult(
        document_id=document.id,
        format=document.format,
        source_sha256=document.source_sha256,
        engine_version="test",
        entity_types=["PERSON", "KZ_IIN"],
    )
    for value, entity_type in values:
        assert add_manual_entity(document, analysis, value, entity_type), value
    return analysis


def image_pixels(data: bytes) -> pymupdf.Pixmap:
    """The page's image as stored in the file (not a rendering)."""
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        (image,) = document[0].get_images(full=True)
        return pymupdf.Pixmap(document, image[0])
    finally:
        document.close()


def darkest(pixmap: pymupdf.Pixmap, box: pymupdf.Rect) -> int:
    sx, sy = pixmap.width / PAGE.width, pixmap.height / PAGE.height
    values = [
        pixmap.pixel(x, y)[0]
        for x in range(int(box.x0 * sx) + 1, int(box.x1 * sx) - 1)
        for y in range(int(box.y0 * sy) + 1, int(box.y1 * sy) - 1)
    ]
    return min(values)


def box_of(scan: Scan, text: str) -> pymupdf.Rect:
    return next(box for word, box, _ in scan.words if word == text)


# --- parsing -------------------------------------------------------------------------


def test_scanned_page_text_becomes_blocks() -> None:
    scan = make_scan()
    loaded = load(scan.data, FakeOcr(scan))
    (block,) = loaded.document.blocks
    assert block.text == "\n".join(LINES)
    assert block.origin.page == 1
    codes = {w.code: w for w in loaded.warnings}
    assert "pdf_scanned_pages" not in codes
    assert codes["pdf_ocr_pages"].pages == (1,)
    assert not codes["pdf_ocr_pages"].blocking
    assert "images_not_inspected" not in codes  # the scan itself was read


def test_without_an_engine_scans_still_block() -> None:
    loaded = load(make_scan().data, None)
    assert not loaded.document.blocks
    (warning,) = [w for w in loaded.warnings if w.code == "pdf_scanned_pages"]
    assert warning.blocking
    assert "no OCR engine" in warning.message


def test_engine_is_not_asked_for_text_pages() -> None:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Договор поставки номер 7 от 1 марта")
    asked = []

    def source() -> None:
        asked.append(True)

    PdfParser(source).parse(SourceFile("a.pdf", document.tobytes()))
    assert not asked


def test_unsure_reading_needs_review() -> None:
    scan = make_scan()
    loaded = load(scan.data, FakeOcr(scan, confidence=0.3))
    (warning,) = [w for w in loaded.warnings if w.code == "pdf_ocr_low_confidence"]
    assert warning.blocking
    assert warning.pages == (1,)
    with pytest.raises(UnsupportedContentError):
        export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    # Once the user has checked the page, export goes ahead.
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")), allow_unsupported=True)
    assert outcome.report.verification.passed


def test_page_with_marks_but_no_words_needs_review() -> None:
    scan = make_scan()
    empty = Scan(scan.data, ())
    loaded = load(scan.data, FakeOcr(empty))
    assert any(w.code == "pdf_ocr_low_confidence" for w in loaded.warnings)


def test_blank_scanned_page_needs_no_review() -> None:
    document = pymupdf.open()
    page = document.new_page()
    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 100, 100), 0)
    pixmap.clear_with(250)
    page.insert_image(page.rect, pixmap=pixmap)
    loaded = load(document.tobytes(), FakeOcr(Scan(b"", ())))
    assert not any(w.blocking for w in loaded.warnings)


def test_engine_failure_blocks() -> None:
    loaded = load(make_scan().data, BrokenOcr())
    (warning,) = [w for w in loaded.warnings if w.code == "pdf_ocr_failed"]
    assert warning.blocking


# --- export --------------------------------------------------------------------------


@pytest.mark.parametrize("mode", [AnonymizationMode.PLACEHOLDER, AnonymizationMode.BLACKOUT])
def test_values_are_removed_from_the_image_pixels(mode: AnonymizationMode) -> None:
    scan = make_scan()
    ocr = FakeOcr(scan)
    loaded = load(scan.data, ocr)
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN"), (NAME, "PERSON")), mode)
    assert outcome.report.verification.passed
    pixels = image_pixels(outcome.data)
    # The image itself changed: no ink is left where the values were...
    for word in (IIN, "Омаров", "Тимур"):
        assert darkest(pixels, box_of(scan, word)) > 200, word
    # ...and the rest of the scan is intact.
    for word in ("Исполнитель:", "ИИН", "Срок:"):
        assert darkest(pixels, box_of(scan, word)) < 100, word


def test_blackout_draws_bars_and_placeholder_draws_text() -> None:
    scan = make_scan()
    loaded = load(scan.data, FakeOcr(scan))
    analysis = manual(loaded, (IIN, "KZ_IIN"))
    placeholder = export_document(loaded, analysis, AnonymizationMode.PLACEHOLDER)
    document = pymupdf.open(stream=placeholder.data, filetype="pdf")
    assert "[KZ_IIN_001]" in document[0].get_text()
    document.close()
    blackout = export_document(loaded, analysis, AnonymizationMode.BLACKOUT)
    document = pymupdf.open(stream=blackout.data, filetype="pdf")
    rendering = document[0].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
    box = box_of(scan, IIN)
    centre = rendering.pixel(int((box.x0 + box.x1) / 2), int((box.y0 + box.y1) / 2))
    assert centre[0] < 30  # a black bar
    document.close()


def test_output_is_checked_by_reading_it_again() -> None:
    """The output's scan is read with OCR during verification: a value still on it is
    found even though the output page has text (the placeholder)."""
    scan = make_scan()
    loaded = load(scan.data, FakeOcr(scan, blind=True))
    # This stand-in reads the source's words from any image, as if nothing was removed.
    outcome = export_document(loaded, manual(loaded, (NAME, "PERSON")))
    assert not outcome.report.verification.passed


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_rotated_scanned_pages(rotation: int) -> None:
    scan = make_scan(rotation)
    loaded = load(scan.data, FakeOcr(scan))
    (block,) = loaded.document.blocks
    assert block.text == "\n".join(LINES)
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    pixels = image_pixels(outcome.data)
    assert darkest(pixels, box_of(scan, IIN)) > 200
    assert darkest(pixels, box_of(scan, "Срок:")) < 100


def test_huge_pages_are_rendered_within_bounds() -> None:
    document = pymupdf.open()
    page = document.new_page(width=14400, height=14400)  # 200 x 200 inches
    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 50, 50), 0)
    pixmap.clear_with(250)
    page.insert_image(page.rect, pixmap=pixmap)
    sizes = []

    class Measuring:
        name = "measuring"

        def recognize(self, image: bytes) -> OcrPage:
            rendered = pymupdf.Pixmap(image)
            sizes.append(rendered.width * rendered.height)
            return OcrPage(rendered.width, rendered.height, ())

    load(document.tobytes(), Measuring())
    (size,) = sizes
    assert size <= OCR_MAX_PIXELS * 1.01  # dimensions round up


def test_punctuation_stuck_to_a_value_goes_with_it() -> None:
    """OCR reads "900101300123," as one word; the cut is not guessed inside it."""
    scan = make_scan(lines=(f"ИИН {IIN}, срок 30 дней",))
    loaded = load(scan.data, FakeOcr(scan))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    pixels = image_pixels(outcome.data)
    assert darkest(pixels, box_of(scan, f"{IIN},")) > 200
    assert darkest(pixels, box_of(scan, "срок")) < 100


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_places_and_painted_areas_on_a_scan(rotation: int) -> None:
    """What OCR read is highlighted where it stands on the page as shown, and an area
    drawn there clears the scan's own pixels, next to a value replaced as usual."""
    scan = make_scan(rotation)
    loaded = load(scan.data, FakeOcr(scan))
    analysis = manual(loaded, (IIN, "KZ_IIN"))
    [entity] = analysis.entities
    assert loaded.layout is not None
    [place] = loaded.layout.places(entity.block_id, entity.start, entity.end)
    shown = box_of(scan, IIN) * scan.display
    width, height = scan.shown.width, scan.shown.height
    assert place.x == pytest.approx(shown.x0 / width, abs=0.01)
    assert place.y == pytest.approx(shown.y0 / height, abs=0.01)
    assert place.width == pytest.approx(shown.width / width, abs=0.01)
    assert place.height == pytest.approx(shown.height / height, abs=0.01)

    name = box_of(scan, "Омаров") * scan.display
    analysis.areas = [
        PageArea(
            page=1,
            x=name.x0 / width,
            y=name.y0 / height,
            width=name.width / width,
            height=name.height / height,
        )
    ]
    outcome = export_document(loaded, analysis, AnonymizationMode.PLACEHOLDER)
    assert outcome.report.verification.passed
    stored = image_pixels(outcome.data)
    assert darkest(stored, box_of(scan, "Омаров")) > 250  # cleared, under the bar
    assert darkest(stored, box_of(scan, "Срок:")) < 100
