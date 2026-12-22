import io
import zipfile

import pytest

from engine.core.document_ir.models import DocumentFormat
from engine.formats import detect_format, handler_for, supported_formats
from engine.parsers.base import SourceFile, UnsupportedFormatError

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
SLIDES = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"


def ooxml(main_type: str, extra: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
            f'2006/content-types"><Override PartName="/main.xml" ContentType="{main_type}"/>'
            f"{extra}</Types>",
        )
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("a.txt", "Привет".encode(), DocumentFormat.TEXT),
        ("notes", b"plain", DocumentFormat.TEXT),
        ("a.md", b"# title", DocumentFormat.TEXT),
        ("a.csv", b"a;b\n1;2\n", DocumentFormat.CSV),
        ("a.TSV", b"a\tb\n", DocumentFormat.CSV),
        ("a.pdf", b"%PDF-1.7\n...", DocumentFormat.PDF),
        ("a.pdf", b"\r\n  junk %PDF-1.4\n", DocumentFormat.PDF),
        ("a.docx", ooxml(WORD), DocumentFormat.DOCX),
        ("a.xlsx", ooxml(EXCEL), DocumentFormat.XLSX),
        ("no-extension", ooxml(EXCEL), DocumentFormat.XLSX),
        # A workbook with an embedded Word document is still a workbook.
        (
            "a.xlsx",
            ooxml(
                EXCEL,
                '<Default Extension="docx" ContentType="application/vnd.openxmlformats-'
                'officedocument.wordprocessingml.document"/>',
            ),
            DocumentFormat.XLSX,
        ),
    ],
)
def test_format_is_detected_from_content(name: str, data: bytes, expected: DocumentFormat) -> None:
    assert detect_format(SourceFile(name, data)) is expected


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("a.pdf", b"just text", "not a PDF"),
        ("a.docx", b"%PDF-1.7", "content is a PDF"),
        ("a.txt", ooxml(SLIDES), "unsupported type"),
        ("a.zip", b"PK\x03\x04garbage", "not a DOCX or XLSX"),
        ("a.doc", bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 100, "password-protected"),
    ],
)
def test_unsupported_or_mislabelled_files_are_refused(name: str, data: bytes, message: str) -> None:
    with pytest.raises(UnsupportedFormatError, match=message):
        detect_format(SourceFile(name, data))


def test_only_implemented_formats_have_handlers() -> None:
    assert supported_formats() == [
        DocumentFormat.TEXT,
        DocumentFormat.CSV,
        DocumentFormat.DOCX,
        DocumentFormat.XLSX,
    ]
    with pytest.raises(UnsupportedFormatError, match="not supported yet"):
        handler_for(DocumentFormat.PDF)
