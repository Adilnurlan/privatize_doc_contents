"""Build a :class:`DocumentIR` from plain text.

Blocks are paragraphs: runs of text separated by one or more blank lines. The separators
stay in ``DocumentIR.text`` untouched, so the anonymized document can be rebuilt
byte-for-byte outside the replaced spans.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePath

from engine.core.document_ir.models import DocumentIR, TextBlock

__all__ = ["build_text_document", "sha256_text"]

# A lone \r must not match the first half of \r\n, or one CRLF would count as two breaks.
_LINE_BREAK = r"(?:\r\n|\n|\r(?!\n))"
# A blank line: a line break, optional horizontal whitespace, another line break.
_PARAGRAPH_BREAK = re.compile(rf"{_LINE_BREAK}[ \t\f\v]*{_LINE_BREAK}(?:[ \t\f\v]*{_LINE_BREAK})*")
_LINE_BREAK_RE = re.compile(_LINE_BREAK)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_text_document(text: str, source_name: str | None = None) -> DocumentIR:
    blocks: list[TextBlock] = []
    position = 0
    line = 1
    for separator in (*_PARAGRAPH_BREAK.finditer(text), None):
        end = separator.start() if separator else len(text)
        chunk = text[position:end]
        stripped_lead = len(chunk) - len(chunk.lstrip())
        body = chunk.strip()
        if body:
            leading = chunk[:stripped_lead]
            blocks.append(
                TextBlock(
                    id=f"b{len(blocks) + 1}",
                    text=body,
                    offset=position + stripped_lead,
                    start_line=line + len(_LINE_BREAK_RE.findall(leading)),
                )
            )
        if separator is None:
            break
        line += len(_LINE_BREAK_RE.findall(text[position : separator.end()]))
        position = separator.end()
    return DocumentIR(
        source_name=PurePath(source_name).name if source_name else None,
        content_sha256=sha256_text(text),
        text=text,
        blocks=tuple(blocks),
    )
