"""Supported formats, and which one a file is.

The format is decided by the file's content, not its name. A name that contradicts the
content (a ZIP archive called ``.pdf``) is refused rather than guessed around. Formats
that are planned but not implemented yet are recognized and refused with a clear error.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from engine.core.anonymization.plan import ReplacementPlan
from engine.core.document_ir.formatting import Formatting
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentFormat
from engine.exporters.base import Exporter
from engine.exporters.delimited import CsvExporter
from engine.exporters.docx import DocxExporter, docx_picture
from engine.exporters.image import ImageExporter, failed_image_areas
from engine.exporters.pdf import PdfExporter, failed_pdf_areas
from engine.exporters.text import TextExporter
from engine.exporters.xlsx import XlsxExporter
from engine.ocr import default_ocr
from engine.ocr.images import image_format
from engine.parsers import docx_format, xlsx_format
from engine.parsers.base import (
    Parser,
    PasswordProtectedError,
    SourceFile,
    UnsupportedFormatError,
)
from engine.parsers.delimited import CsvParser
from engine.parsers.docx import DocxParser, read_docx
from engine.parsers.image import ImageParser
from engine.parsers.pdf import PdfParser
from engine.parsers.text import TextParser
from engine.parsers.xlsx import XlsxParser, read_xlsx

__all__ = ["FormatHandler", "detect_format", "handler_for", "supported_formats"]

# The header may appear anywhere in the first 1024 bytes (PDF 2.0, 7.5.2).
_PDF_HEADER = b"%PDF-"
_ZIP_HEADER = b"PK\x03\x04"
# OLE compound file: legacy .doc/.xls, and password-protected (encrypted) .docx/.xlsx.
_CFB_HEADER = bytes.fromhex("d0cf11e0a1b11ae1")
# The stream an encrypted .docx or .xlsx is kept in ([MS-OFFCRYPTO] 2.3.4.4); an old
# .doc or .xls has none.
_ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
_CONTENT_TYPES = "[Content_Types].xml"
_MAX_CONTENT_TYPES_BYTES = 2**20
_WORD_MAIN = (".document.main+xml", ".document.macroEnabled.main+xml", ".template.main+xml")
_EXCEL_MAIN = (".sheet.main+xml", ".sheet.macroEnabled.main+xml", ".template.main+xml")

_BY_SUFFIX = {
    ".pdf": DocumentFormat.PDF,
    ".docx": DocumentFormat.DOCX,
    ".docm": DocumentFormat.DOCX,
    ".dotx": DocumentFormat.DOCX,
    ".xlsx": DocumentFormat.XLSX,
    ".xlsm": DocumentFormat.XLSX,
    ".xltx": DocumentFormat.XLSX,
    ".csv": DocumentFormat.CSV,
    ".tsv": DocumentFormat.CSV,
    ".png": DocumentFormat.IMAGE,
    ".jpg": DocumentFormat.IMAGE,
    ".jpeg": DocumentFormat.IMAGE,
}
_TEXT_FORMATS = {DocumentFormat.TEXT, DocumentFormat.CSV}


@dataclass(frozen=True)
class FormatHandler:
    format: DocumentFormat
    parser: Parser
    exporter: Exporter
    # Suffix for the output when the input has none.
    default_suffix: str
    # For a format with pages: the pages of an output where something is left under an
    # area painted over by hand. None: there is nothing to paint over.
    failed_areas: Callable[[SourceFile, Sequence[PageArea]], list[int]] | None = None
    # How the text looks, for the review; None: there is nothing to say.
    formatting: Callable[[SourceFile], Formatting] | None = None
    # A picture in the text by its image part, no wider than so many pixels: as it is, or
    # as the export of a plan leaves it.
    picture: Callable[[SourceFile, str, int, ReplacementPlan | None], bytes] | None = None


_HANDLERS: dict[DocumentFormat, FormatHandler] = {
    DocumentFormat.TEXT: FormatHandler(DocumentFormat.TEXT, TextParser(), TextExporter(), ".txt"),
    DocumentFormat.CSV: FormatHandler(DocumentFormat.CSV, CsvParser(), CsvExporter(), ".csv"),
    DocumentFormat.DOCX: FormatHandler(
        DocumentFormat.DOCX,
        DocxParser(default_ocr),
        DocxExporter(default_ocr),
        ".docx",
        formatting=lambda source: docx_format.read_format(read_docx(source.data)),
        picture=partial(docx_picture, default_ocr),
    ),
    DocumentFormat.XLSX: FormatHandler(
        DocumentFormat.XLSX,
        XlsxParser(default_ocr),
        XlsxExporter(default_ocr),
        ".xlsx",
        formatting=lambda source: xlsx_format.read_format(read_xlsx(source.data)),
    ),
    DocumentFormat.PDF: FormatHandler(
        DocumentFormat.PDF,
        PdfParser(default_ocr),
        PdfExporter(default_ocr),
        ".pdf",
        failed_pdf_areas,
    ),
    DocumentFormat.IMAGE: FormatHandler(
        DocumentFormat.IMAGE,
        ImageParser(default_ocr),
        ImageExporter(default_ocr),
        ".png",
        failed_image_areas,
    ),
}


def supported_formats() -> list[DocumentFormat]:
    return list(_HANDLERS)


def detect_format(source: SourceFile) -> DocumentFormat:
    detected = _sniff(source.data)
    named = _BY_SUFFIX.get(source.suffix)
    if detected in _TEXT_FORMATS:
        if named is not None and named not in _TEXT_FORMATS:
            raise UnsupportedFormatError(
                f"the file is named {source.suffix} but its content is not a "
                f"{named.value.upper()} file"
            )
        return named or DocumentFormat.TEXT
    if named is not None and named is not detected:
        raise UnsupportedFormatError(
            f"the file is named {source.suffix} but its content is a {detected.value.upper()} file"
        )
    return detected


def handler_for(document_format: DocumentFormat) -> FormatHandler:
    handler = _HANDLERS.get(document_format)
    if handler is None:
        raise UnsupportedFormatError(
            f"{document_format.value.upper()} files are not supported yet "
            f"(supported: {', '.join(f.value for f in _HANDLERS)})"
        )
    return handler


def _sniff(data: bytes) -> DocumentFormat:
    if _PDF_HEADER in data[:1024]:
        return DocumentFormat.PDF
    if image_format(data) is not None:
        return DocumentFormat.IMAGE
    if data.startswith(_CFB_HEADER):
        if _ENCRYPTED_PACKAGE in data:
            raise PasswordProtectedError(
                "password-protected document: not supported. Remove the password first."
            )
        raise UnsupportedFormatError(
            "legacy Office file (.doc/.xls) or password-protected document: not supported. "
            "Save it as .docx/.xlsx without a password."
        )
    if data.startswith(_ZIP_HEADER):
        return _sniff_ooxml(data)
    return DocumentFormat.TEXT  # decoding decides whether it really is text


def _sniff_ooxml(data: bytes) -> DocumentFormat:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo(_CONTENT_TYPES)
            if info.file_size > _MAX_CONTENT_TYPES_BYTES:
                raise UnsupportedFormatError("ZIP archive with an oversized content-type list")
            content_types = archive.read(info).decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile) as error:
        raise UnsupportedFormatError("ZIP archive that is not a DOCX or XLSX file") from error
    # The main part's content type names the application; any other part may not.
    if any(
        f"wordprocessingml{t}" in content_types or f"ms-word{t}" in content_types
        for t in _WORD_MAIN
    ):
        return DocumentFormat.DOCX
    if any(
        f"spreadsheetml{t}" in content_types or f"ms-excel{t}" in content_types for t in _EXCEL_MAIN
    ):
        return DocumentFormat.XLSX
    raise UnsupportedFormatError(
        "Office file of an unsupported type (supported: DOCX, XLSX; PPTX and ODT are not)"
    )
