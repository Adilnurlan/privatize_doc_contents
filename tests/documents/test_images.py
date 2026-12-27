"""Text in images (Phase 4, step 7; ADR 0019): image files, images in DOCX, XLSX and on
PDF pages with text.

An OCR stand-in returns the words of the text an image was drawn from, where they are
in the image it is given, as long as they look as they did the first time it read them:
a word whose pixels were removed is not read again. The tests check what the formats do
with OCR words; ``test_ocr_tesseract.py`` reads real images with the real engine.
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from dataclasses import dataclass

import numpy as np
import pymupdf
import pytest

from engine.core.anonymization.anonymizer import plan_replacements
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline.documents import (
    LoadedDocument,
    UnsupportedContentError,
    export_document,
)
from engine.core.pipeline.report import WARNING_KINDS
from engine.core.pipeline.review import add_manual_entity
from engine.exporters.docx import DocxExporter, docx_picture
from engine.exporters.image import ImageExporter
from engine.exporters.pdf import PdfExporter
from engine.exporters.xlsx import XlsxExporter
from engine.formats import FormatHandler, detect_format
from engine.ocr.base import OcrError, OcrPage, OcrWord
from engine.ocr.image_text import ImageEdit, rewrite_picture
from engine.ocr.images import (
    ImageFormat,
    Picture,
    decode,
    image_format,
    orientation,
    preview,
    too_small,
    without_metadata,
)
from engine.ocr.layout import OcrBlock, ocr_blocks
from engine.parsers.base import DocumentError, SourceFile
from engine.parsers.docx import DocxParser
from engine.parsers.image import ImageParser
from engine.parsers.pdf import PdfParser
from engine.parsers.xlsx import XlsxParser
from tests.documents.xlsx_builder import parts, workbook_with, zip_of

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
NAME = "Омаров Тимур"
IIN = "900101300123"
LINES = (f"Исполнитель: {NAME}", f"ИИН {IIN}", "Срок: 30 дней")
GPS = b"GPSLatitude 43.2389"
Box = tuple[float, float, float, float]


# --- an image of known text, and an OCR stand-in -------------------------------------


@dataclass(frozen=True)
class TextImage:
    pixels: np.ndarray  # rows x columns x RGB
    words: tuple[tuple[str, Box, int], ...]  # text, box in pixels, line

    @property
    def size(self) -> tuple[int, int]:
        return int(self.pixels.shape[1]), int(self.pixels.shape[0])

    def pixmap(self, alpha: bool = False) -> pymupdf.Pixmap:
        height, width = self.pixels.shape[:2]
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, width, height, self.pixels.tobytes(), 0)
        return pymupdf.Pixmap(pixmap, 1) if alpha else pixmap

    def png(self) -> bytes:
        return bytes(self.pixmap().tobytes("png"))

    def jpeg(self) -> bytes:
        return bytes(self.pixmap().tobytes("jpeg", jpg_quality=95))

    def box(self, text: str) -> Box:
        return next(box for word, box, _ in self.words if word == text)


def text_image(lines: tuple[str, ...] = LINES, zoom: float = 2.0) -> TextImage:
    document = pymupdf.open()
    page = document.new_page(width=300, height=20 + 30 * len(lines))
    page.insert_font(fontname="F0", fontbuffer=pymupdf.Font(fontfile=FONT).buffer)
    for number, line in enumerate(lines):
        page.insert_text((15, 30 + 30 * number), line, fontname="F0", fontsize=14)
    words = tuple(
        (w[4], tuple(v * zoom for v in w[:4]), w[5] * 100 + w[6] + 1)
        for w in page.get_text("words")
    )
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB)
    pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
    document.close()
    return TextImage(pixels.copy(), words)  # type: ignore[arg-type]


def grey(pixmap: pymupdf.Pixmap) -> np.ndarray:
    pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )
    return pixels[:, :, : max(pixmap.n - int(pixmap.alpha), 1)].min(axis=2)


def crop(pixels: np.ndarray, box: Box) -> np.ndarray:
    x0, y0, x1, y1 = (int(v) for v in box)
    return pixels[max(y0, 0) : y1, max(x0, 0) : x1].astype(int)


class FakeOcr:
    """Reads the image's words where they are, if they look as they did in the first
    image of that size it read; images of another size have no text. ``blind`` reads
    them whatever is there."""

    name = "fake"

    def __init__(self, image: TextImage, confidence: float = 0.95, blind: bool = False) -> None:
        self.image = image
        self.confidence = confidence
        self.blind = blind
        self.seen: dict[str, np.ndarray] = {}
        self.calls = 0

    def recognize(self, data: bytes) -> OcrPage:
        self.calls += 1
        pixmap = pymupdf.Pixmap(data)
        if (pixmap.width, pixmap.height) != self.image.size:
            return OcrPage(pixmap.width, pixmap.height, ())
        pixels = grey(pixmap)
        words = []
        for text, box, line in self.image.words:
            now = crop(pixels, box)
            original = self.seen.setdefault(text, now)
            if not self.blind and np.abs(now - original).mean() > 20:
                continue
            words.append(OcrWord(text, box, self.confidence, block=1, line=line))
        return OcrPage(pixmap.width, pixmap.height, tuple(words))


class BrokenOcr:
    name = "broken"

    def recognize(self, data: bytes) -> OcrPage:
        raise OcrError("engine crashed")


def handler(kind: DocumentFormat, ocr: object | None) -> FormatHandler:
    def source() -> object | None:
        return ocr

    classes = {
        DocumentFormat.IMAGE: (ImageParser, ImageExporter, ".png"),
        DocumentFormat.PDF: (PdfParser, PdfExporter, ".pdf"),
        DocumentFormat.DOCX: (DocxParser, DocxExporter, ".docx"),
        DocumentFormat.XLSX: (XlsxParser, XlsxExporter, ".xlsx"),
    }
    parser, exporter, suffix = classes[kind]
    return FormatHandler(kind, parser(source), exporter(source), suffix)  # type: ignore[arg-type]


def load(name: str, data: bytes, kind: DocumentFormat, ocr: object | None) -> LoadedDocument:
    source = SourceFile(name, data)
    chosen = handler(kind, ocr)
    parsed = chosen.parser.parse(source)
    return LoadedDocument(source, chosen, parsed.document, parsed.warnings)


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


def codes(loaded: LoadedDocument) -> dict[str, object]:
    return {w.code: w for w in loaded.warnings}


def assert_removed(pixels: np.ndarray, image: TextImage, gone: list[str], kept: list[str]) -> None:
    """``gone`` words no longer look as they did (removed, a placeholder drawn there);
    ``kept`` words are still there."""
    original = image.pixels.min(axis=2)
    for word in gone:
        box = image.box(word)
        assert np.abs(crop(pixels, box) - crop(original, box)).mean() > 20, word
    for word in kept:
        box = image.box(word)
        assert np.abs(crop(pixels, box) - crop(original, box)).mean() < 10, word


# --- image bytes ---------------------------------------------------------------------


def png_chunk(kind: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(kind + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def with_png_text(data: bytes) -> bytes:
    """A PNG with a text chunk after its header."""
    header_end = 8 + 25  # signature, IHDR
    return data[:header_end] + png_chunk(b"tEXt", b"Comment\x00" + GPS) + data[header_end:]


def exif(turn: int = 1) -> bytes:
    """A TIFF block with an orientation and a text tag (ImageDescription)."""
    text = GPS + b"\x00"
    entries = struct.pack("<HHII", 0x0112, 3, 1, turn) + struct.pack(
        "<HHII", 0x010E, 2, len(text), 8 + 2 + 24 + 4
    )
    return b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 2) + entries + b"\0" * 4 + text


def with_jpeg_exif(data: bytes, turn: int = 1) -> bytes:
    body = b"Exif\x00\x00" + exif(turn)
    app1 = b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    comment = b"\xff\xfe" + struct.pack(">H", len(GPS) + 2) + GPS
    return data[:2] + app1 + comment + data[2:]


def test_formats_are_known_by_their_bytes() -> None:
    image = text_image()
    assert image_format(image.png()) is ImageFormat.PNG
    assert image_format(image.jpeg()) is ImageFormat.JPEG
    assert image_format(b"GIF89a") is None
    assert detect_format(SourceFile("scan.jpg", image.jpeg())) is DocumentFormat.IMAGE
    assert detect_format(SourceFile("scan.png", image.png())) is DocumentFormat.IMAGE


def test_png_metadata_is_removed_losslessly() -> None:
    data = with_png_text(text_image().png())
    assert GPS in data
    clean = without_metadata(data)
    assert GPS not in clean
    assert np.array_equal(decode(clean).pixels, decode(data).pixels)


def test_jpeg_metadata_is_removed_losslessly() -> None:
    plain = text_image().jpeg()
    data = with_jpeg_exif(plain)
    assert orientation(data, ImageFormat.JPEG) == 1
    clean = without_metadata(data)
    assert GPS not in clean
    assert clean == plain  # only the segments went


@pytest.mark.parametrize(("turn", "k"), [(6, 1), (3, 2), (8, -1)])
def test_exif_orientation_is_applied(turn: int, k: int) -> None:
    """The image is read as a viewer shows it, and written upright without EXIF."""
    image = text_image()
    stored = np.ascontiguousarray(np.rot90(image.pixels, k=k))
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, stored.shape[1], stored.shape[0], stored.tobytes(), 0)
    data = with_jpeg_exif(bytes(pixmap.tobytes("jpeg", jpg_quality=95)), turn)
    assert orientation(data, ImageFormat.JPEG) == turn
    picture = decode(data)
    assert picture.oriented
    assert (picture.width, picture.height) == image.size
    clean = without_metadata(data)
    assert GPS not in clean
    assert orientation(clean, ImageFormat.JPEG) == 1
    assert (decode(clean).width, decode(clean).height) == image.size


def test_cmyk_jpeg_is_read_as_rgb() -> None:
    cmyk = pymupdf.Pixmap(pymupdf.csCMYK, text_image().pixmap())
    picture = decode(bytes(cmyk.tobytes("jpeg")))
    assert picture.pixels.shape[2] == 3


def test_icons_are_too_small() -> None:
    def picture(width: int, height: int) -> Picture:
        return Picture(ImageFormat.PNG, np.zeros((height, width, 3), np.uint8), False, False)

    assert too_small(picture(10, 200))
    assert too_small(picture(40, 40))
    assert not too_small(picture(20, 60))


def single_block(image: TextImage) -> OcrBlock:
    page = FakeOcr(image).recognize(image.png())
    (block,) = ocr_blocks(page)
    return block


def edit(block: OcrBlock, value: str, text: str) -> ImageEdit:
    start = block.text.index(value)
    return ImageEdit(block, start, start + len(value), text)


def test_blackout_makes_transparent_areas_opaque_black() -> None:
    image = text_image()
    pixels = np.concatenate([image.pixels, np.full((*image.pixels.shape[:2], 1), 0, np.uint8)], 2)
    picture = Picture(ImageFormat.PNG, pixels, True, False)
    rewrite_picture(picture, [edit(single_block(image), IIN, "")], blackout=True)
    x0, y0, x1, y1 = (int(v) for v in image.box(IIN))
    area = picture.pixels[y0 + 2 : y1 - 2, x0 + 2 : x1 - 2]
    assert (area[:, :, :3] == 0).all()
    assert (area[:, :, 3] == 255).all()
    assert (picture.pixels[:5, :5, 3] == 0).all()  # elsewhere still transparent


def test_placeholder_is_written_into_the_area() -> None:
    image = text_image()
    picture = Picture(ImageFormat.PNG, image.pixels.copy(), False, False)
    small, undrawable = rewrite_picture(
        picture, [edit(single_block(image), IIN, "[KZ_IIN_001]")], blackout=False
    )
    assert (small, undrawable) == (0, 0)
    area = crop(picture.pixels.min(axis=2), image.box(IIN))
    assert area.min() < 100  # the placeholder's ink
    assert not np.array_equal(area, crop(image.pixels.min(axis=2), image.box(IIN)))


def test_placeholder_outside_latin1_is_not_drawn() -> None:
    image = text_image()
    picture = Picture(ImageFormat.PNG, image.pixels.copy(), False, False)
    _, undrawable = rewrite_picture(
        picture, [edit(single_block(image), IIN, "[ИИН_001]")], blackout=False
    )
    assert undrawable == 1
    assert crop(picture.pixels.min(axis=2), image.box(IIN))[2:-2, 2:-2].min() > 200


# --- image files ---------------------------------------------------------------------


def test_image_file_text_becomes_blocks() -> None:
    image = text_image()
    loaded = load("form.png", image.png(), DocumentFormat.IMAGE, FakeOcr(image))
    (block,) = loaded.document.blocks
    assert block.id == "image#ocr1"
    assert block.kind is BlockKind.IMAGE_TEXT
    assert block.text == "\n".join(LINES)
    found = codes(loaded)
    assert {"images_ocr", "images_metadata_removed"} <= set(found)
    assert not any(w.blocking for w in loaded.warnings)


@pytest.mark.parametrize("mode", [AnonymizationMode.PLACEHOLDER, AnonymizationMode.BLACKOUT])
@pytest.mark.parametrize("kind", ["png", "jpeg"])
def test_values_are_removed_from_an_image_file(mode: AnonymizationMode, kind: str) -> None:
    image = text_image()
    data = with_png_text(image.png()) if kind == "png" else with_jpeg_exif(image.jpeg())
    loaded = load(f"form.{kind}", data, DocumentFormat.IMAGE, FakeOcr(image))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN"), (NAME, "PERSON")), mode)
    assert outcome.report.verification.passed
    assert image_format(outcome.data) is image_format(data)  # same format
    assert GPS not in outcome.data
    pixels = decode(outcome.data).pixels.min(axis=2)
    if mode is AnonymizationMode.BLACKOUT:
        assert crop(pixels, image.box(IIN))[2:-2, 2:-2].max() < 60
    else:
        assert_removed(pixels, image, [], ["Исполнитель:", "ИИН", "Срок:"])


def test_image_file_without_values_only_loses_metadata() -> None:
    image = text_image()
    data = with_png_text(image.png())
    loaded = load("form.png", data, DocumentFormat.IMAGE, FakeOcr(image))
    outcome = export_document(loaded, manual(loaded))
    assert outcome.data == without_metadata(data)


def test_image_file_without_an_engine_blocks() -> None:
    image = text_image()
    loaded = load("form.png", with_png_text(image.png()), DocumentFormat.IMAGE, None)
    assert not loaded.document.blocks
    assert codes(loaded)["image_file_not_read"].blocking  # type: ignore[attr-defined]
    with pytest.raises(UnsupportedContentError):
        export_document(loaded, manual(loaded))
    outcome = export_document(loaded, manual(loaded), allow_unsupported=True)
    assert GPS not in outcome.data


def test_unsure_image_needs_review() -> None:
    image = text_image()
    loaded = load("form.png", image.png(), DocumentFormat.IMAGE, FakeOcr(image, confidence=0.3))
    assert codes(loaded)["images_ocr_low_confidence"].blocking  # type: ignore[attr-defined]


def test_failed_reading_blocks() -> None:
    loaded = load("form.png", text_image().png(), DocumentFormat.IMAGE, BrokenOcr())
    assert codes(loaded)["images_ocr_failed"].blocking  # type: ignore[attr-defined]


def test_image_output_is_checked_by_reading_it_again() -> None:
    image = text_image()
    loaded = load("form.png", image.png(), DocumentFormat.IMAGE, FakeOcr(image, blind=True))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    assert not outcome.report.verification.passed


def test_new_warning_codes_have_report_kinds() -> None:
    for code in (
        "images_ocr",
        "images_ocr_low_confidence",
        "images_ocr_failed",
        "images_too_small",
        "images_metadata_removed",
        "image_file_not_read",
        "image_placeholder_small",
        "image_replacement_not_drawn",
    ):
        assert code in WARNING_KINDS, code


# --- DOCX and XLSX -------------------------------------------------------------------


def docx_with_image(data: bytes) -> bytes:
    import docx

    document = docx.Document()
    document.add_paragraph("Анкета сотрудника")
    document.add_picture(io.BytesIO(data))
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def media(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {n: archive.read(n) for n in archive.namelist() if "/media/" in n}


def test_docx_image_is_read_and_rewritten() -> None:
    image = text_image()
    data = docx_with_image(with_png_text(image.png()))
    loaded = load("form.docx", data, DocumentFormat.DOCX, FakeOcr(image))
    (block,) = [b for b in loaded.document.blocks if b.kind is BlockKind.IMAGE_TEXT]
    assert block.origin.part is not None
    assert block.origin.part.endswith(".png")
    assert block.text == "\n".join(LINES)
    assert codes(loaded)["images_metadata_removed"].count == 1  # type: ignore[attr-defined]
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN"), (NAME, "PERSON")))
    assert outcome.report.verification.passed
    (written,) = media(outcome.data).values()
    assert GPS not in written
    assert_removed(
        decode(written).pixels.min(axis=2), image, [IIN, "Омаров", "Тимур"], ["ИИН", "Срок:"]
    )


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_the_picture_shown_after_is_the_one_in_the_file(mode: AnonymizationMode) -> None:
    image = text_image()
    ocr = FakeOcr(image)
    loaded = load("form.docx", docx_with_image(image.png()), DocumentFormat.DOCX, ocr)
    [part] = {b.origin.part for b in loaded.document.blocks if b.kind is BlockKind.IMAGE_TEXT}
    assert part is not None
    analysis = manual(loaded, (IIN, "KZ_IIN"), (NAME, "PERSON"))
    plan = plan_replacements(loaded.document, analysis, mode)
    shown = docx_picture(lambda: ocr, loaded.source, part, 500, plan)
    [written] = media(export_document(loaded, analysis, mode).data).values()
    assert shown == preview(written, 500)
    before = docx_picture(lambda: ocr, loaded.source, part, 500, None)
    assert before == preview(image.png(), 500) != shown
    # Never the original when its text can no longer be found.
    with pytest.raises(DocumentError):
        docx_picture(lambda: None, loaded.source, part, 500, plan)


def test_docx_image_without_an_engine_is_reported_and_cleaned() -> None:
    data = docx_with_image(with_png_text(text_image().png()))
    loaded = load("form.docx", data, DocumentFormat.DOCX, None)
    assert codes(loaded)["images_not_inspected"].count == 1  # type: ignore[attr-defined]
    assert not any(b.kind is BlockKind.IMAGE_TEXT for b in loaded.document.blocks)
    outcome = export_document(loaded, manual(loaded))
    (written,) = media(outcome.data).values()
    assert GPS not in written


def test_xlsx_image_is_read_and_rewritten() -> None:
    image = text_image()
    files = parts(workbook_with({"A1": "Анкета сотрудника"}))
    files["xl/media/image1.jpeg"] = with_jpeg_exif(image.jpeg())
    types = files["[Content_Types].xml"].decode()
    if 'Extension="jpeg"' not in types:
        types = types.replace(
            "<Default ", '<Default Extension="jpeg" ContentType="image/jpeg"/><Default ', 1
        )
    files["[Content_Types].xml"] = types.encode()
    loaded = load("book.xlsx", zip_of(files), DocumentFormat.XLSX, FakeOcr(image))
    (block,) = [b for b in loaded.document.blocks if b.kind is BlockKind.IMAGE_TEXT]
    assert block.origin.part == "xl/media/image1.jpeg"
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    assert outcome.report.verification.passed
    written = media(outcome.data)["xl/media/image1.jpeg"]
    assert GPS not in written
    assert image_format(written) is ImageFormat.JPEG
    assert_removed(decode(written).pixels.min(axis=2), image, [IIN], ["ИИН", "Срок:"])


# --- PDF pages with text -------------------------------------------------------------

PAGE_TEXT = "Служебная записка о поставке оборудования"


def pdf_with_image(
    image: TextImage, pages: int = 1, *, alpha: bool = False, stream: bytes | None = None
) -> bytes:
    document = pymupdf.open()
    pixmap = image.pixmap(alpha)
    if alpha:  # the top rows are transparent
        width, height = image.size
        mask = np.full((height, width), 255, np.uint8)
        mask[:5] = 0
        pixmap.set_alpha(mask.tobytes())
    for _ in range(pages):
        page = document.new_page()
        page.insert_font(fontname="F0", fontbuffer=pymupdf.Font(fontfile=FONT).buffer)
        page.insert_text((72, 60), PAGE_TEXT, fontname="F0", fontsize=12)
        rect = pymupdf.Rect(72, 100, 72 + image.size[0] / 2, 100 + image.size[1] / 2)
        if stream is not None:
            page.insert_image(rect, stream=stream)
        else:
            page.insert_image(rect, pixmap=pixmap)
    return document.tobytes()


def pdf_images(data: bytes) -> list[tuple[pymupdf.Pixmap, str, int]]:
    """Each image object of the first page: decoded pixels, raw dictionary, soft mask."""
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        return [
            (pymupdf.Pixmap(document, info[0]), document.xref_object(info[0]), info[1])
            for info in document[0].get_images(full=True)
        ]
    finally:
        document.close()


def pdf_load(data: bytes, ocr: object | None) -> LoadedDocument:
    return load("memo.pdf", data, DocumentFormat.PDF, ocr)


def test_pdf_image_on_a_text_page_becomes_blocks() -> None:
    image = text_image()
    ocr = FakeOcr(image)
    loaded = pdf_load(pdf_with_image(image, pages=2), ocr)
    (block,) = [b for b in loaded.document.blocks if b.kind is BlockKind.IMAGE_TEXT]
    assert block.id.startswith("img")
    assert block.id.endswith("#ocr1")
    assert block.text == "\n".join(LINES)
    assert block.origin.page == 1
    assert ocr.calls == 1  # shown on two pages, read once
    found = codes(loaded)
    assert found["images_ocr"].count == 1  # type: ignore[attr-defined]
    assert "pdf_ocr_pages" not in found  # not a scan
    assert any(" ".join(b.text.split()) == PAGE_TEXT for b in loaded.document.blocks)


@pytest.mark.parametrize("mode", [AnonymizationMode.PLACEHOLDER, AnonymizationMode.BLACKOUT])
def test_pdf_values_are_removed_from_the_image_object(mode: AnonymizationMode) -> None:
    image = text_image()
    loaded = pdf_load(pdf_with_image(image, pages=2), FakeOcr(image))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN"), (NAME, "PERSON")), mode)
    assert outcome.report.verification.passed
    ((pixmap, _, _),) = pdf_images(outcome.data)
    pixels = grey(pixmap)
    if mode is AnonymizationMode.BLACKOUT:
        assert crop(pixels, image.box(IIN))[2:-2, 2:-2].max() < 60
        assert crop(pixels, image.box("ИИН")).min() < 100
    else:
        assert_removed(pixels, image, [], ["Исполнитель:", "ИИН", "Срок:"])
    document = pymupdf.open(stream=outcome.data, filetype="pdf")
    # The page text was not touched, and the second page shows the same new image.
    assert [" ".join(page.get_text().split()) for page in document] == [PAGE_TEXT] * 2
    assert document[1].get_images()[0][0] == document[0].get_images()[0][0]
    document.close()


def test_pdf_transparent_image_keeps_its_mask() -> None:
    image = text_image()
    loaded = pdf_load(pdf_with_image(image, alpha=True), FakeOcr(image))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")), AnonymizationMode.BLACKOUT)
    assert outcome.report.verification.passed
    ((pixmap, raw, smask),) = pdf_images(outcome.data)
    assert smask
    document = pymupdf.open(stream=outcome.data, filetype="pdf")
    mask = pymupdf.Pixmap(document, smask)
    document.close()
    alpha = np.frombuffer(mask.samples, np.uint8).reshape(mask.height, mask.width)
    assert (alpha[:5] == 0).all()
    x0, y0, x1, y1 = (int(v) for v in image.box(IIN))
    assert (alpha[y0:y1, x0:x1] == 255).all()
    assert crop(grey(pixmap), image.box(IIN))[2:-2, 2:-2].max() < 60
    assert "/Metadata" not in raw


def test_pdf_jpeg_metadata_is_removed_losslessly() -> None:
    image = text_image()
    jpeg = with_jpeg_exif(image.jpeg())
    loaded = pdf_load(pdf_with_image(image, stream=jpeg), None)
    found = codes(loaded)
    assert found["images_not_inspected"].count == 1  # type: ignore[attr-defined]
    assert found["images_metadata_removed"].count == 1  # type: ignore[attr-defined]
    outcome = export_document(loaded, manual(loaded))
    assert GPS not in outcome.data
    ((pixmap, raw, _),) = pdf_images(outcome.data)
    assert "/DCTDecode" in raw
    original = pymupdf.Pixmap(jpeg)
    assert pixmap.samples == original.samples  # not re-encoded


def test_pdf_small_images_are_not_read() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), PAGE_TEXT)
    icon = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 12, 12), 0)
    page.insert_image(pymupdf.Rect(72, 100, 84, 112), pixmap=icon)
    ocr = FakeOcr(text_image())
    loaded = pdf_load(document.tobytes(), ocr)
    assert codes(loaded)["images_too_small"].count == 1  # type: ignore[attr-defined]
    assert ocr.calls == 0


def test_pdf_image_output_is_checked_by_reading_it_again() -> None:
    image = text_image()
    loaded = pdf_load(pdf_with_image(image), FakeOcr(image, blind=True))
    outcome = export_document(loaded, manual(loaded, (IIN, "KZ_IIN")))
    assert not outcome.report.verification.passed


def test_pdf_page_redaction_over_an_image_is_kept() -> None:
    """Page text drawn over an image is removed with the image pixels under it; writing
    the image's own changes must not bring those pixels back."""
    image = text_image()
    dark = image.pixels.copy()
    dark[image.pixels.shape[0] - 40 :, :, :] = 0  # a dark band at the bottom
    banded = TextImage(dark, image.words)
    document = pymupdf.open()
    page = document.new_page()
    rect = pymupdf.Rect(72, 100, 72 + banded.size[0] / 2, 100 + banded.size[1] / 2)
    page.insert_image(rect, pixmap=banded.pixmap())
    page.insert_font(fontname="F0", fontbuffer=pymupdf.Font(fontfile=FONT).buffer)
    # Invisible page text over the band, like an OCR layer.
    page.insert_text(
        (80, rect.y1 - 6), "Ахметов Ержан, договор 77", fontname="F0", fontsize=10, render_mode=3
    )
    loaded = pdf_load(document.tobytes(), FakeOcr(banded))
    analysis = manual(loaded, (IIN, "KZ_IIN"), ("Ахметов", "PERSON"))
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed
    ((pixmap, _, _),) = pdf_images(outcome.data)
    pixels = grey(pixmap)
    band = pixels[pixmap.height - 20, 20:60]  # under the start of the removed page text
    assert band.min() > 200
    assert_removed(pixels, banded, [IIN], ["ИИН", "Срок:"])


def test_scanned_page_images_are_not_read_one_by_one() -> None:
    image = text_image()
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(page.rect, pixmap=image.pixmap())
    loaded = pdf_load(document.tobytes(), FakeOcr(image))
    assert not any(b.kind is BlockKind.IMAGE_TEXT for b in loaded.document.blocks)
    assert "pdf_ocr_pages" in codes(loaded)
