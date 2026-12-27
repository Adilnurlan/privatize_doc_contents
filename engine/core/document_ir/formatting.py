"""How a document's text looks, for the review: what a person knows it by.

Not a part of the IR: detection, export and the saved analysis do not depend on it. A
handler reads it from the source when it is asked for.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.core.document_ir.models import BlockOrigin

__all__ = ["Align", "BlockFormat", "Formatting", "Picture", "TextSpan"]

Align = Literal["left", "center", "right", "justify"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TextSpan(_Model):
    """Characters ``start:end`` of a block's text."""

    start: int
    end: int
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False


class BlockFormat(_Model):
    heading: int | None = None  # 1 to 9
    align: Align | None = None
    indent: float = 0  # points, from the left
    # The number or bullet before a list item: not in the text, made up by Word.
    label: str | None = Field(default=None, repr=False)
    shaded: bool = False  # a cell with a colour behind it
    spans: tuple[TextSpan, ...] = ()


class Picture(_Model):
    origin: BlockOrigin
    # The block it stands before; None: after the last one.
    before: str | None = None
    # The image part; blocks read from it with OCR have it as their ``origin.part``.
    part: str | None = None
    width: float | None = None  # points
    align: Align | None = None
    ratio: float | None = None  # height to width
    shown: bool = True  # False: a format that is not drawn (EMF, a linked file ...)


class Formatting(_Model):
    blocks: dict[str, BlockFormat] = {}
    pictures: tuple[Picture, ...] = ()
