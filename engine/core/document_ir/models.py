"""Common intermediate representation (IR) of a document.

Parsers turn every supported format into a :class:`DocumentIR`: an ordered list of text
blocks plus where each block came from. Detection and anonymization work on blocks only,
so they never depend on a specific file format.

Formats rebuilt from one text stream (plain text, CSV) also keep that stream in
``DocumentIR.text``, and each block records its ``offset`` in it. Structured formats
(DOCX, XLSX, PDF) have no single text: ``text`` is ``None`` and blocks say where they
come from through :class:`BlockOrigin` instead.

Offsets are Python string indices (Unicode code points), end-exclusive.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from enum import StrEnum
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

__all__ = [
    "CODE_KINDS",
    "BlockKind",
    "BlockOrigin",
    "DocumentFormat",
    "DocumentIR",
    "Language",
    "SourceLocation",
    "TextBlock",
    "cell_name",
]

# \r\n, \n or a lone \r: one line break each.
_LINE_BREAK = re.compile(r"\r\n|\n|\r")


class Language(StrEnum):
    EN = "en"
    RU = "ru"
    KK = "kk"
    UNKNOWN = "und"


class DocumentFormat(StrEnum):
    TEXT = "text"
    CSV = "csv"
    DOCX = "docx"
    XLSX = "xlsx"
    PDF = "pdf"
    IMAGE = "image"  # PNG, JPEG


class BlockKind(StrEnum):
    """What a block is. Formats add the kinds they need as they are implemented."""

    PARAGRAPH = "paragraph"
    TABLE_CELL = "table_cell"
    HEADER = "header"
    FOOTER = "footer"
    FOOTNOTE = "footnote"
    ENDNOTE = "endnote"
    COMMENT = "comment"
    TEXT_BOX = "text_box"
    # Text removed by a tracked change, read in its original context.
    DELETED_TEXT = "deleted_text"
    FIELD_CODE = "field_code"  # e.g. HYPERLINK "mailto:..."
    ALT_TEXT = "alt_text"
    HYPERLINK = "hyperlink"  # external link target
    METADATA = "metadata"
    # Name of a person who wrote, changed or commented on the file (document author,
    # comment and revision authors). Removed on export; a candidate person name, so
    # that copies of it in the text are found.
    AUTHOR = "author"
    CHART_TEXT = "chart_text"
    # Machine dates of the file: when it was created, saved or printed, when a revision or
    # a comment was made, the value a date picker stores. Nobody reads them as text, but
    # they can be the date of birth (a newborn's record made that day). One that gets a
    # replacement is removed on export: a placeholder is no date.
    TIMESTAMP = "timestamp"
    # Text read with OCR from an image (an image file, or an image in a document).
    IMAGE_TEXT = "image_text"
    # What a QR code on a page says, and one that is there but could not be read: its text
    # is then a name for it ("QR 1"). Added by the pipeline, not by a parser.
    CODE = "code"
    UNREAD_CODE = "unread_code"
    # Text found in a part the parser has no specific model for.
    OTHER_TEXT = "other_text"


CODE_KINDS = frozenset({BlockKind.CODE, BlockKind.UNREAD_CODE})


class BlockOrigin(BaseModel):
    """Where a block is in the source file. Only the fields that apply are set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page: int | None = Field(default=None, ge=1)
    # The page it is about on, where the format has none (DOCX): for finding one's way in
    # the review, never for a report or a location.
    about_page: int | None = Field(default=None, ge=1)
    # Package part, e.g. "word/header2.xml" (DOCX, XLSX).
    part: str | None = None
    sheet: str | None = Field(default=None, repr=False)  # sheet names can be sensitive
    cell: str | None = None  # "B4"
    row: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)
    # Rows and columns a merged cell takes, when more than one (DOCX, XLSX).
    row_span: int | None = Field(default=None, ge=2)
    column_span: int | None = Field(default=None, ge=2)
    # Table a cell belongs to, when a part has several (DOCX).
    table: str | None = None
    paragraph: int | None = Field(default=None, ge=1)
    # Metadata field name, e.g. "core:title".
    field: str | None = None


