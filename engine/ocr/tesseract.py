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
from pathlib import Path

from engine.models.registry import verify_model_dir
from engine.ocr.base import OcrError, OcrPage, OcrUnavailableError, OcrWord

__all__ = ["LANGUAGES", "MODEL_DIRECTORY", "TesseractOcr", "find_tesseract"]

MODEL_DIRECTORY = "tesseract-best"
# Kazakh first: its model knows the Kazakh letters, and Tesseract prefers the first
# language where several read a word equally well.
LANGUAGES = ("kaz", "rus", "eng")
TIMEOUT_SECONDS = 300
# Where the binary is looked for besides PATH (an app started from the Dock gets a
# minimal PATH).
_KNOWN_PLACES = ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", "/usr/bin/tesseract")
_SANDBOX = Path("/usr/bin/sandbox-exec")
# No network, no writes except to /dev/null (results go to the pipe).
SANDBOX_PROFILE = (
    "(version 1)(allow default)(deny network*)"
    '(deny file-write* (require-not (literal "/dev/null")))'
)
_TSV_COLUMNS = 12
_WORD_LEVEL = "5"


def find_tesseract() -> Path | None:
    found = shutil.which("tesseract")
    if found:
        return Path(found)
    for place in _KNOWN_PLACES:
        if os.access(place, os.X_OK):
            return Path(place)
    return None


class TesseractOcr:
    def __init__(
        self,
        model_dir: Path,
        binary: Path | None = None,
        languages: Sequence[str] = LANGUAGES,
        threads: int = 4,
    ) -> None:
        found = binary or find_tesseract()
        if found is None:
            raise OcrUnavailableError("Tesseract is not installed (macOS: brew install tesseract).")
        verify_model_dir(model_dir)
        missing = [lang for lang in languages if not (model_dir / f"{lang}.traineddata").is_file()]
        if missing:
            raise OcrUnavailableError(f"OCR models missing from {model_dir}: {', '.join(missing)}")
        self.binary = found
        self.model_dir = model_dir
        self.languages = tuple(languages)
        self.threads = threads
        self.sandboxed = _sandbox_works()

    @property
    def name(self) -> str:
        sandbox = "" if self.sandboxed else ", not sandboxed"
        return f"Tesseract ({'+'.join(self.languages)}{sandbox})"

    def recognize(self, image: bytes) -> OcrPage:
        command = [
            str(self.binary),
            "stdin",
            "stdout",
            "-l",
            "+".join(self.languages),
            "--tessdata-dir",
            str(self.model_dir),
            "--psm",
            "3",  # automatic page segmentation
            "-c",
            "tessedit_create_tsv=1",
        ]
        if self.sandboxed:
            command = [str(_SANDBOX), "-p", SANDBOX_PROFILE, *command]
        try:
            completed = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
                command,
                input=image,
                capture_output=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
                env={"OMP_THREAD_LIMIT": str(self.threads), "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise OcrError(f"Tesseract could not run: {type(error).__name__}") from error
        if completed.returncode != 0:
            # stderr names files and options, never recognized text.
            raise OcrError(f"Tesseract failed with exit code {completed.returncode}")
        return parse_tsv(completed.stdout.decode("utf-8", errors="replace"))


def _sandbox_works() -> bool:
    """Whether programs can be run in the sandbox here. A process that is itself
    sandboxed cannot start another sandbox; Tesseract then runs without one, and the
    engine's name says so (shown by ``privacy-engine doctor``)."""
    if sys.platform != "darwin" or not _SANDBOX.is_file():
        return False
    try:
        probe = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            [str(_SANDBOX), "-p", SANDBOX_PROFILE, "/usr/bin/true"],
            capture_output=True,
            timeout=30,
            check=False,
            env={},
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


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
