"""Plain text.

* Decoded as UTF-8 (a BOM is accepted). If that fails, Windows-1251 is tried, which is
  common for Russian and Kazakh documents; a warning says so. Anything else is rejected
  instead of guessed.
* Line endings are preserved exactly. Blocks are paragraphs (see ``text_builder``).
"""

from __future__ import annotations

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import DocumentFormat
from engine.core.document_ir.text_builder import build_text_document
from engine.parsers.base import DocumentError, ParseResult, SourceFile, UnsupportedEncodingError

__all__ = ["MAX_TEXT_BYTES", "TextParser", "decode_text"]

MAX_TEXT_BYTES = 50 * 2**20


def decode_text(data: bytes) -> tuple[str, list[ProcessingWarning]]:
    if len(data) > MAX_TEXT_BYTES:
        raise DocumentError(f"text file is larger than {MAX_TEXT_BYTES // 2**20} MiB")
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
    return text, warnings


class TextParser:
    def parse(self, source: SourceFile) -> ParseResult:
        text, warnings = decode_text(source.data)
        document = build_text_document(
            text,
            source_name=source.name,
            source_sha256=source.sha256,
            document_format=DocumentFormat.TEXT,
        )
        return ParseResult(document, warnings)

    def surfaces(self, source: SourceFile) -> list[str]:
        return [decode_text(source.data)[0]]
