"""Reading sources and writing results.

* A source is read into memory once, with a size limit; no temporary copies are made.
* Writes are atomic (temporary file in the target directory, then rename), and an
  existing file is only replaced when asked to.
* Analysis files contain original values: they are encrypted with the storage key
  (AES-256-GCM, the key in the system's keychain: :mod:`engine.storage.keys`) and
  created with mode 0600. Such a file opens only for this user on this computer, and
  not at all once the key is deleted ("delete all mappings"). Reports hold no values.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from engine import windows
from engine.core.detection.models import AnalysisResult
from engine.core.pipeline.report import DocumentReport
from engine.parsers.base import DocumentError, SourceFile
from engine.paths import replace_file
from engine.storage.keys import KeyStore, default_key_store, load_or_create_key
from engine.storage.sealed import SealedError, is_sealed, open_sealed, seal

__all__ = [
    "ANALYSIS_SUFFIX",
    "MAX_SOURCE_BYTES",
    "read_analysis",
    "read_source",
    "write_output",
    "write_private",
    "write_report",
    "write_restored",
]

MAX_SOURCE_BYTES = 200 * 2**20
ANALYSIS_SUFFIX = ".analysis"
_ANALYSIS_CONTEXT = b"analysis file\n"
_PRIVATE = 0o600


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
        if sys.platform != "win32":
            os.fchmod(fd, mode)
        elif mode == _PRIVATE:  # another file is open to whom its folder is
            windows.make_private(Path(tmp))
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        replace_file(Path(tmp), path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_private(
    path: Path, analysis: AnalysisResult, overwrite: bool = False, keys: KeyStore | None = None
) -> None:
    """Write an analysis file (it contains original values): encrypted, owner-only.
    Raises :class:`engine.storage.keys.KeyStoreUnavailable` without a safe key store."""
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    key = load_or_create_key(keys or default_key_store())
    sealed = seal(key, analysis.model_dump_json().encode("utf-8"), _ANALYSIS_CONTEXT)
    _atomic_write(path, sealed, _PRIVATE, overwrite)


def write_output(path: Path, data: bytes, overwrite: bool = False) -> None:
    """Write an anonymized document."""
    _atomic_write(path, data, 0o644, overwrite)


def write_restored(path: Path, text: str, overwrite: bool = False) -> None:
    """Write a text with the originals put back: owner-readable only."""
    _atomic_write(path, text.encode("utf-8"), _PRIVATE, overwrite)


def write_report(path: Path, report: DocumentReport, overwrite: bool = False) -> None:
    """Write a document report (counts and warnings only, no values)."""
    _atomic_write(path, report.model_dump_json(indent=2).encode("utf-8"), 0o644, overwrite)


def read_analysis(path: Path, keys: KeyStore | None = None) -> AnalysisResult:
    """Raises :class:`SealedError` for a file that is not an encrypted analysis (an older,
    unencrypted one) or whose key is gone."""
    blob = path.read_bytes()
    if not is_sealed(blob):
        raise SealedError("not an encrypted analysis file (an older format?)")
    key = (keys or default_key_store()).load()
    if key is None:
        raise SealedError("the key that encrypted it is gone")
    return AnalysisResult.model_validate_json(open_sealed(key, blob, _ANALYSIS_CONTEXT))
