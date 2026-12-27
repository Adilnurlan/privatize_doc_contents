"""Areas of pages painted over by hand: everything under them goes, nothing else does,
and what is left under one is noticed."""

import random

import numpy as np
import pymupdf
import pytest
from pydantic import ValidationError

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.layout import PageArea
from engine.core.pipeline.documents import (
    ExportOutcome,
    LoadedDocument,
    UnsupportedContentError,
    export_document,
    load_document,
)
from engine.core.pipeline.review import add_manual_entity
from engine.exporters.pdf import failed_pdf_areas
from engine.exporters.pdf_areas import subtract
from engine.parsers.base import SourceFile

WIDTH, HEIGHT = 595.0, 842.0


def area(x0: float, y0: float, x1: float, y1: float, page: int | None = 1) -> PageArea:
    """In points of an A4 page as shown."""
    return PageArea(
        page=page, x=x0 / WIDTH, y=y0 / HEIGHT, width=(x1 - x0) / WIDTH, height=(y1 - y0) / HEIGHT
    )


def noise(width: int, height: int, seed: int = 1, alpha: bool = False) -> bytes:
    pixels = np.random.default_rng(seed).integers(40, 200, (height, width, 3), dtype=np.uint8)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, width, height, pixels.tobytes(), False)
    if alpha:
        pixmap = pymupdf.Pixmap(pixmap, 1)
        pixmap.set_alpha(bytes([180]) * (width * height))
    return bytes(pixmap.tobytes("png"))


def signature(page: pymupdf.Page, x: float, y: float) -> None:
    shape = page.new_shape()
    shape.draw_bezier((x, y), (x + 50, y - 70), (x + 90, y + 70), (x + 150, y))
    shape.finish(color=(0, 0, 1), width=2, closePath=False)
    shape.commit()


def contract() -> bytes:
    """Two pages: text, a table, one photo on both pages, a signature drawn as a curve
    over a table rule and a coloured box, an ink note, a stamp, a form field, a link."""
    document = pymupdf.open()
    document.new_page()
    document.new_page()
    first, second = document[0], document[1]
    xref = first.insert_image((100, 100, 300, 300), stream=noise(200, 200))
    second.insert_image((100, 100, 300, 300), xref=xref)
    first.insert_image((320, 100, 420, 200), stream=noise(100, 100, 2, alpha=True))
    first.insert_text((72, 60), "Contract number seven", fontsize=12)
    first.draw_rect((60, 380, 540, 460), color=(0, 0, 0), fill=(0.9, 0.9, 0.5))
    first.draw_line((50, 420), (550, 420))
    signature(first, 90, 415)
    first.insert_text((100, 410), "Signed by hand", fontsize=14)
    first.insert_text((400, 440), "Director", fontsize=14)
    first.add_ink_annot([[(110, 390), (160, 430), (200, 395)]]).update()
    first.add_stamp_annot((205, 392, 255, 425)).update()
    widget = pymupdf.Widget()
    widget.field_name, widget.field_value = "name", "FIELDSECRET"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(210, 385, 250, 405)
    first.add_widget(widget)
    first.insert_link(
        {
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(100, 395, 200, 415),
            "uri": "https://example.kz/secret",
        }
    )
    source = pymupdf.open()
    form = source.new_page(width=200, height=60)
    signature(form, 20, 30)
    form.insert_text((20, 30), "FormSecret")
    first.show_pdf_page(pymupdf.Rect(100, 500, 300, 560), source, 0)
    return bytes(document.tobytes())


def loaded_pdf(data: bytes) -> LoadedDocument:
    return load_document(SourceFile("a.pdf", data))


def export(
    loaded: LoadedDocument,
    *areas: PageArea,
    values: tuple[str, ...] = (),
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
) -> ExportOutcome:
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
    return export_document(loaded, analysis, mode, allow_unsupported=True)


