"""Plain-text pipeline: read -> analyze -> (review) -> anonymize -> write.

File handling rules:

* Text is decoded as UTF-8 (a BOM is accepted). If that fails, Windows-1251 is tried,
  which is common for Russian and Kazakh documents; a warning says so. Anything else is
  rejected instead of guessed.
* Line endings are preserved exactly.
* Files that contain original values (analysis files) are created with mode 0600, and an
  existing file is only replaced when asked to.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from engine.core.detection.models import AnalysisResult, ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.core.document_ir.text_builder import build_text_document

__all__ = [
    "UnsupportedEncodingError",
    "read_analysis",
    "read_text_document",
    "write_private",
    "write_text",
]

MAX_TEXT_BYTES = 50 * 2**20


class UnsupportedEncodingError(ValueError):
    pass


def read_text_document(path: Path) -> tuple[DocumentIR, list[ProcessingWarning]]:
    data = path.read_bytes()
    if len(data) > MAX_TEXT_BYTES:
        raise ValueError(f"file is larger than {MAX_TEXT_BYTES // 2**20} MiB")
    warnings: list[ProcessingWarning] = []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1251")
        except UnicodeDecodeError as error:
            raise UnsupportedEncodingError("file is neither UTF-8 nor Windows-1251") from error
        warnings.append(
            ProcessingWarning(
                code="encoding_cp1251",
                message="File was not UTF-8; decoded as Windows-1251. Output is UTF-8.",
            )
        )
    if "\x00" in text:
        raise UnsupportedEncodingError("file looks binary (contains NUL bytes)")
    return build_text_document(text, source_name=path.name), warnings


def _atomic_write(path: Path, data: bytes, mode: int, overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    directory = path.parent if str(path.parent) else Path(".")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".privacy-engine-", suffix=".tmp")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_private(path: Path, analysis: AnalysisResult, overwrite: bool = False) -> None:
    """Write an analysis file (it contains original values) readable by the owner only."""
    _atomic_write(path, analysis.model_dump_json(indent=2).encode("utf-8"), 0o600, overwrite)


def write_text(path: Path, text: str, overwrite: bool = False) -> None:
    _atomic_write(path, text.encode("utf-8"), 0o644, overwrite)


def read_analysis(path: Path) -> AnalysisResult:
    return AnalysisResult.model_validate_json(path.read_bytes())
