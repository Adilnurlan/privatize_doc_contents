"""QR codes in the pictures inside DOCX and XLSX: found, painted over in the picture itself,
and not there after."""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import docx
import numpy as np
import pymupdf
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml

from engine.config import EngineSettings
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.entity_types import DEFAULT_ENTITY_TYPES, QR_CODE
from engine.core.detection.models import AnalysisResult, DetectedEntity, ReviewStatus
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline import codes as codes_module
from engine.core.pipeline.codes import CodeReading, read_picture_codes
from engine.core.pipeline.documents import (
    LoadedDocument,
    UnsupportedContentError,
    export_document,
    load_document,
    plan_export,
)
from engine.core.pipeline.probe import start_reader
from engine.core.pipeline.review import set_status
from engine.exporters.base import ExportResult
from engine.exporters.docx import DocxExporter, docx_picture
from engine.formats import handler_for
from engine.ocr.images import decode, preview
from engine.parsers.base import SourceFile
from engine.parsers.docx import DocxParser
from engine.parsers.ooxml.model import raster_parts
from engine.parsers.ooxml.package import OoxmlPackage
from tests.documents.code_builder import code_pixels, on_sheet, png, torn
from tests.documents.test_images import LINES, FakeOcr, media, text_image, with_jpeg_exif
from tests.documents.xlsx_builder import parts, workbook_with, zip_of
from tests.system import interpreter

LINK = "https://pay.example.kz/invoice?id=2041"
OTHER = "https://example.kz/contact"
IIN = "900101300126"
WITH_IIN = f"https://example.kz/check?iin={IIN}&n=7"
SHEET = on_sheet(code_pixels(LINK))

Build = Callable[..., bytes]


@pytest.fixture(scope="module")
def analyzer() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


@pytest.fixture(scope="module")
def without_category() -> Analyzer:
    """QR codes switched off in the settings."""
    settings = EngineSettings(ner_languages=frozenset(), entities=DEFAULT_ENTITY_TYPES - {QR_CODE})
    return Analyzer(settings, kazakh_ner_factory=None)


def word(*pictures: bytes, text: str = "Invoice for the services of March") -> bytes:
    document = docx.Document()
    document.core_properties.author = ""
    for style in list(document.styles.element):  # hundreds of them, and all are checked
        document.styles.element.remove(style)
    document.add_paragraph(text)
    for number, data in enumerate(pictures, 1):
        document.add_picture(io.BytesIO(data))
        document.add_paragraph(f"After picture {number}")
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def excel(*pictures: bytes, text: str = "Invoice for the services of March") -> bytes:
    files = parts(workbook_with({"A1": text}))
    files["docProps/core.xml"] = files["docProps/core.xml"].replace(b">openpyxl<", b"><")
    defaults = "".join(
        f'<Default Extension="{kind}" ContentType="image/{kind}"/>'
        for kind in ("png", "jpeg", "gif")
        if f'Extension="{kind}"'.encode() not in files["[Content_Types].xml"]
    )
    types = files["[Content_Types].xml"].decode()
    files["[Content_Types].xml"] = types.replace("<Default ", defaults + "<Default ", 1).encode()
    for number, data in enumerate(pictures, 1):
        kind = "png" if data.startswith(b"\x89PNG") else "jpeg"
        files[f"xl/media/image{number}.{kind}"] = data
    return zip_of(files)


BOTH = pytest.mark.parametrize(
    ("name", "build"), [("a.docx", word), ("a.xlsx", excel)], ids=["docx", "xlsx"]
)


def loaded(name: str, data: bytes) -> LoadedDocument:
    return load_document(SourceFile(name, data))


def codes_in(data: bytes) -> list[str | None]:
    reading = read_picture_codes(SourceFile("out", data))
    assert reading.missed == ()
    return [code.text for code in reading.codes]


def found(analysis: AnalysisResult) -> list[DetectedEntity]:
    return [e for e in analysis.entities if e.entity_type == QR_CODE]


def warnings_of(document: LoadedDocument) -> dict[str, Any]:
    return {w.code: w for w in document.warnings}


