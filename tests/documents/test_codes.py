"""QR codes of pages and image files: found, painted over whole, and not there after."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from uuid import uuid4

import numpy as np
import pymupdf
import pytest

from engine.code_worker import looks_like_code
from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.entity_types import DEFAULT_ENTITY_TYPES, QR_CODE
from engine.core.detection.models import AnalysisResult, DetectedEntity, ReviewStatus
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline import codes as codes_module
from engine.core.pipeline.codes import CodeReading, read_codes
from engine.core.pipeline.documents import (
    ExportOutcome,
    LoadedDocument,
    UnsupportedContentError,
    export_document,
    load_document,
    plan_export,
)
from engine.core.pipeline.probe import start_reader
from engine.core.pipeline.render import PageRenderer
from engine.core.pipeline.review import add_manual_entity, set_status, set_status_everywhere
from engine.exporters.base import ExportResult
from engine.parsers.base import SourceFile
from tests.documents.code_builder import (
    code_pixels,
    on_sheet,
    png,
    put_drawing,
    put_picture,
    torn,
)
from tests.documents.test_images import with_jpeg_exif
from tests.pipeline.test_page_after import exported, picture, same
from tests.system import interpreter

LINK = "https://pay.example.kz/invoice?id=2041"
IIN = "900101300126"
WITH_IIN = f"https://example.kz/check?iin={IIN}&n=7"
BOX = (380.0, 80.0, 500.0, 200.0)


@pytest.fixture(scope="module")
def analyzer() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.fixture(scope="module")
def without_category() -> Analyzer:
    """QR codes switched off in the settings."""
    settings = EngineSettings(ner_languages=frozenset(), entities=DEFAULT_ENTITY_TYPES - {QR_CODE})
    return Analyzer(settings, kazakh_ner_factory=None)


def pdf(content: str = LINK, *, drawn: bool = False, rotation: int = 0) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 60), "Invoice for the services of March", fontsize=12)
    page.insert_text((72, 240), "Pay with the code above", fontsize=12)
    if drawn:
        put_drawing(page, BOX, content)
    else:
        put_picture(page, BOX, code_pixels(content))
    page.set_rotation(rotation)
    document.new_page().insert_text((72, 60), "Second page", fontsize=12)
    return bytes(document.tobytes())


def loaded(data: bytes, name: str = "a.pdf") -> LoadedDocument:
    return load_document(SourceFile(name, data))


def codes_in(data: bytes, kind: DocumentFormat = DocumentFormat.PDF) -> list[str | None]:
    pages = 1
    if kind is DocumentFormat.PDF:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            pages = document.page_count
    reading = read_codes(SourceFile("out", data), kind, pages)
    assert reading.missed == ()
    return [code.text for code in reading.codes]


def found(analysis: AnalysisResult) -> list[DetectedEntity]:
    return [e for e in analysis.entities if e.entity_type == QR_CODE]


def text_of(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return "\n".join(page.get_text() for page in document)


# --- found ---------------------------------------------------------------------------


def test_a_code_is_a_block_of_its_page_and_a_value(analyzer: Analyzer) -> None:
    document = loaded(pdf())
    kinds = [(b.kind, b.origin.page) for b in document.document.blocks if b.origin.page]
    assert kinds == [
        (BlockKind.PARAGRAPH, 1),
        (BlockKind.PARAGRAPH, 1),
        (BlockKind.CODE, 1),
        (BlockKind.PARAGRAPH, 2),
    ]
    assert document.warnings == loaded(pdf()).warnings
    [code] = found(analyzer.analyze(document.document))
    assert (code.original_text, code.block_id, code.location.page) == (LINK, "p1#code1", 1)
    assert (code.score, code.conflict, code.suggested_replacement) == (1.0, False, "[QR_CODE_001]")
    assert LINK not in repr(document) + repr(code)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("drawn", [False, True])
def test_the_place_is_that_on_the_page_as_shown(rotation: int, drawn: bool) -> None:
    data = pdf(drawn=drawn, rotation=rotation)
    document = loaded(data)
    assert document.layout is not None
    [place] = document.layout.places("p1#code1", 0, len(LINK))
    with pymupdf.open(stream=data, filetype="pdf") as opened:
        page = opened[0]
        shown = (pymupdf.Rect(BOX) * page.rotation_matrix).normalize()
        width, height = page.rect.width, page.rect.height
    box = pymupdf.Rect(
        place.x * width,
        place.y * height,
        (place.x + place.width) * width,
        (place.y + place.height) * height,
    )
    quiet = 120 * 4 / 33 + 6  # around the code, in the picture
    assert shown.contains(box)
    assert box.contains((shown.x0 + quiet, shown.y0 + quiet, shown.x1 - quiet, shown.y1 - quiet))


@pytest.mark.parametrize(
    ("content", "text"),
    [
        ("ИИН 900101300126, Сапаров Ержан", "ИИН 900101300126, Сапаров Ержан"),
        ("Қазақстан, Әбдіқадыров", "Қазақстан, Әбдіқадыров"),
        ("ST00012|Name=ТОО Альфа".encode(), "ST00012|Name=ТОО Альфа"),
        ("ST00011|Name=ТОО Альфа".encode("cp1251"), "ST00011|Name=ТОО Альфа"),
        (b"a\x00b\x1b", "a\ufffdb\ufffd"),
    ],
)
def test_what_a_code_says(content: str | bytes, text: str) -> None:
    assert codes_in(png(on_sheet(code_pixels(content))), DocumentFormat.IMAGE) == [text]


def test_a_code_in_a_hidden_layer_and_one_in_a_stamp() -> None:
    document = pymupdf.open(stream=pdf(), filetype="pdf")
    page = document[1]
    layer = document.add_ocg("hidden", on=False)
    page.insert_image((60, 100, 160, 200), stream=png(code_pixels("in a layer")), oc=layer)
    page.add_stamp_annot((250, 100, 350, 200), stamp=pymupdf.Pixmap(png(code_pixels("a stamp"))))
    assert sorted(map(str, codes_in(document.tobytes()))) == ["a stamp", LINK, "in a layer"]


def test_a_frame_a_table_and_noise_are_no_codes(analyzer: Analyzer) -> None:
    document = pymupdf.open()
    page = document.new_page()
    for k in range(6):
        page.draw_rect((60 + 8 * k, 60 + 8 * k, 260 - 8 * k, 260 - 8 * k), width=3)
        page.draw_line((300, 60 + 30 * k), (500, 60 + 30 * k))
        page.draw_line((300 + 40 * k, 60), (300 + 40 * k, 210))
    speckle = np.random.default_rng(3).integers(0, 2, (60, 60), dtype=np.uint8) * 255
    put_picture(page, (60, 300, 200, 440), np.kron(speckle, np.ones((4, 4), np.uint8)))
    assert found(analyzer.analyze(loaded(document.tobytes()).document)) == []
    assert not looks_like_code(np.full((100, 100), 255, np.uint8))
    assert not looks_like_code(code_pixels(LINK, 1)[:20, :20])  # too small to tell
    assert looks_like_code(torn(code_pixels(LINK))[32:-32, 32:-32])


# --- painted over ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", list(AnonymizationMode))
@pytest.mark.parametrize("drawn", [False, True])
@pytest.mark.parametrize("rotation", [0, 90])
def test_a_code_is_painted_over(
    analyzer: Analyzer, mode: AnonymizationMode, drawn: bool, rotation: int
) -> None:
    document = loaded(pdf(drawn=drawn, rotation=rotation))
    outcome = export_document(document, analyzer.analyze(document.document), mode)
    report = outcome.report
    assert report.verification.passed, report.verification
    assert report.replaced_by_type == {QR_CODE: 1}
    assert report.areas == 0  # painted by hand: none
    assert outcome.mapping == ()  # no placeholder stands for it in the file
    assert codes_in(outcome.data) == []
    assert "QR_CODE" not in text_of(outcome.data)
    for kept in ("Invoice for the services of March", "Pay with the code above", "Second page"):
        assert kept in text_of(outcome.data)


@pytest.mark.parametrize("kind", ["png", "jpeg"])
@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_a_code_in_an_image_file(analyzer: Analyzer, kind: str, mode: AnonymizationMode) -> None:
    sheet = on_sheet(code_pixels(LINK))
    data = png(sheet, kind)
    document = loaded(data, f"a.{kind}")
    assert [b.id for b in document.document.blocks] == ["image#code1"]
    analysis = analyzer.analyze(document.document)
    outcome = export_document(document, analysis, mode, allow_unsupported=True)  # no OCR
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data, DocumentFormat.IMAGE) == []
    pixmap = pymupdf.Pixmap(outcome.data)
    after = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.h, pixmap.w, pixmap.n)
    assert after[300, 300].max() < 25
    assert after[100, 100].min() > 230
    assert after[800, 1100].min() > 230


def test_a_photo_taken_with_the_phone_on_its_side(analyzer: Analyzer) -> None:
    data = with_jpeg_exif(png(on_sheet(code_pixels(LINK)), "jpeg"), 6)
    document = loaded(data, "a.jpg")
    assert document.layout is not None
    [place] = document.layout.places("image#code1", 0, 1)
    assert place.x > 0.45  # turned: from the left to the right
    analysis = analyzer.analyze(document.document)
    outcome = export_document(document, analysis, allow_unsupported=True)
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data, DocumentFormat.IMAGE) == []


def test_a_code_that_cannot_be_read_is_hidden_and_shown_as_a_doubt(analyzer: Analyzer) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 60), "Two codes", fontsize=12)
    put_picture(page, BOX, torn(code_pixels(LINK)))
    put_picture(page, (60, 80, 180, 200), torn(code_pixels(LINK + "&more=1")))
    source = loaded(document.tobytes())
    analysis = analyzer.analyze(source.document)
    unread = found(analysis)
    assert [e.original_text for e in unread] == ["QR 1", "QR 2"]
    assert all(e.score < 0.6 and e.recognizer == "qr_code_unread" for e in unread)
    # Each is decided by itself.
    assert set_status_everywhere(analysis, unread[0].id, ReviewStatus.REJECTED) == 1
    outcome = export_document(source, analysis, allow_unsupported=True)  # no OCR
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == [None]


def test_the_page_after_is_the_exported_page(analyzer: Analyzer) -> None:
    source = loaded(pdf(drawn=True))
    analysis = analyzer.analyze(source.document)
    output = export_document(source, analysis).data
    renderer = PageRenderer(ocr=lambda: None)
    try:
        after = picture(
            renderer.page(
                uuid4(), source.source, source.document, 1, 595, plan_export(source, analysis)
            )
        )
    finally:
        renderer.close()
    assert same(after, exported(output, 1))


# --- kept ------------------------------------------------------------------------------


def test_a_code_the_reviewer_keeps(analyzer: Analyzer) -> None:
    source = loaded(pdf())
    analysis = analyzer.analyze(source.document)
    set_status(analysis, found(analysis)[0].id, ReviewStatus.REJECTED)
    outcome = export_document(source, analysis)
    assert outcome.report.verification.passed
    assert outcome.report.verification.kept_by_reviewer == 1
    assert codes_in(outcome.data) == [LINK]


def test_one_copy_kept_and_one_hidden(analyzer: Analyzer) -> None:
    document = pymupdf.open(stream=pdf(), filetype="pdf")
    put_picture(document[0], (60, 300, 180, 420), code_pixels(LINK))
    document[1].insert_text((72, 90), "One more line of text", fontsize=12)
    put_picture(document[1], (60, 300, 180, 420), code_pixels(LINK))
    source = loaded(document.tobytes())
    analysis = analyzer.analyze(source.document)
    first, second, third = found(analysis)
    assert first.suggested_replacement == third.suggested_replacement
    set_status(analysis, second.id, ReviewStatus.REJECTED)
    outcome = export_document(source, analysis, allow_unsupported=True)  # no OCR
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == [LINK]


@pytest.mark.parametrize("content", [WITH_IIN, "https://example.kz/?q=%D0%98%D0%98%D0%9D+" + IIN])
def test_a_kept_code_must_not_hold_what_was_hidden(analyzer: Analyzer, content: str) -> None:
    document = pymupdf.open(stream=pdf(content), filetype="pdf")
    document[1].insert_text((72, 90), f"IIN {IIN}", fontsize=12)
    source = loaded(document.tobytes())
    analysis = analyzer.analyze(source.document)
    set_status(analysis, found(analysis)[0].id, ReviewStatus.REJECTED)
    verification = export_document(source, analysis).report.verification
    assert not verification.passed
    assert verification.residual_by_type == {QR_CODE: 1}


def test_the_same_link_printed_on_the_page_stays(analyzer: Analyzer) -> None:
    document = pymupdf.open(stream=pdf(), filetype="pdf")
    document[1].insert_text((72, 90), LINK, fontsize=12)
    source = loaded(document.tobytes())
    outcome = export_document(source, analyzer.analyze(source.document))
    assert outcome.report.verification.passed, outcome.report.verification
    assert LINK in text_of(outcome.data)


# --- the category switched off -----------------------------------------------------------


def test_without_the_category_a_code_is_read_as_text(without_category: Analyzer) -> None:
    document = pymupdf.open(stream=pdf(WITH_IIN), filetype="pdf")
    put_picture(document[1], (60, 300, 180, 420), code_pixels(LINK))
    source = loaded(document.tobytes())
    analysis = without_category.analyze(source.document)
    assert [(e.entity_type, e.original_text) for e in analysis.entities] == [("KZ_IIN", IIN)]
    outcome = export_document(source, analysis, allow_unsupported=True)  # no OCR
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == [LINK]  # nothing in it to hide


def test_without_the_category_an_identifier_kept_in_a_code(without_category: Analyzer) -> None:
    source = loaded(pdf(WITH_IIN))
    analysis = without_category.analyze(source.document)
    analysis.entities = []  # as if nobody had seen it
    verification = export_document(source, analysis).report.verification
    assert verification.unreviewed_by_type == {"KZ_IIN": 1}


def test_without_the_category_an_unread_code_is_said(without_category: Analyzer) -> None:
    document = pymupdf.open()
    document.new_page()
    put_picture(document.new_page(), BOX, torn(code_pixels(LINK)))
    source = loaded(document.tobytes())
    analysis = without_category.analyze(source.document)
    assert analysis.entities == []
    [warning] = [w for w in analysis.warnings if w.code == "codes_unreadable"]
    assert (warning.count, warning.pages) == (1, (2,))


# --- the check --------------------------------------------------------------------------


class _Leaves:
    """An exporter that does nothing."""

    def export(self, source: SourceFile, document: Any, plan: Any) -> ExportResult:
        return ExportResult(source.data)


def test_a_code_left_in_the_file_is_noticed(analyzer: Analyzer) -> None:
    source = loaded(pdf())
    broken = replace(source, handler=replace(source.handler, exporter=_Leaves()))
    verification = export_document(broken, analyzer.analyze(source.document)).report.verification
    assert not verification.passed
    assert verification.residual_by_type == {QR_CODE: 1}
    assert verification.areas_failed == (1,)


def test_a_code_nobody_saw_is_noticed(analyzer: Analyzer) -> None:
    source = loaded(pdf())
    unseen = replace(source, reading=CodeReading(), codes={}, document=_without(source))
    analysis = analyzer.analyze(unseen.document)
    verification = export_document(unseen, analysis).report.verification
    assert not verification.passed
    assert verification.unreviewed_by_type == {QR_CODE: 1}
    # Of a page that was not looked at it is known already.
    known = replace(unseen, reading=CodeReading(missed=(1,)))
    assert export_document(known, analysis).report.verification.passed


def _without(source: LoadedDocument) -> Any:
    return codes_module.without_codes(source.document)


def test_an_output_that_cannot_be_looked_at_fails(
    analyzer: Analyzer, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = loaded(pdf())
    analysis = analyzer.analyze(source.document)
    _reader(monkeypatch, "raise SystemExit(1)")
    verification = export_document(source, analysis).report.verification
    assert not verification.passed
    assert not verification.readable


# --- limits -----------------------------------------------------------------------------


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    started: list[Any] = []

    def start(*command: str) -> Any:
        started.append(start_reader(*command))
        return started[-1]

    monkeypatch.setattr(codes_module, "start_reader", start)
    yield started
    assert all(child.poll() is not None for child in started)


def _reader(monkeypatch: pytest.MonkeyPatch, program: str) -> None:
    """Another program in place of the reader."""
    import subprocess

    def start(*_: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603
            [interpreter(), "-I", "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    monkeypatch.setattr(codes_module, "start_reader", start)


FIRST = """
import json, sys, time
sys.stdin.buffer.read(int.from_bytes(sys.stdin.buffer.read(8), "big"))
print(json.dumps({"page": 1, "whole": True, "codes": [["one", .1, .1, .2, .2]]}), flush=True)
"""


@pytest.mark.parametrize(
    "then",
    ["time.sleep(60)", "import os; os.abort()", "held = b'x' * 400_000_000; time.sleep(60)"],
    ids=["time", "crash", "memory"],
)
def test_past_a_limit_the_other_pages_were_not_looked_at(
    monkeypatch: pytest.MonkeyPatch, analyzer: Analyzer, then: str
) -> None:
    _reader(monkeypatch, FIRST + then)
    seconds = 1.0 if "held" not in then else 20.0
    source = SourceFile("a.pdf", pdf())
    reading = read_codes(source, DocumentFormat.PDF, 2, seconds=seconds, memory_mb=200)
    assert [c.text for c in reading.codes] == ["one"]
    assert reading.missed == (2,)


def test_pages_not_looked_at_block_the_export(
    monkeypatch: pytest.MonkeyPatch, analyzer: Analyzer
) -> None:
    _reader(monkeypatch, "import os; os.abort()")
    source = loaded(pdf())
    [warning] = [w for w in source.warnings if w.code == "codes_not_read"]
    assert warning.blocking
    assert warning.pages == (1, 2)
    analysis = analyzer.analyze(source.document)
    with pytest.raises(UnsupportedContentError):
        export_document(source, analysis)
    allowed = export_document(source, analysis, allow_unsupported=True)
    assert allowed.report.verification.passed  # said before: nobody looked there


@pytest.mark.parametrize(
    "codes",
    [
        '[["a", 0.5, 0.5, 0.1, 0.1]]',
        '[["a", 0.1]]',
        "[[7, 0.1, 0.1, 0.2, 0.2]]",
        '[["a", "x", 0.1, 0.2, 0.2]]',
        '[["a", NaN, 0.1, 0.2, 0.2]]',
        "null",
    ],
)
def test_an_answer_that_makes_no_sense_is_no_answer(
    monkeypatch: pytest.MonkeyPatch, codes: str
) -> None:
    line = '{"page": 1, "whole": true, "codes": ' + codes + "}"
    _reader(monkeypatch, f"print({line!r}, flush=True)")
    reading = read_codes(SourceFile("a.pdf", b"%PDF-"), DocumentFormat.PDF, 1)
    assert reading == CodeReading(missed=(1,))


def test_the_reader_cannot_be_started(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: str) -> Any:
        raise OSError("no program")

    monkeypatch.setattr(codes_module, "start_reader", refuse)
    assert read_codes(SourceFile("a.pdf", b""), DocumentFormat.PDF, 2).missed == (1, 2)


def test_the_child_ends_and_nothing_is_logged(
    children: list[Any], analyzer: Analyzer, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        source = loaded(pdf(WITH_IIN))
        export_document(source, analyzer.analyze(source.document), pending=PendingPolicy.REDACT)
    assert len(children) == 2  # the document and the output
    assert "example.kz" not in caplog.text
    assert IIN not in caplog.text


# --- with the rest of the review ----------------------------------------------------------


def test_a_value_marked_by_hand_is_found_in_codes_too(analyzer: Analyzer) -> None:
    source = loaded(pdf("Project Falcon, stage 2"))
    analysis = analyzer.analyze(source.document)
    set_status(analysis, found(analysis)[0].id, ReviewStatus.REJECTED)
    assert add_manual_entity(source.document, analysis, "Project Falcon", "OTHER") == 1
    outcome: ExportOutcome = export_document(source, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == []
