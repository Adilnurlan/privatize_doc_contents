"""Common intermediate representation (IR) of a document.

Parsers turn every supported format into a :class:`DocumentIR`: an ordered list of text
blocks plus where each block came from. Detection and anonymization work on blocks only,
so they never depend on a specific file format.

Offsets are Python string indices (Unicode code points), end-exclusive.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["BlockKind", "DocumentFormat", "DocumentIR", "Language", "SourceLocation", "TextBlock"]


class Language(StrEnum):
    EN = "en"
    RU = "ru"
    KK = "kk"
    UNKNOWN = "und"


class DocumentFormat(StrEnum):
    TEXT = "text"
    # Phase 2: PDF, DOCX, XLSX, CSV


class BlockKind(StrEnum):
    PARAGRAPH = "paragraph"


class SourceLocation(BaseModel):
    """Where a piece of text is in the source document. Extended per format in Phase 2."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str
    line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)


class TextBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    kind: BlockKind = BlockKind.PARAGRAPH
    text: str = Field(repr=False)
    # Absolute position of the block in the source text (plain-text formats only).
    offset: int = Field(ge=0)
    start_line: int = Field(ge=1)
    language: Language | None = None


class DocumentIR(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    format: Literal[DocumentFormat.TEXT] = DocumentFormat.TEXT
    # File name only, never the full path: paths can themselves be sensitive.
    source_name: str | None = None
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(repr=False)
    blocks: tuple[TextBlock, ...]

    @model_validator(mode="after")
    def _blocks_match_text(self) -> Self:
        ids: set[str] = set()
        previous_end = 0
        for block in self.blocks:
            if block.id in ids:
                raise ValueError("duplicate block id")
            ids.add(block.id)
            end = block.offset + len(block.text)
            if block.offset < previous_end or self.text[block.offset : end] != block.text:
                raise ValueError(f"block {block.id} does not match the document text")
            previous_end = end
        return self

    def block(self, block_id: str) -> TextBlock:
        for block in self.blocks:
            if block.id == block_id:
                return block
        raise KeyError(block_id)

    def location(self, block_id: str, start: int) -> SourceLocation:
        """1-based line and column of a block-relative offset."""
        block = self.block(block_id)
        absolute = block.offset + start
        line_start = max(self.text.rfind("\n", 0, absolute), self.text.rfind("\r", 0, absolute))
        line = _count_lines(self.text[:absolute]) + 1
        return SourceLocation(block_id=block_id, line=line, column=absolute - line_start)


def _count_lines(text: str) -> int:
    """Number of line breaks, treating \\r\\n, \\n and \\r as one break each."""
    return text.count("\n") + text.count("\r") - text.count("\r\n")
