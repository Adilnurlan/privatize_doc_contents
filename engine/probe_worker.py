"""The probe's child process: reads one document as the engine would, and nothing else.

Run as ``python -I -m engine.probe_worker FORMAT SUFFIX`` with the document on stdin, by
:mod:`engine.core.pipeline.probe`, which limits its time and memory and kills it past
them. It prints ``done`` when the reading ended, however it ended: a document the
parser refuses is refused again, with its real error, by the engine's own reading.

* No OCR: images and scanned pages are decoded and rendered as for OCR, then given to
  an engine that reads nothing.
* No models, no network (blocked first), no logs; stderr is discarded by the parent.
* On macOS it runs in the sandbox that denies network access and file writes.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import warnings


def main() -> None:
    from engine.offline import block_network

    block_network()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    # The answer has a pipe of its own: whatever MuPDF prints about a damaged file goes
    # nowhere. It is no answer, and nobody reads it: a full pipe would stop the reader.
    answer = os.fdopen(os.dup(1), "wb")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    document_format, suffix = sys.argv[1], sys.argv[2]
    data = sys.stdin.buffer.read()
    # Any ending is an ending: the engine reads the document again, with its own errors.
    with contextlib.suppress(Exception):
        _read(document_format, suffix, data)
    answer.write(b"done\n")
    answer.flush()
    os._exit(0)  # no teardown: nothing to keep


def _read(document_format: str, suffix: str, data: bytes) -> None:
    from engine.ocr.base import OcrPage
    from engine.parsers.base import Parser, SourceFile

    class ReadsNothing:
        name = "probe"

        def recognize(self, image: bytes) -> OcrPage:
            return OcrPage(0, 0, ())

    def ocr() -> ReadsNothing:
        return ReadsNothing()

    parser: Parser
    if document_format == "pdf":
        from engine.parsers.pdf import PdfParser

        parser = PdfParser(ocr)
    elif document_format == "docx":
        from engine.parsers.docx import DocxParser

        parser = DocxParser(ocr)
    elif document_format == "xlsx":
        from engine.parsers.xlsx import XlsxParser

        parser = XlsxParser(ocr)
    elif document_format == "image":
        from engine.parsers.image import ImageParser

        parser = ImageParser(ocr)
    elif document_format == "csv":
        from engine.parsers.delimited import CsvParser

        parser = CsvParser()
    elif document_format == "text":
        from engine.parsers.text import TextParser

        parser = TextParser()
    else:
        raise SystemExit(2)
    parser.parse(SourceFile(f"document{suffix}", data))


if __name__ == "__main__":
    main()
