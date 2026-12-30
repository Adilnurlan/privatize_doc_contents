"""The OCR engine: Tesseract's output, the cache, and a real scan end to end."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import BlockKind
from engine.core.pipeline.documents import LoadedDocument, export_document, load_document
from engine.models.registry import ModelIntegrityError, ModelNotInstalledError, models_dir
from engine.ocr import CachingOcr, default_ocr, ocr_status
from engine.ocr.base import OcrError, OcrPage, OcrUnavailableError, OcrWord
from engine.ocr.tesseract import MODEL_DIRECTORY, TesseractOcr, find_tesseract, parse_tsv
from engine.parsers.base import SourceFile
from engine.sandbox import SANDBOX_PROFILE
from tests.system import ARIAL, interpreter

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def tsv(*rows: str) -> str:
    return "\n".join((HEADER, "1\t1\t0\t0\t0\t0\t0\t0\t2480\t3509\t-1\t", *rows)) + "\n"


def test_tsv_words_with_blocks_and_lines() -> None:
    page = parse_tsv(
        tsv(
            "2\t1\t1\t0\t0\t0\t10\t10\t500\t100\t-1\t",
            "5\t1\t1\t1\t1\t1\t10\t10\t80\t20\t96.5\tИИН",
            "5\t1\t1\t1\t1\t2\t100\t10\t200\t20\t91\t900101300123",
            "5\t1\t1\t1\t2\t1\t10\t40\t80\t20\t42\tТел.",
            "5\t1\t2\t1\t1\t1\t10\t90\t80\t20\t88\tНұр-Сұлтан",
            "5\t1\t2\t1\t1\t2\t10\t90\t80\t20\t-1\t ",
        )
    )
    assert (page.width, page.height) == (2480, 3509)
    assert [w.text for w in page.words] == ["ИИН", "900101300123", "Тел.", "Нұр-Сұлтан"]
    assert [(w.block, w.line) for w in page.words] == [(1, 1), (1, 1), (1, 2), (2, 3)]
    assert page.words[1].box == (100, 10, 300, 30)
    assert page.words[0].confidence == pytest.approx(0.965)


def test_tsv_without_a_page_is_an_error() -> None:
    with pytest.raises(OcrError):
        parse_tsv(HEADER + "\n")


def test_low_confidence_share_counts_letters_and_digits() -> None:
    words = (
        OcrWord("900101300123", (0, 0, 1, 1), 0.9, 1, 1),
        OcrWord("??", (0, 0, 1, 1), 0.1, 1, 1),  # no letters: not counted
        OcrWord("Ab", (0, 0, 1, 1), 0.2, 1, 1),
    )
    assert OcrPage(10, 10, words).low_confidence_share(0.6) == pytest.approx(2 / 14)
    assert OcrPage(10, 10, ()).low_confidence_share(0.6) == 0


class CountingOcr:
    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, image: bytes) -> OcrPage:
        self.calls += 1
        return OcrPage(len(image), 1, ())


def test_cache_returns_the_same_reading_for_the_same_image() -> None:
    inner = CountingOcr()
    ocr = CachingOcr(inner, size=2)
    first = ocr.recognize(b"a")
    assert ocr.recognize(b"a") is first
    ocr.recognize(b"bb")
    ocr.recognize(b"ccc")  # pushes "a" out
    ocr.recognize(b"a")
    assert inner.calls == 4
    assert ocr.name == "counting"


def test_ocr_can_be_switched_off() -> None:
    # The suite runs with OCR off unless a test is marked ``ocr`` (tests/conftest.py).
    assert default_ocr() is None
    available, message = ocr_status()
    assert not available
    assert "disabled" in message


def test_models_are_required(tmp_path: Path) -> None:
    with pytest.raises(ModelNotInstalledError):
        TesseractOcr(tmp_path, binary=Path("/bin/echo"))
    (tmp_path / "eng.traineddata").write_bytes(b"x")
    manifest = {"files": {"eng.traineddata": "0" * 64}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ModelIntegrityError):
        TesseractOcr(tmp_path, binary=Path("/bin/echo"), languages=("eng",))


# A program that takes no such arguments and says so with its exit code.
_FAILS = Path(interpreter()) if sys.platform == "win32" else Path("/usr/bin/false")


def test_a_failing_program_is_an_ocr_error(tmp_path: Path) -> None:
    import hashlib

    (tmp_path / "eng.traineddata").write_bytes(b"x")
    digest = hashlib.sha256(b"x").hexdigest()
    (tmp_path / "manifest.json").write_text(json.dumps({"files": {"eng.traineddata": digest}}))
    engine = TesseractOcr(tmp_path, binary=_FAILS, languages=("eng",))
    with pytest.raises(OcrError, match="exit code"):
        engine.recognize(b"not an image")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox")
def test_sandbox_denies_network_and_writes(tmp_path: Path) -> None:
    sandbox = ["/usr/bin/sandbox-exec", "-p", SANDBOX_PROFILE]
    target = tmp_path / "written.txt"
    wrote = subprocess.run(  # noqa: S603
        [*sandbox, "/bin/sh", "-c", f"echo x > '{target}'"], capture_output=True, check=False
    )
    assert wrote.returncode != 0
    assert not target.exists()
    connected = subprocess.run(  # noqa: S603
        [*sandbox, "/usr/bin/nc", "-z", "-w", "2", "127.0.0.1", "9"],
        capture_output=True,
        check=False,
    )
    assert connected.returncode != 0


# --- the real engine -----------------------------------------------------------------

NAME = "Сәрсенбаева Жанна"
IIN = "920524472232"
EMAIL = "sarsenbaeva@example.kz"
TEXT = (
    "Өтініш беруші туралы мәліметтер:",
    f"Тегі, аты: {NAME}",
    f"ЖСН: {IIN}",
    f"Электрондық пошта: {EMAIL}",
    "Срок договора: 30 дней",
)


def scanned_pdf() -> bytes:
    original = pymupdf.open()
    page = original.new_page()
    page.insert_font(fontname="F0", fontfile=ARIAL)
    for number, line in enumerate(TEXT):
        page.insert_text((72, 100 + 24 * number), line, fontname="F0", fontsize=12)
    image = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY).tobytes("jpeg", jpg_quality=80)
    scan = pymupdf.open()
    scan.new_page().insert_image(scan[0].rect, stream=image)
    return scan.tobytes()


@pytest.fixture
def real_ocr() -> None:
    available, message = ocr_status()
    if not available:
        pytest.skip(message)


@pytest.mark.ocr
@pytest.mark.models
@pytest.mark.usefixtures("real_ocr")
def test_scan_is_read_anonymized_and_checked(analyzer: Analyzer) -> None:
    loaded = load_document(SourceFile("scan.pdf", scanned_pdf()))
    text = "\n".join(b.text for b in loaded.document.blocks)
    for value in (NAME, IIN, EMAIL):
        assert value in text, value
    assert any(w.code == "pdf_ocr_pages" for w in loaded.warnings)
    assert not any(w.blocking for w in loaded.warnings)
    analysis = analyzer.analyze(loaded.document)
    found = {e.original_text for e in analysis.entities}
    assert {IIN, EMAIL} <= found
    outcome = export_document(loaded, analysis, AnonymizationMode.PLACEHOLDER)
    # Verification read the output again with OCR and found none of the values.
    assert outcome.report.verification.passed
    again = load_document(SourceFile("out.pdf", outcome.data))
    output_text = "\n".join(b.text for b in again.document.blocks)
    for value in (IIN, EMAIL):
        assert value not in output_text


@pytest.mark.ocr
@pytest.mark.usefixtures("real_ocr")
def test_engine_finds_tesseract() -> None:
    assert find_tesseract() is not None
    engine = default_ocr()
    assert engine is not None
    assert "kaz" in engine.name


def form_png() -> bytes:
    """A picture of the text in colour, cropped to it, as a photo or screenshot of a form."""
    original = pymupdf.open()
    page = original.new_page(width=420, height=40 + 24 * len(TEXT))
    page.insert_font(fontname="F0", fontfile=ARIAL)
    for number, line in enumerate(TEXT):
        page.insert_text(
            (20, 30 + 24 * number), line, fontname="F0", fontsize=12, color=(0.1, 0.1, 0.4)
        )
    return bytes(page.get_pixmap(dpi=200).tobytes("png"))


@pytest.mark.ocr
@pytest.mark.usefixtures("real_ocr")
@pytest.mark.parametrize("name", ["Models", "Модели", "Нұрлан"])
def test_models_in_a_folder_of_any_name_work_or_are_refused_at_once(
    tmp_path: Path, name: str
) -> None:
    """The model store is in the user's own folder. Tesseract for Windows cannot open a
    path with letters its code page lacks: said at once, not by a failure on every scan."""
    folder = tmp_path / name / MODEL_DIRECTORY
    shutil.copytree(models_dir() / MODEL_DIRECTORY, folder)
    if sys.platform == "win32" and "?" in name.encode("mbcs", "replace").decode("mbcs"):
        with pytest.raises(OcrUnavailableError, match="PRIVACY_ENGINE_MODELS_DIR"):
            TesseractOcr(folder)
        return
    text = " ".join(word.text for word in TesseractOcr(folder).recognize(form_png()).words)
    assert IIN in text
    assert EMAIL in text


def assert_read_and_removed(loaded: LoadedDocument, analyzer: Analyzer) -> None:
    images = [b for b in loaded.document.blocks if b.kind is BlockKind.IMAGE_TEXT]
    text = "\n".join(b.text for b in images)
    for value in (IIN, EMAIL):
        assert value in text, value
    assert any(w.code == "images_ocr" for w in loaded.warnings)
    analysis = analyzer.analyze(loaded.document)
    assert {IIN, EMAIL} <= {e.original_text for e in analysis.entities}
    outcome = export_document(loaded, analysis, AnonymizationMode.PLACEHOLDER)
    # Verification read the output's image again with OCR and found none of the values.
    assert outcome.report.verification.passed
    again = load_document(SourceFile(loaded.source.name, outcome.data))
    output_text = "\n".join(b.text for b in again.document.blocks)
    for value in (IIN, EMAIL):
        assert value not in output_text


@pytest.mark.ocr
@pytest.mark.models
@pytest.mark.usefixtures("real_ocr")
def test_image_file_is_read_anonymized_and_checked(analyzer: Analyzer) -> None:
    assert_read_and_removed(load_document(SourceFile("form.png", form_png())), analyzer)


@pytest.mark.ocr
@pytest.mark.models
@pytest.mark.usefixtures("real_ocr")
def test_pdf_image_on_a_text_page_is_read_anonymized_and_checked(analyzer: Analyzer) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Attachment 1: the applicant's form, as received by e-mail.")
    page.insert_image(pymupdf.Rect(72, 100, 450, 260), stream=form_png())
    loaded = load_document(SourceFile("letter.pdf", document.tobytes()))
    assert not any(w.code == "pdf_ocr_pages" for w in loaded.warnings)  # not a scan
    assert_read_and_removed(loaded, analyzer)


def test_unsure_words_are_read_again_but_stay_unsure() -> None:
    """A word read again on its own takes the better reading's text; the page keeps the
    first reading's confidence, so it still goes to review."""
    engine = object.__new__(TesseractOcr)
    engine.languages = ("kaz", "rus", "eng")
    engine.reread = True
    image = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 400, 100), 0)
    image.clear_with(255)
    first = OcrPage(
        400,
        100,
        (
            OcrWord("Почта:", (10, 40, 90, 60), 0.95, 1, 1),
            OcrWord("ехатрlе", (100, 40, 220, 60), 0.5, 1, 1),
        ),
    )
    calls: list[tuple[str, ...]] = []

    def run(data: bytes, languages: tuple[str, ...]) -> OcrPage:
        calls.append(tuple(languages))
        if len(calls) == 1:
            return first
        crop = pymupdf.Pixmap(data)
        word = OcrWord("example", (20, 10, crop.width - 20, 30), 0.92, 1, 1)
        return OcrPage(crop.width, crop.height, (word,))

    engine._run = run  # type: ignore[method-assign]
    page = engine.recognize(image.tobytes("png"))
    assert [w.text for w in page.words] == ["Почта:", "example"]
    assert page.words[1].confidence == 0.5
    assert page.words[1].box == (100, 40, 220, 60)
    assert page.unsure
    assert calls == [("kaz", "rus", "eng"), ("eng",)]  # confident in English: no third run


@pytest.mark.parametrize(
    ("own", "in_engine", "name"),
    [
        (True, False, "Tesseract (kaz+eng)"),
        (False, True, "Tesseract (kaz+eng, in the engine's sandbox)"),
        (False, False, "Tesseract (kaz+eng, not sandboxed)"),
    ],
)
def test_the_name_says_which_sandbox_holds_tesseract(
    monkeypatch: pytest.MonkeyPatch, own: bool, in_engine: bool, name: str
) -> None:
    import engine.ocr.tesseract as tesseract

    monkeypatch.setattr(tesseract, "process_sandboxed", lambda: in_engine)
    ocr = object.__new__(TesseractOcr)
    ocr.languages = ("kaz", "eng")
    ocr.sandboxed = own
    assert ocr.name == name
