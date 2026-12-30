"""Tesseract 5 as the OCR engine (ADR 0018).

Tesseract runs as a separate program: the page image goes to it on standard input and
the words come back as TSV on standard output, so the image is never written to disk.
It gets a minimal environment and the model directory by argument. On macOS it runs in a
sandbox (``sandbox-exec``) that denies it any network access and any file write, so
even a compromised or misconfigured build cannot send or keep a page; the Homebrew build
has no network library to begin with. Other systems run it without that sandbox. The
models are the ``tessdata_best`` files for English, Russian
and Kazakh, kept in the model store with a manifest of their hashes like the other
models, and checked before first use.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from engine import windows
from engine.models.registry import MODELS_DIR_ENV, verify_model_dir
from engine.ocr.base import WORD_CONFIDENCE, OcrError, OcrPage, OcrUnavailableError, OcrWord
from engine.sandbox import process_sandboxed, sandbox_available, sandboxed

__all__ = ["LANGUAGES", "MODEL_DIRECTORY", "TesseractOcr", "find_tesseract"]

MODEL_DIRECTORY = "tesseract-best"
# Kazakh first: its model knows the Kazakh letters, and Tesseract prefers the first
# language where several read a word equally well.
LANGUAGES = ("kaz", "rus", "eng")
TIMEOUT_SECONDS = 300
# Unsure words read again on their own (ADR 0019): at most this many per image, with
# English alone and then with every language.
REREAD_LIMIT = 40
REREAD_LANGUAGES = ("eng",)
# Where the binary is looked for besides PATH (an app started from the Dock gets a
# minimal PATH).
_KNOWN_PLACES = ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", "/usr/bin/tesseract")
_HOW_TO_INSTALL = (
    "winget install tesseract-ocr.tesseract"
    if sys.platform == "win32"
    else "macOS: brew install tesseract"
)
_TSV_COLUMNS = 12
_WORD_LEVEL = "5"


# The installers for Windows do not add Tesseract to PATH.
_WINDOWS_PLACES = (
    ("PROGRAMFILES", "Tesseract-OCR"),
    ("LOCALAPPDATA", "Programs/Tesseract-OCR"),
    ("LOCALAPPDATA", "Tesseract-OCR"),
)


def find_tesseract() -> Path | None:
    if sys.platform == "win32":
        return _find_on_windows()
    found = shutil.which("tesseract")
    if found:
        return Path(found)
    for place in _KNOWN_PLACES:
        if os.access(place, os.X_OK):
            return Path(place)
    return None


def _find_on_windows() -> Path | None:
    """Where the installers put it, then the folders of PATH. Not ``shutil.which``: it looks
    in the current folder first, and a program lying among the documents would be run."""
    folders = [
        Path(os.environ[variable], folder)
        for variable, folder in _WINDOWS_PLACES
        if os.environ.get(variable)
    ]
    folders += [Path(entry) for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    for folder in folders:
        program = folder / "tesseract.exe"
        if folder.is_absolute() and program.is_file():
            return program
    return None


def _readable_by_tesseract(folder: Path) -> bool:
    """Whether Windows' old code page has every letter of the real path. Russian Windows'
    has the Russian letters, not the Kazakh ones ("ұ"); English Windows' has neither.
    Tesseract resolves links and short names itself, so those do not help."""
    try:
        os.path.realpath(folder).encode("mbcs")
    except UnicodeEncodeError:
        return False
    return True


class TesseractOcr:
    def __init__(
        self,
        model_dir: Path,
        binary: Path | None = None,
        languages: Sequence[str] = LANGUAGES,
        threads: int = 4,
        reread: bool = True,
    ) -> None:
        found = binary or find_tesseract()
        if found is None:
            raise OcrUnavailableError(f"Tesseract is not installed ({_HOW_TO_INSTALL}).")
        verify_model_dir(model_dir)
        missing = [lang for lang in languages if not (model_dir / f"{lang}.traineddata").is_file()]
        if missing:
            raise OcrUnavailableError(f"OCR models missing from {model_dir}: {', '.join(missing)}")
        if sys.platform == "win32" and not _readable_by_tesseract(model_dir):
            raise OcrUnavailableError(
                f"Tesseract for Windows cannot open {model_dir}: the path has letters outside "
                f"the system's code page. Put the models in a folder with a Latin name and set "
                f"{MODELS_DIR_ENV} to it."
            )
        self.binary = found
        self.model_dir = model_dir
        self.languages = tuple(languages)
        self.threads = threads
        self.reread = reread
        self.sandboxed = _sandbox_works()

    @property
    def name(self) -> str:
        sandbox = (
            ""
            if self.sandboxed
            else ", in the engine's sandbox"
            if process_sandboxed()
            else ", not sandboxed"
        )
        return f"Tesseract ({'+'.join(self.languages)}{sandbox})"

    def recognize(self, image: bytes) -> OcrPage:
        """Read the page, then read again, on its own, each word it was unsure of."""
        page = self._run(image, self.languages)
        unsure = [i for i, w in enumerate(page.words) if w.confidence < WORD_CONFIDENCE]
        if not unsure or not self.reread:
            return page
        return self._reread(image, page, unsure[:REREAD_LIMIT])

    def _reread(self, image: bytes, page: OcrPage, unsure: list[int]) -> OcrPage:
        """A second look at unsure words: a short Latin word inside Cyrillic text (an
        e-mail address) is often read with the Cyrillic models as Cyrillic look-alikes;
        cut out on its own, it is read right. The most confident reading's text is kept,
        in the word's original box, with the first reading's confidence: a word OCR was
        unsure of keeps the page under review (on the benchmark, a confident second
        reading was not a more accurate one)."""
        import pymupdf

        try:
            source = pymupdf.Pixmap(image)
        except Exception as error:  # MuPDF raises its own error types
            raise OcrError("the image cannot be decoded") from error
        words = list(page.words)
        for index in unsure:
            word = words[index]
            x0, y0, x1, y1 = word.box
            height = y1 - y0
            clip = pymupdf.IRect(
                max(int(x0 - height), 0),
                max(int(y0 - height / 2), 0),
                min(int(x1 + height), source.width),
                min(int(y1 + height / 2), source.height),
            )
            if clip.is_empty:
                continue
            crop = pymupdf.Pixmap(source, source.width, source.height, clip)
            inside = (x0 - clip.x0, x1 - clip.x0)
            best = word.confidence
            for languages in (REREAD_LANGUAGES, self.languages):
                again = _match(self._run(crop.tobytes("png"), languages), inside)
                if again is not None and again.confidence > best:
                    best = again.confidence
                    words[index] = replace(word, text=again.text)
                if best >= WORD_CONFIDENCE:
                    break
        return OcrPage(page.width, page.height, tuple(words))

    def _run(self, image: bytes, languages: Sequence[str]) -> OcrPage:
        command = [
            str(self.binary),
            "stdin",
            "stdout",
            "-l",
            "+".join(languages),
            "--tessdata-dir",
            str(self.model_dir),
            "--psm",
            "3",  # automatic page segmentation
            "-c",
            "tessedit_create_tsv=1",
        ]
        if self.sandboxed:
            command = sandboxed(command)
        try:
            completed = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
                command,
                input=image,
                capture_output=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
                env={
                    **windows.SYSTEM_ENV,
                    "OMP_THREAD_LIMIT": str(self.threads),
                    "LC_ALL": "C",
                },
                creationflags=windows.NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise OcrError(f"Tesseract could not run: {type(error).__name__}") from error
        if completed.returncode != 0:
            # stderr names files and options, never recognized text.
            raise OcrError(f"Tesseract failed with exit code {completed.returncode}")
        return parse_tsv(completed.stdout.decode("utf-8", errors="replace"))


def _match(page: OcrPage, span: tuple[float, float]) -> OcrWord | None:
    """The word of a re-read crop that covers most of the original word's width."""
    start, end = span
    best, best_overlap = None, 0.5 * (end - start)
    for word in page.words:
        overlap = min(end, word.box[2]) - max(start, word.box[0])
        if overlap > best_overlap:
            best, best_overlap = word, overlap
    return best