def pixels(data: bytes, page: int, box: tuple[int, int, int, int]) -> np.ndarray:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        pixmap = document[page].get_pixmap()
    image = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, 3)
    x0, y0, x1, y1 = box
    return image[y0:y1, x0:x1]


def test_everything_under_an_area_goes() -> None:
    signed = area(85, 370, 262, 455)
    outcome = export(loaded_pdf(contract()), signed)
    assert outcome.report.verification.passed
    assert outcome.report.areas == 1
    assert (pixels(outcome.data, 0, (87, 372, 260, 453)) == 0).all()
    with pymupdf.open(stream=outcome.data, filetype="pdf") as document:
        page = document[0]
        text = page.get_text()
        assert "Signed" not in text
        assert "Contract number seven" in text
        assert "Director" in text
        assert not list(page.annots())
        assert not list(page.widgets())
        assert not page.get_links()
        curves = [d for d in page.get_drawings() if any(i[0] == "c" for i in d["items"])]
        assert [round(d["rect"].x0) for d in curves] == [120]  # the form's own signature
        raw = b"".join(
            document.xref_stream(x) or b""
            for x in range(1, document.xref_length())
            if document.xref_is_stream(x)
        )
        objects = "".join(document.xref_object(x) for x in range(1, document.xref_length()))
    assert b"FIELDSECRET" not in raw
    assert "FIELDSECRET" not in objects
    assert "example.kz/secret" not in objects


def test_rules_and_boxes_keep_their_part_outside() -> None:
    outcome = export(loaded_pdf(contract()), area(85, 370, 262, 455))
    # The rule, the box's fill and its frame go on right next to the bar.
    assert (pixels(outcome.data, 0, (300, 417, 390, 424)).min(axis=2) < 100).any()
    fill = pixels(outcome.data, 0, (300, 390, 301, 391))[0, 0].astype(int)
    assert abs(fill - (230, 230, 128)).max() <= 2
    assert (pixels(outcome.data, 0, (300, 378, 390, 383)).min(axis=2) < 100).any()
    assert not any(w.code == "pdf_area_drawings_removed" for w in outcome.report.warnings)


def test_a_drawing_that_reaches_outside_goes_whole_and_is_reported() -> None:
    outcome = export(loaded_pdf(contract()), area(85, 370, 130, 455))
    assert outcome.report.verification.passed
    warning = next(w for w in outcome.report.warnings if w.code == "pdf_area_drawings_removed")
    assert warning.pages == (1,)
    # Nothing of the blue curve is left to the right of the bar.
    blue = pixels(outcome.data, 0, (132, 385, 200, 455)).astype(int)
    assert not ((blue[:, :, 2] - blue[:, :, 0]) > 60).any()


def test_a_box_that_covered_something_keeps_covering_it() -> None:
    """Cut and drawn again, a box must not go behind what it hid."""
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image((100, 100, 300, 300), stream=noise(200, 200))
    page.draw_rect((90, 90, 310, 310), color=(0, 0, 0), fill=(1, 1, 1))
    outcome = export(loaded_pdf(document.tobytes()), area(95, 95, 150, 150))
    assert outcome.report.verification.passed
    assert (pixels(outcome.data, 0, (155, 95, 305, 305)) == 255).all()
    assert (pixels(outcome.data, 0, (200, 308, 201, 312)) < 200).any()  # and its frame