class SourceLocation(BaseModel):
    """Where a piece of text is: the block's origin plus a line and column.

    ``line`` and ``column`` are 1-based. They count from the start of the file for
    formats with a text stream, from the start of the block otherwise.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str
    line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)
    page: int | None = Field(default=None, ge=1)
    part: str | None = None
    sheet: str | None = Field(default=None, repr=False)
    cell: str | None = None
    row: int | None = Field(default=None, ge=1)
    paragraph: int | None = Field(default=None, ge=1)
    field: str | None = None


class TextBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    kind: BlockKind = BlockKind.PARAGRAPH
    text: str = Field(repr=False)
    # Position of the block in ``DocumentIR.text``; ``None`` when there is no text stream.
    offset: int | None = Field(default=None, ge=0)
    origin: BlockOrigin = BlockOrigin()
    language: Language | None = None


class DocumentIR(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    format: DocumentFormat = DocumentFormat.TEXT
    # File name only, never the full path: paths can themselves be sensitive.
    source_name: str | None = None
    # SHA-256 of the source as read (file bytes); binds an analysis to one exact file.
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str | None = Field(default=None, repr=False)
    blocks: tuple[TextBlock, ...]
    _block_index: dict[str, int] | None = PrivateAttr(default=None)
    _line_starts: list[int] | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _blocks_match_text(self) -> Self:
        ids: set[str] = set()
        previous_end = 0
        for block in self.blocks:
            if block.id in ids:
                raise ValueError("duplicate block id")
            ids.add(block.id)
            if self.text is None:
                if block.offset is not None:
                    raise ValueError(f"block {block.id} has an offset but there is no text")
                continue
            if block.offset is None:
                raise ValueError(f"block {block.id} has no offset in the document text")
            end = block.offset + len(block.text)
            if block.offset < previous_end or self.text[block.offset : end] != block.text:
                raise ValueError(f"block {block.id} does not match the document text")
            previous_end = end
        return self

    def block(self, block_id: str) -> TextBlock:
        index = self._index().get(block_id)
        if index is None:
            raise KeyError(block_id)
        return self.blocks[index]

    def follows(self) -> tuple[bool, ...]:
        """For each block, whether its text may go on from the block before it, as a
        company's name on two lines of a title page does: the next paragraph, or the next
        cell of the same table. The cells of a spreadsheet or a CSV are values of their own."""
        if self.format in (DocumentFormat.XLSX, DocumentFormat.CSV):
            return (False,) * len(self.blocks)
        return tuple(
            number > 0 and _goes_on(self.blocks[number - 1], block)
            for number, block in enumerate(self.blocks)
        )

    def _index(self) -> dict[str, int]:
        if self._block_index is None:
            self._block_index = {block.id: i for i, block in enumerate(self.blocks)}
        return self._block_index

    def location(self, block_id: str, start: int) -> SourceLocation:
        """Location of a block-relative offset: origin fields plus 1-based line/column."""
        block = self.block(block_id)
        if self.text is not None and block.offset is not None:
            if self._line_starts is None:  # built once: documents can have many entities
                self._line_starts = _line_starts(self.text)
            line_starts, absolute = self._line_starts, block.offset + start
        else:
            line_starts, absolute = _line_starts(block.text), start
        line = bisect_right(line_starts, absolute)
        origin = block.origin
        return SourceLocation(
            block_id=block_id,
            line=line,
            column=absolute - line_starts[line - 1] + 1,
            page=origin.page,
            part=origin.part,
            sheet=origin.sheet,
            cell=origin.cell,
            row=origin.row,
            paragraph=origin.paragraph,
            field=origin.field,
        )


_FLOWING = frozenset(
    {
        BlockKind.PARAGRAPH,
        BlockKind.TABLE_CELL,
        BlockKind.HEADER,
        BlockKind.FOOTER,
        BlockKind.FOOTNOTE,
        BlockKind.ENDNOTE,
        BlockKind.TEXT_BOX,
        BlockKind.IMAGE_TEXT,
    }
)


def _goes_on(before: TextBlock, block: TextBlock) -> bool:
    return (
        block.kind is before.kind
        and block.kind in _FLOWING
        and (block.origin.part, block.origin.table) == (before.origin.part, before.origin.table)
        and (block.origin.page or 0) - (before.origin.page or 0) in (0, 1)
    )


def _line_starts(text: str) -> list[int]:
    """Offsets at which lines start. A position inside \\r\\n belongs to the first line."""
    return [0, *(match.end() for match in _LINE_BREAK.finditer(text))]


def cell_name(row: int, column: int) -> str:
    """Spreadsheet-style cell name: ``cell_name(4, 2) == "B4"``."""
    letters = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return f"{letters}{row}"
