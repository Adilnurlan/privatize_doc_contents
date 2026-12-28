"""What every format parser provides.

A parser turns the bytes of one file into a :class:`DocumentIR`. Parsing must be
deterministic: the exporter parses the original again and relies on getting the same
blocks with the same ids.

``surfaces`` returns every piece of text a reader could get out of a file: the blocks,
and anything else the format can hide text in (metadata, raw XML parts, ...). Export
verification searches the surfaces of the *output* file, so a parser should rather
return too much than too little.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Protocol

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.layout import PageLayout
from engine.core.document_ir.models import DocumentIR

__all__ = [
    "DocumentError",
    "ParseResult",
    "Parser",
    "PasswordProtectedError",
    "SourceFile",
    "UnsupportedEncodingError",
    "UnsupportedFormatError",
]


class DocumentError(ValueError):
    """The file cannot be processed. The message never contains document content."""


class UnsupportedFormatError(DocumentError):
    pass


class UnsupportedEncodingError(DocumentError):
    pass


class PasswordProtectedError(UnsupportedFormatError):
    """The file opens with a password only: whoever has it can save a copy without one."""


@dataclass(frozen=True)
class SourceFile:
    """The bytes of a file, read once. Only the file name is kept, never the path."""

    name: str
    data: bytes = field(repr=False)
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", PurePath(self.name).name)
        object.__setattr__(self, "sha256", hashlib.sha256(self.data).hexdigest())

    @property
    def suffix(self) -> str:
        return PurePath(self.name).suffix.lower()


@dataclass(frozen=True)
class ParseResult:
    document: DocumentIR
    warnings: list[ProcessingWarning] = field(default_factory=list)
    # Where the text is on the pages, for a format that has pages.
    layout: PageLayout | None = field(default=None, repr=False)


class Parser(Protocol):
    def parse(self, source: SourceFile) -> ParseResult: ...

    def surfaces(self, source: SourceFile) -> list[str]: ...