def test_a_photo_on_two_pages_is_cleared_on_one_or_on_every_page() -> None:
    loaded = loaded_pdf(contract())
    before = pixels(loaded.source.data, 1, (110, 110, 290, 290))
    one = export(loaded, area(100, 100, 300, 300))
    assert one.report.verification.passed
    assert (pixels(one.data, 0, (102, 102, 298, 298)) == 0).all()
    assert (pixels(one.data, 1, (110, 110, 290, 290)) == before).all()
    every = export(loaded, area(100, 100, 300, 300, page=None))
    assert every.report.verification.passed
    assert (pixels(every.data, 1, (102, 102, 298, 298)) == 0).all()
    # A part of the photo: the pixels themselves are gone, not covered.
    part = export(loaded, area(100, 100, 200, 300))
    with pymupdf.open(stream=part.data, filetype="pdf") as document:
        [image] = [i for i in document[0].get_images() if i[2] == 200]
        stored = pymupdf.Pixmap(document, image[0])
        picture = np.frombuffer(stored.samples, np.uint8).reshape(200, 200, -1)
        assert set(np.unique(picture[:, :99])) == {255}
        assert picture[:, 102:].max() < 255


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_an_area_is_where_it_was_drawn_on_a_rotated_page(rotation: int) -> None:
    with pymupdf.open(stream=contract(), filetype="pdf") as document:
        document[0].set_rotation(rotation)
        data = document.tobytes()
        shown = document[0].rect
        # "Contract number seven" as the page is shown.
        quad = document[0].search_for("Contract")[0] * document[0].rotation_matrix
    loaded = loaded_pdf(data)
    where = PageArea(
        page=1,
        x=quad.x0 / shown.width,
        y=quad.y0 / shown.height,
        width=quad.width / shown.width,
        height=quad.height / shown.height,
    )
    outcome = export(loaded, where)
    assert outcome.report.verification.passed
    text = pymupdf.open(stream=outcome.data, filetype="pdf")[0].get_text()
    assert "Contract" not in text
    assert "seven" in text
    assert not outcome.report.warnings
    # The layout says the same place, for the marks drawn on the page.
    assert loaded.layout is not None
    block = next(b for b in loaded.document.blocks if b.text.startswith("Contract"))
    [place] = loaded.layout.places(block.id, 0, len("Contract"))
    assert place.page == 1
    assert place.x == pytest.approx(where.x, abs=0.01)
    assert place.y == pytest.approx(where.y, abs=0.01)
    assert place.width == pytest.approx(where.width, abs=0.01)


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_values_next_to_and_under_an_area(mode: AnonymizationMode) -> None:
    loaded = loaded_pdf(contract())
    # "Contract number seven" is hidden, the area covers its second half.
    outcome = export(
        loaded, area(110, 45, 300, 70), values=("Contract number seven", "Director"), mode=mode
    )
    assert outcome.report.verification.passed
    text = pymupdf.open(stream=outcome.data, filetype="pdf")[0].get_text()
    assert "Contract" not in text
    assert "Director" not in text


def test_random_areas_always_leave_a_clean_place() -> None:
    document = pymupdf.open()
    page = document.new_page()
    body = " ".join(f"word{n} text gjpqy" for n in range(260))
    page.insert_textbox((50, 50, 545, 500), body, fontsize=10, fontname="tiit")
    for row in range(8):
        for column in range(6):
            x, y = 50 + 80 * column, 520 + 25 * row
            page.draw_rect((x, y, x + 80, y + 25), color=(0, 0, 0), width=0.7)
            page.insert_text((x + 4, y + 16), f"cell {row}.{column}", fontsize=9)
    page.insert_image((300, 730, 500, 800), stream=noise(200, 70))
    signature(page, 100, 760)
    loaded = loaded_pdf(document.tobytes())
    numbers = random.Random(7)  # noqa: S311 (test data)
    for _ in range(40):
        x0, y0 = numbers.uniform(20, 480), numbers.uniform(20, 740)
        where = area(x0, y0, x0 + numbers.uniform(4, 110), y0 + numbers.uniform(4, 100))
        outcome = export(loaded, where)
        assert outcome.report.verification.passed, where


