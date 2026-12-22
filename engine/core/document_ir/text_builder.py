"""Build a :class:`DocumentIR` from plain text.

Blocks are paragraphs: runs of text separated by one or more blank lines. The separators
stay in ``DocumentIR.text`` untouched, so the anonymized document can be rebuilt
byte-for-byte outside the replaced spans.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePath

from engine.core.document_ir.models import DocumentFormat, DocumentIR, TextBlock

__all__ = ["build_text_document", "sha256_bytes", "sha256_text"]

# A lone \r must not match the first half of \r\n, or one CRLF would count as two breaks.
_LINE_BREAK = r"(?:\r\n|\n|\r(?!\n))"
# A blank line: a line break, optional horizontal whitespace, another line break.
_PARAGRAPH_BREAK = re.compile(rf"{_LINE_BREAK}[ \t\f\v]*{_LINE_BREAK}(?:[ \t\f\v]*{_LINE_BREAK})*")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def build_text_document(
    text: str,
    source_name: str | None = None,
    source_sha256: str | None = None,
    document_format: DocumentFormat = DocumentFormat.TEXT,
) -> DocumentIR:
    """Split ``text`` into paragraph blocks.

    ``source_sha256`` is the hash of the file the text was decoded from; without a file
    (tests, the corpus) it is the hash of the UTF-8 text.
    """
    blocks: list[TextBlock] = []
    position = 0
    for separator in (*_PARAGRAPH_BREAK.finditer(text), None):
        end = separator.start() if separator else len(text)
        chunk = text[position:end]
        stripped_lead = len(chunk) - len(chunk.lstrip())
        body = chunk.strip()
        if body:
            blocks.append(
                TextBlock(id=f"b{len(blocks) + 1}", text=body, offset=position + stripped_lead)
            )
        if separator is None:
            break
        position = separator.end()
    return DocumentIR(
        format=document_format,
        source_name=PurePath(source_name).name if source_name else None,
        source_sha256=source_sha256 or sha256_text(text),
        text=text,
        blocks=tuple(blocks),
    )