def _sandbox_works() -> bool:
    """A process that is itself sandboxed cannot start another sandbox; Tesseract then
    runs without one, and the engine's name says so (shown by ``privacy-engine doctor``)."""
    return sandbox_available()


def parse_tsv(tsv: str) -> OcrPage:
    """Words of Tesseract's TSV output, in its reading order."""
    width = height = 0
    words: list[OcrWord] = []
    blocks: dict[tuple[str, str], int] = {}
    lines: dict[tuple[str, str, str], int] = {}
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < _TSV_COLUMNS:
            continue
        level, _, block, paragraph, line, _, left, top, w, h, conf = cells[:11]
        text = "\t".join(cells[11:]).strip()
        if level == "1":
            width, height = int(w), int(h)
        if level != _WORD_LEVEL or not text:
            continue
        x, y = int(left), int(top)
        block_number = blocks.setdefault((block, paragraph), len(blocks) + 1)
        line_number = lines.setdefault((block, paragraph, line), len(lines) + 1)
        words.append(
            OcrWord(
                text,
                (x, y, x + int(w), y + int(h)),
                max(0.0, min(float(conf), 100.0)) / 100,
                block_number,
                line_number,
            )
        )
    if not width or not height:
        raise OcrError("Tesseract returned no page size")
    return OcrPage(width, height, tuple(words))