def pixels(data: bytes) -> np.ndarray:
    return decode(data).pixels.astype(int)


# --- found and painted over ------------------------------------------------------------


@BOTH
@pytest.mark.parametrize("kind", ["png", "jpeg"])
@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_a_code_is_painted_over_in_its_picture(
    analyzer: Analyzer, name: str, build: Build, kind: str, mode: AnonymizationMode
) -> None:
    document = loaded(name, build(png(SHEET, kind)))
    [block] = [b for b in document.document.blocks if b.kind is BlockKind.CODE]
    assert document.document.blocks[-1] is block
    assert block.origin.part is not None
    assert block.id == f"{block.origin.part}#code1"
    analysis = analyzer.analyze(document.document)
    [code] = found(analysis)
    assert (code.original_text, code.block_id, code.score) == (LINK, block.id, 1.0)

    outcome = export_document(document, analysis, mode)
    report = outcome.report
    assert report.verification.passed, report.verification
    assert report.replaced_by_type == {QR_CODE: 1}
    assert report.areas == 0  # painted by hand: none
    assert outcome.mapping == ()  # no placeholder stands for it in the file
    assert codes_in(outcome.data) == []
    [written] = media(outcome.data).values()
    after = pixels(written)
    assert after[300, 300].max() < 25
    assert after[100, 100].min() > 230
    assert after[800, 1100].min() > 230
    texts = [b.text for b in loaded(name, outcome.data).document.blocks]
    assert "Invoice for the services of March" in texts
    assert not any("QR_CODE" in t or LINK in t for t in texts)


@BOTH
def test_only_the_picture_with_a_code_is_drawn_anew(
    analyzer: Analyzer, name: str, build: Build
) -> None:
    plain = png(np.kron(np.eye(8, dtype=np.uint8) * 200, np.ones((30, 30), np.uint8)))
    document = loaded(name, build(plain, png(SHEET), png(on_sheet(code_pixels(OTHER)))))
    codes = [b for b in document.document.blocks if b.kind is BlockKind.CODE]
    assert [b.text for b in codes] == [LINK, OTHER]
    outcome = export_document(document, analyzer.analyze(document.document))
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == []
    before, after = list(media(document.source.data).values()), list(media(outcome.data).values())
    assert [a == b for a, b in zip(before, after, strict=True)] == [True, False, False]


def test_a_photo_taken_with_the_phone_on_its_side(analyzer: Analyzer) -> None:
    document = loaded("a.docx", word(with_jpeg_exif(png(SHEET, "jpeg"), 6)))
    outcome = export_document(document, analyzer.analyze(document.document))
    assert outcome.report.verification.passed, outcome.report.verification
    [written] = media(outcome.data).values()
    after = pixels(written)
    assert after.shape[:2] == (1200, 900)  # upright now, as it was shown
    assert after[300, 600].max() < 25
    assert codes_in(outcome.data) == []


