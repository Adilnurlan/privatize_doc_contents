"""Reading sources and writing results.

* A source is read into memory once, with a size limit; no temporary copies are made.
* Writes are atomic (temporary file in the target directory, then rename), and an
  existing file is only replaced when asked to.
* Analysis files contain original values: they are created with mode 0600. Reports
  hold no values.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from engine.core.detection.models import AnalysisResult
from engine.core.pipeline.report import DocumentReport
from engine.parsers.base import DocumentError, SourceFile

__all__ = [
    "MAX_SOURCE_BYTES",
    "read_analysis",
    "read_source",
    "write_output",
    "write_private",
    "write_report",
]

MAX_SOURCE_BYTES = 200 * 2**20


def read_source(path: Path, max_bytes: int = MAX_SOURCE_BYTES) -> SourceFile:
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise DocumentError(f"file is larger than {max_bytes // 2**20} MiB")
    return SourceFile(path.name, data)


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


def write_output(path: Path, data: bytes, overwrite: bool = False) -> None:
    """Write an anonymized document."""
    _atomic_write(path, data, 0o644, overwrite)


def write_report(path: Path, report: DocumentReport, overwrite: bool = False) -> None:
    """Write a document report (counts and warnings only, no values)."""
    _atomic_write(path, report.model_dump_json(indent=2).encode("utf-8"), 0o644, overwrite)


def read_analysis(path: Path) -> AnalysisResult:
    return AnalysisResult.model_validate_json(path.read_bytes())
