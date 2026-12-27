"""Local OCR for scanned pages and images (ADR 0018, 0019).

:func:`default_ocr` gives the installed engine, or None when Tesseract or its models are
missing (scanned pages and image files then stay blocking, images in documents are
reported as not inspected). Results are cached in memory by
the image's hash: the exporter reads a page again and must get exactly the reading the
user reviewed, and verification reads unchanged pages of the output for free.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from functools import cache

from engine.ocr.base import OcrEngine, OcrError, OcrPage, OcrSource, OcrUnavailableError, OcrWord

__all__ = [
    "OCR_DISABLED_ENV",
    "CachingOcr",
    "OcrEngine",
    "OcrError",
    "OcrPage",
    "OcrSource",
    "OcrUnavailableError",
    "OcrWord",
    "default_ocr",
    "ocr_status",
]

# Set to 1 to run without OCR (scanned pages then block export, as without an engine).
OCR_DISABLED_ENV = "PRIVACY_ENGINE_NO_OCR"
# A page read in the review is read again by the export, and by its check: with fewer
# than a long scan has, each of them would wait for OCR of the whole document anew.
_CACHE_PAGES = 512


class CachingOcr:
    """An engine that remembers its last pages' results by image hash."""

    def __init__(self, engine: OcrEngine, size: int = _CACHE_PAGES) -> None:
        self._engine = engine
        self._size = size
        self._results: OrderedDict[str, OcrPage] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return self._engine.name

    def recognize(self, image: bytes) -> OcrPage:
        key = hashlib.sha256(image).hexdigest()
        with self._lock:
            if key in self._results:
                self._results.move_to_end(key)
                return self._results[key]
        page = self._engine.recognize(image)
        with self._lock:
            self._results[key] = page
            while len(self._results) > self._size:
                self._results.popitem(last=False)
        return page


@cache
def _installed() -> tuple[OcrEngine | None, str]:
    from engine.models.registry import ModelIntegrityError, ModelNotInstalledError, models_dir
    from engine.ocr.tesseract import MODEL_DIRECTORY, TesseractOcr

    try:
        engine = TesseractOcr(models_dir() / MODEL_DIRECTORY)
    except ModelNotInstalledError:
        return None, "OCR models are not installed (scripts/install_ocr_models.py)"
    except (OcrUnavailableError, ModelIntegrityError) as error:
        return None, str(error)
    return CachingOcr(engine), f"{engine.name}, models verified"


def default_ocr() -> OcrEngine | None:
    """The installed OCR engine, or None. Looked up once per process."""
    if os.environ.get(OCR_DISABLED_ENV) == "1":
        return None
    return _installed()[0]


def ocr_status() -> tuple[bool, str]:
    """Whether OCR is available, and a line saying what is installed or missing."""
    if os.environ.get(OCR_DISABLED_ENV) == "1":
        return False, f"disabled ({OCR_DISABLED_ENV}=1)"
    engine, message = _installed()
    return engine is not None, message