def test_a_code_on_a_transparent_picture(analyzer: Analyzer) -> None:
    dark = code_pixels(LINK) < 128
    clear = np.zeros((*dark.shape, 4), np.uint8)
    clear[:, :, 3] = dark * 255  # black where the code is, nothing elsewhere
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, dark.shape[1], dark.shape[0], clear.tobytes(), True)
    document = loaded("a.docx", word(pixmap.tobytes("png")))
    analysis = analyzer.analyze(document.document)
    assert [e.original_text for e in found(analysis)] == [LINK]
    outcome = export_document(document, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    [written] = media(outcome.data).values()
    assert (decode(written).pixels[100:200, 100:200] == (0, 0, 0, 255)).all()


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_the_picture_after_is_the_one_in_the_file(
    analyzer: Analyzer, mode: AnonymizationMode
) -> None:
    document = loaded("a.docx", word(png(SHEET)))
    analysis = analyzer.analyze(document.document)
    part = found(analysis)[0].location.part
    assert part is not None
    plan = plan_export(document, analysis, mode)
    shown = docx_picture(lambda: None, document.source, part, 500, plan)
    [written] = media(export_document(document, analysis, mode).data).values()
    assert shown == preview(written, 500) != preview(png(SHEET), 500)


def test_text_and_a_code_in_one_picture(analyzer: Analyzer) -> None:
    """With OCR: the text of a picture comes first, then its codes, then the next one."""
    image = text_image()
    joined = np.full((900, 1200, 3), 255, np.uint8)
    height, width = image.pixels.shape[:2]
    joined[:height, :width] = image.pixels
    code = code_pixels(LINK)
    joined[400 : 400 + len(code), 200 : 200 + len(code)] = code[:, :, None]
    both = replace(image, pixels=joined)
    ocr = FakeOcr(both)
    source = SourceFile("a.docx", word(png(SHEET[:850]), both.png(), png(SHEET[:800])))
    handler = replace(
        handler_for(DocumentFormat.DOCX),
        parser=DocxParser(lambda: ocr),
        exporter=DocxExporter(lambda: ocr),
    )
    parsed = handler.parser.parse(source)
    reading = read_picture_codes(source)
    ir, codes = codes_module.with_codes(parsed.document, None, reading)
    document = LoadedDocument(source, handler, ir, parsed.warnings, None, reading, codes)
    kinds = [b.kind for b in ir.blocks if b.kind in (BlockKind.IMAGE_TEXT, BlockKind.CODE)]
    assert kinds == [BlockKind.CODE, BlockKind.IMAGE_TEXT, BlockKind.CODE, BlockKind.CODE]
    [read] = [b for b in ir.blocks if b.kind is BlockKind.IMAGE_TEXT]
    assert read.text == "\n".join(LINES)

    outcome = export_document(document, analyzer.analyze(ir))
    assert outcome.report.verification.passed, outcome.report.verification
    assert outcome.report.replaced_by_type[QR_CODE] == 3
    assert codes_in(outcome.data) == []


# --- an SVG with a PNG for programs that cannot show it -----------------------------------


def with_svg(data: bytes, svg: bytes) -> bytes:
    """The document with its first picture kept as SVG too, as Word keeps one."""
    document = docx.Document(io.BytesIO(data))
    part = Part(PackURI("/word/media/image9.svg"), "image/svg+xml", svg, document.part.package)
    relationship = document.part.relate_to(part, RELATIONSHIP_TYPE.IMAGE)
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    asvg = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
    [blip] = list(document.element.body.iter(f"{{{a}}}blip"))[:1]
    blip.append(
        parse_xml(
            f'<a:extLst xmlns:a="{a}" xmlns:r="{r}" xmlns:asvg="{asvg}">'
            '<a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
            f'<asvg:svgBlip r:embed="{relationship}"/></a:ext></a:extLst>'
        )
    )
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><path d="M0 0h1v1z"/></svg>'


def test_the_vector_copy_of_a_hidden_code_goes_too(analyzer: Analyzer) -> None:
    document = loaded("a.docx", with_svg(word(png(SHEET), png(SHEET)), SVG))
    analysis = analyzer.analyze(document.document)
    outcome = export_document(document, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    package = OoxmlPackage.open(outcome.data)
    assert b"path" not in package.read("word/media/image9.svg")
    body = package.read("word/document.xml")
    assert b"svgBlip" not in body
    assert b"extLst" not in body
    assert b"a:blip" in body
    [warning] = [w for w in outcome.report.warnings if w.code == "images_vector_removed"]
    assert warning.count == 1

    # With nothing to hide in it, the picture stays as it was.
    for code in found(analysis):
        set_status(analysis, code.id, ReviewStatus.REJECTED)
    kept = export_document(document, analysis)
    package = OoxmlPackage.open(kept.data)
    assert package.read("word/media/image9.svg") == SVG
    assert b"svgBlip" in package.read("word/document.xml")
    assert not any(w.code == "images_vector_removed" for w in kept.report.warnings)


def test_an_svg_nobody_looked_at_is_said() -> None:
    def not_inspected(data: bytes) -> int:
        document = read_with_ocr(data)
        warning = warnings_of(document).get("images_not_inspected")
        return 0 if warning is None else warning.count

    both = with_svg(word(png(SHEET)), SVG)
    assert not_inspected(word(png(SHEET))) == 0
    assert not_inspected(both) == 0  # it was looked at as a PNG
    # The same picture as SVG only, as other programs may write it.
    package = OoxmlPackage.open(both)
    body = package.read("word/document.xml").decode()
    ids = {r.target.rsplit(".")[-1]: r.id for r in package.relationships("word/document.xml")}
    alone = body.replace(f'r:embed="{ids["png"]}"', f'r:embed="{ids["svg"]}"')
    assert alone != body
    parts = {"word/document.xml": alone.encode()}
    assert not_inspected(package.rebuild(set(), replaced=parts)) == 1


def read_with_ocr(data: bytes) -> LoadedDocument:
    """The document read with an OCR engine that finds no text."""
    ocr = FakeOcr(text_image())
    source = SourceFile("a.docx", data)
    handler = handler_for(DocumentFormat.DOCX)
    parsed = DocxParser(lambda: ocr).parse(source)
    return LoadedDocument(source, handler, parsed.document, parsed.warnings)


# --- kept, not read, the category off -------------------------------------------------------


@BOTH
def test_a_code_the_reviewer_keeps(analyzer: Analyzer, name: str, build: Build) -> None:
    document = loaded(name, build(png(SHEET), png(SHEET[:800])))
    analysis = analyzer.analyze(document.document)
    _, second = found(analysis)
    set_status(analysis, second.id, ReviewStatus.REJECTED)
    outcome = export_document(document, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    assert outcome.report.verification.kept_by_reviewer == 1
    assert codes_in(outcome.data) == [LINK]
    written = list(media(outcome.data).values())
    assert pixels(written[0])[300, 300].max() == 0
    assert written[1] == list(media(document.source.data).values())[1]


@BOTH
def test_a_kept_code_must_not_hold_what_was_hidden(
    analyzer: Analyzer, name: str, build: Build
) -> None:
    document = loaded(name, build(png(on_sheet(code_pixels(WITH_IIN))), text=f"IIN {IIN}"))
    analysis = analyzer.analyze(document.document)
    set_status(analysis, found(analysis)[0].id, ReviewStatus.REJECTED)
    verification = export_document(document, analysis).report.verification
    assert not verification.passed
    assert verification.residual_by_type == {QR_CODE: 1}


@BOTH
def test_a_code_that_cannot_be_read(
    analyzer: Analyzer, without_category: Analyzer, name: str, build: Build
) -> None:
    document = loaded(name, build(png(on_sheet(torn(code_pixels(LINK))))))
    analysis = analyzer.analyze(document.document)
    assert [(e.original_text, e.recognizer) for e in found(analysis)] == [
        ("QR 1", "qr_code_unread")
    ]
    outcome = export_document(document, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == []

    analysis = without_category.analyze(document.document)
    [warning] = [w for w in analysis.warnings if w.code == "codes_unreadable"]
    assert (warning.count, warning.pages) == (1, None)  # no page to name


@BOTH
def test_without_the_category_a_code_is_read_as_text(
    without_category: Analyzer, name: str, build: Build
) -> None:
    document = loaded(name, build(png(on_sheet(code_pixels(WITH_IIN))), png(SHEET)))
    analysis = without_category.analyze(document.document)
    assert [(e.entity_type, e.original_text) for e in analysis.entities] == [("KZ_IIN", IIN)]
    outcome = export_document(document, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    assert codes_in(outcome.data) == [LINK]  # nothing in it to hide


# --- the check ----------------------------------------------------------------------------


class _Leaves:
    """An exporter that does nothing."""

    def export(self, source: SourceFile, document: Any, plan: Any) -> ExportResult:
        return ExportResult(source.data)


@BOTH
def test_a_code_left_in_the_file_is_noticed(analyzer: Analyzer, name: str, build: Build) -> None:
    document = loaded(name, build(png(SHEET)))
    broken = replace(document, handler=replace(document.handler, exporter=_Leaves()))
    analysis = analyzer.analyze(document.document)
    verification = export_document(broken, analysis).report.verification
    assert not verification.passed
    assert verification.residual_by_type == {QR_CODE: 1}


def test_a_place_not_painted_is_noticed_when_the_code_cannot_be_read(analyzer: Analyzer) -> None:
    """What nobody can read back is still there to be seen: its pixels are looked at."""
    document = loaded("a.docx", word(png(on_sheet(torn(code_pixels(LINK))))))
    broken = replace(document, handler=replace(document.handler, exporter=_Leaves()))
    analysis = analyzer.analyze(document.document)
    verification = export_document(broken, analysis).report.verification
    assert not verification.passed
    assert verification.residual_by_type == {QR_CODE: 1}


@BOTH
def test_a_code_nobody_saw_is_noticed(analyzer: Analyzer, name: str, build: Build) -> None:
    document = loaded(name, build(png(SHEET)))
    assert document.reading is not None
    unseen = replace(
        document,
        reading=replace(document.reading, codes=()),
        codes={},
        document=codes_module.without_codes(document.document),
    )
    verification = export_document(unseen, analyzer.analyze(unseen.document)).report.verification
    assert not verification.passed
    assert verification.unreviewed_by_type == {QR_CODE: 1}


# --- limits -------------------------------------------------------------------------------


@BOTH
def test_pictures_not_looked_at_block_the_export(
    analyzer: Analyzer, name: str, build: Build
) -> None:
    data = build(png(SHEET), png(SHEET[:850]), png(SHEET[:800]))
    package = OoxmlPackage.open(data)
    second = raster_parts(package)[1]
    header = {second: package.read(second)[:200]}  # and no picture after it
    document = loaded(name, package.rebuild(set(), replaced=header))
    assert [b.text for b in document.document.blocks if b.kind is BlockKind.CODE] == [LINK, LINK]
    warning = warnings_of(document)["codes_not_read"]
    assert (warning.blocking, warning.count, warning.pages) == (True, 1, None)
    analysis = analyzer.analyze(document.document)
    with pytest.raises(UnsupportedContentError):
        export_document(document, analysis)
    allowed = export_document(document, analysis, allow_unsupported=True)
    assert allowed.report.verification.passed, allowed.report.verification


def test_past_a_limit_the_other_pictures_were_not_looked_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    program = (
        "import json, sys, time\n"
        'sys.stdin.buffer.read(int.from_bytes(sys.stdin.buffer.read(8), "big"))\n'
        'print(json.dumps({"page": 1, "whole": True, "codes": [["one", .1, .1, .2, .2]]}),'
        " flush=True)\ntime.sleep(60)"
    )

    def start(*_: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603
            [interpreter(), "-I", "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    monkeypatch.setattr(codes_module, "start_reader", start)
    source = SourceFile("a.docx", word(png(SHEET), png(SHEET[:800]), png(SHEET[:850])))
    reading = read_picture_codes(source, seconds=1.0)
    assert [c.text for c in reading.codes] == ["one"]
    assert reading.missed == (2, 3)
    assert len(reading.parts) == 3


def test_without_pictures_no_process_is_started(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[str, ...]] = []

    def start(*command: str) -> Any:
        started.append(command)
        return start_reader(*command)

    monkeypatch.setattr(codes_module, "start_reader", start)
    assert loaded("a.docx", word()).reading == CodeReading()
    assert loaded("a.xlsx", excel()).reading == CodeReading()
    assert started == []
    loaded("a.docx", word(png(SHEET)))
    assert started == [("engine.code_worker", "image")]


@BOTH
def test_the_pictures_looked_at_are_those_written_anew(name: str, build: Build) -> None:
    data = build(png(SHEET), png(SHEET[:800], "jpeg"))
    names = raster_parts(OoxmlPackage.open(data))
    assert len(names) == 2
    assert set(names) == set(media(data))
    assert not any("thumbnail" in part for part in names)
