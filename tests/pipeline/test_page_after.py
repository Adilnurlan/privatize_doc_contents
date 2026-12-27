"""The page after, drawn for the review, is the page the export writes."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import numpy as np
import pymupdf
import pytest

from engine.core.anonymization.anonymizer import plan_replacements
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.layout import PageArea
from engine.core.pipeline.documents import LoadedDocument, export_document
from engine.core.pipeline.render import PageNotDrawn, PageRenderer
from engine.core.pipeline.review import add_manual_entity
from engine.ocr.base import OcrEngine, OcrError, OcrPage
from tests.documents.pdf_builder import build_pdf
from tests.documents.test_areas import area, contract, loaded_pdf, noise
from tests.documents.test_pdf_ocr import IIN, NAME, FakeOcr, load, make_scan

WIDTH = 595
Pixels = np.ndarray[tuple[int, ...], np.dtype[np.uint8]]


@pytest.fixture
def renderer() -> Iterator[PageRenderer]:
    made = PageRenderer(ocr=lambda: None)
    yield made
    made.close()


def reviewed(
    loaded: LoadedDocument, *values: str, areas: tuple[PageArea, ...] = ()
) -> AnalysisResult:
    document = loaded.document
    analysis = AnalysisResult(
        document_id=document.id,
        format=document.format,
        source_sha256=document.source_sha256,
        engine_version="test",
        entity_types=["PERSON"],
        areas=list(areas),
    )
    for value in values:
        assert add_manual_entity(document, analysis, value, "PERSON"), value
    return analysis


def picture(data: bytes) -> Pixels:
    pixmap = pymupdf.Pixmap(data)
    return np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)


def exported(data: bytes, page: int) -> Pixels:
    """The page of the exported file, through the same JPEG."""
    with pymupdf.open(stream=data, filetype="pdf") as document:
        scale = WIDTH / document[page - 1].rect.width
        pixmap = document[page - 1].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return picture(pixmap.tobytes("jpeg", jpg_quality=88))


def same(a: Pixels, b: Pixels) -> bool:
    return a.shape == b.shape and int(np.abs(a.astype(int) - b).max()) <= 2


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize("rotation", [0, 90])
def test_the_page_after_is_the_exported_page(
    renderer: PageRenderer, mode: AnonymizationMode, rotation: int
) -> None:
    with pymupdf.open(stream=contract(), filetype="pdf") as document:
        document[0].set_rotation(rotation)
        data = document.tobytes()
    loaded = loaded_pdf(data)
    analysis = reviewed(
        loaded,
        "Contract number seven",
        "Director",
        areas=(area(85, 370, 262, 455), area(100, 100, 200, 300, page=None)),
    )
    output = export_document(loaded, analysis, mode, allow_unsupported=True).data
    plan, key = plan_replacements(loaded.document, analysis, mode), uuid4()
    for page in (1, 2):
        after = picture(renderer.page(key, loaded.source, loaded.document, page, WIDTH, plan))
        assert same(after, exported(output, page)), page
        before = picture(renderer.page(key, loaded.source, loaded.document, page, WIDTH))
        assert not same(after, before)
    # The page before is drawn from the untouched document again.
    again = picture(renderer.page(key, loaded.source, loaded.document, 1, WIDTH))
    assert same(again, exported(data, 1))


def test_annotations_and_form_fields_are_as_exported(renderer: PageRenderer) -> None:
    loaded = loaded_pdf(build_pdf())
    analysis = reviewed(loaded)
    # Everything of the first blocks of each kind.
    for block in loaded.document.blocks:
        if block.origin.page is not None:
            add_manual_entity(
                loaded.document, analysis, block.text.split("\n")[0].strip(), "PERSON"
            )
    output = export_document(loaded, analysis, allow_unsupported=True).data
    plan = plan_replacements(loaded.document, analysis)
    assert loaded.layout is not None
    for page in range(1, len(loaded.layout.pages) + 1):
        after = picture(renderer.page(uuid4(), loaded.source, loaded.document, page, WIDTH, plan))
        assert same(after, exported(output, page)), page


class Recording:
    """An OCR engine that says how often it was asked."""

    def __init__(self, engine: OcrEngine) -> None:
        self.engine, self.asked, self.broken = engine, 0, False

    @property
    def name(self) -> str:
        return self.engine.name

    def recognize(self, image: bytes) -> OcrPage:
        self.asked += 1
        if self.broken:
            raise OcrError("broken")
        return self.engine.recognize(image)


@pytest.mark.parametrize("rotation", [0, 270])
def test_a_scan_is_read_by_the_parents_engine(rotation: int) -> None:
    scan = make_scan(rotation)
    ocr = Recording(FakeOcr(scan))
    loaded = load(scan.data, ocr)
    analysis = reviewed(
        loaded, NAME, areas=(PageArea(page=1, x=0.7, y=0.7, width=0.2, height=0.2),)
    )
    output = export_document(loaded, analysis).data
    plan = plan_replacements(loaded.document, analysis)
    renderer = PageRenderer(ocr=lambda: ocr)
    try:
        ocr.asked = 0
        after = picture(renderer.page(uuid4(), loaded.source, loaded.document, 1, WIDTH, plan))
        assert ocr.asked == 1
        assert same(after, exported(output, 1))
        # Without the reading the values cannot be found: no picture, not a wrong one.
        ocr.broken = True
        with pytest.raises(PageNotDrawn):
            renderer.page(uuid4(), loaded.source, loaded.document, 1, WIDTH, plan)
    finally:
        renderer.close()


def test_a_page_that_reads_differently_is_not_drawn(renderer: PageRenderer) -> None:
    """The scan's text was found with OCR; here there is no engine."""
    scan = make_scan()
    loaded = load(scan.data, FakeOcr(scan))
    plan = plan_replacements(loaded.document, reviewed(loaded, IIN))
    with pytest.raises(PageNotDrawn):
        renderer.page(uuid4(), loaded.source, loaded.document, 1, WIDTH, plan)


def test_an_image_file_after(renderer: PageRenderer) -> None:
    from engine.core.pipeline.documents import load_document
    from engine.parsers.base import SourceFile

    loaded = load_document(SourceFile("a.png", noise(400, 300)))
    analysis = reviewed(loaded, areas=(PageArea(page=1, x=0.25, y=0.5, width=0.25, height=0.25),))
    plan = plan_replacements(loaded.document, analysis)
    output = export_document(loaded, analysis, allow_unsupported=True).data
    renderer._ocr = loaded.handler.exporter._ocr  # type: ignore[attr-defined]
    after = picture(renderer.page(uuid4(), loaded.source, loaded.document, 1, 400, plan))
    whole = pymupdf.Pixmap(output)
    assert same(after, picture(whole.tobytes("jpeg", jpg_quality=88)))
    assert after[160:215, 110:190].max() < 12