def test_a_cover_without_removal_is_noticed() -> None:
    """The check does not trust the exporter: only a bar over the content fails it."""
    where = [area(85, 370, 262, 455)]
    for clear in ("text", "image", "curve"):
        document = pymupdf.open()
        page = document.new_page()
        if clear == "text":
            page.insert_text((100, 410), "left", fontsize=14)
        elif clear == "image":
            page.insert_image((90, 380, 200, 440), stream=noise(110, 60))
        else:
            signature(page, 90, 415)
        box = pymupdf.Rect(85, 370, 262, 455)
        page.draw_rect(box, color=None, fill=(0, 0, 0))
        assert failed_pdf_areas(SourceFile("a.pdf", document.tobytes()), where) == [1], clear
    # No bar at all.
    empty = pymupdf.open()
    empty.new_page()
    assert failed_pdf_areas(SourceFile("a.pdf", empty.tobytes()), where) == [1]


def test_what_cannot_be_removed_fails_the_export() -> None:
    document = pymupdf.open()
    page = document.new_page()
    document.xref_set_key(
        page.xref,
        "Resources",
        "<</Shading<</S1<</ShadingType 2/ColorSpace/DeviceRGB/Coords[50 400 550 400]"
        "/Function<</FunctionType 2/Domain[0 1]/C0[1 0 0]/C1[0 0 1]/N 1>>/Extend[true true]"
        ">>>>>>",
    )
    contents = document.get_new_xref()
    document.update_object(contents, "<<>>")
    document.update_stream(contents, b"q 50 400 500 50 re W n /S1 sh Q")
    document.xref_set_key(page.xref, "Contents", f"{contents} 0 R")
    outcome = export(loaded_pdf(document.tobytes()), area(100, 395, 300, 440))
    assert not outcome.report.verification.passed
    assert outcome.report.verification.areas_failed == (1,)


@pytest.mark.parametrize("kind", ["png", "jpeg"])
def test_an_area_of_an_image_file(kind: str) -> None:
    pixmap = pymupdf.Pixmap(noise(400, 300))
    data = pixmap.tobytes(kind)
    loaded = load_document(SourceFile(f"a.{'jpg' if kind == 'jpeg' else 'png'}", data))
    assert loaded.layout is not None
    assert loaded.layout.pages == ((400, 300),)
    where = PageArea(page=1, x=0.25, y=0.5, width=0.25, height=0.25)
    outcome = export(loaded, where)
    assert outcome.report.verification.passed
    after = pymupdf.Pixmap(outcome.data)
    image = np.frombuffer(after.samples, np.uint8).reshape(300, 400, after.n)
    assert image[160:215, 110:190].max() <= 24
    assert image[:140].mean() > 80
    assert loaded.handler.failed_areas is not None
    assert loaded.handler.failed_areas(loaded.source, [where]) == [1]


def test_a_format_without_pages_refuses_areas() -> None:
    loaded = load_document(SourceFile("a.txt", b"text"))
    assert loaded.layout is None
    with pytest.raises(UnsupportedContentError, match="no pages"):
        export(loaded, area(1, 1, 9, 9))


@pytest.mark.parametrize(
    "box", [(0.9, 0.1, 0.2, 0.1), (0.1, 0.1, 0.0, 0.1), (-0.1, 0.1, 0.2, 0.1), (0.1, 0.9, 0.1, 0.2)]
)
def test_an_area_lies_on_the_page(box: tuple[float, float, float, float]) -> None:
    x, y, width, height = box
    with pytest.raises(ValidationError):
        PageArea(page=1, x=x, y=y, width=width, height=height)


def test_a_box_is_cut_into_what_is_left() -> None:
    assert subtract((0, 0, 10, 10), [(20, 20, 30, 30)]) == [(0, 0, 10, 10)]
    assert subtract((0, 0, 10, 10), [(-1, -1, 11, 11)]) == []
    pieces = subtract((0, 0, 10, 10), [(4, 4, 6, 6), (0, 0, 2, 10)])
    assert sum((c - a) * (d - b) for a, b, c, d in pieces) == pytest.approx(100 - 4 - 20)
