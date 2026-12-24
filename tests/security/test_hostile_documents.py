"""Documents built to exhaust or break the engine: each is refused quickly, or read
within limits, and never crashes it (ADR 0023)."""

from __future__ import annotations

import contextlib
import io
import random
import struct
import time
import zipfile
import zlib

import pymupdf
import pytest

from engine.core.detection.nlp_engine import LONG_WORD, calm
from engine.core.detection.propagation import _Spans
from engine.core.pipeline.documents import DocumentTooComplex, load_untrusted
from engine.ocr.images import ImageError, decode
from engine.parsers.base import DocumentError, SourceFile
from engine.recognizers.common.payment_card import PaymentCardRecognizer
from tests.documents.docx_builder import build_docx

# --- builders ---------------------------------------------------------------------


def _with_part(data: bytes, name: str, content: bytes) -> bytes:
    """The package with one part replaced (or added)."""
    output = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            if info.filename != name:
                target.writestr(info, source.read(info))
        target.writestr(name, content)
    return output.getvalue()


def _document_xml(body: bytes) -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body>" + body + b"</w:body></w:document>"
    )


def _lying_sizes(data: bytes, name: str, size: int) -> bytes:
    """The archive with ``name``'s uncompressed size given as ``size`` in its headers."""
    buffer = bytearray(data)
    encoded = name.encode()
    for signature, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        position = buffer.find(signature)
        while position != -1:
            name_at = position + (30 if signature == b"PK\x03\x04" else 46)
            if buffer[name_at : name_at + len(encoded)] == encoded:
                buffer[position + offset : position + offset + 4] = struct.pack("<I", size)
            position = buffer.find(signature, position + 4)
    return bytes(buffer)


def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit grey
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00" * 64))
        + chunk(b"IEND", b"")
    )


def _jpeg(width: int, height: int) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=40, height=40)
    page.insert_text((5, 20), "x")
    data = bytearray(page.get_pixmap().tobytes("jpeg"))
    document.close()
    position = 2  # to the start of frame (PyMuPDF writes a progressive one)
    while data[position + 1] not in (0xC0, 0xC2):
        position += 2 + struct.unpack(">H", data[position + 2 : position + 4])[0]
    data[position + 5 : position + 9] = struct.pack(">HH", height, width)
    return bytes(data)


def _pdf(objects: list[bytes], root: int = 1) -> bytes:
    """A PDF of the given object bodies, numbered from 1, with a correct xref."""
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        root,
        xref,
    )
    return bytes(out)


def _refused_quickly(name: str, data: bytes, seconds: float = 30) -> DocumentError:
    started = time.monotonic()
    with pytest.raises(DocumentError) as raised:
        load_untrusted(SourceFile(name, data))
    assert time.monotonic() - started < seconds
    return raised.value


def _read_or_refused(name: str, data: bytes, seconds: float = 60) -> None:
    started = time.monotonic()
    with contextlib.suppress(DocumentError):
        load_untrusted(SourceFile(name, data))
    assert time.monotonic() - started < seconds


# --- archives and XML -------------------------------------------------------------


def test_a_zip_bomb_is_refused() -> None:
    data = _with_part(build_docx(), "word/document.xml", b" " * (60 * 2**20))
    assert len(data) < 2**20
    assert "compressed" in str(_refused_quickly("bomb.docx", data))


def test_a_part_that_lies_about_its_size_is_refused() -> None:
    part = _document_xml(b"<w:p><w:r><w:t>" + b"x" * 2**20 + b"</w:t></w:r></w:p>")
    data = _lying_sizes(
        _with_part(build_docx(), "word/document.xml", part), "word/document.xml", 100
    )
    _refused_quickly("lying.docx", data)


def test_billion_laughs_is_refused() -> None:
    laughs = (
        b'<?xml version="1.0"?><!DOCTYPE w:document [<!ENTITY a "lol">'
        + b"".join(b'<!ENTITY %c "%s">' % (98 + i, b"&%c;" % (97 + i) * 10) for i in range(9))
        + b"]>"
    )
    part = laughs + _document_xml(b"<w:p><w:r><w:t>&j;</w:t></w:r></w:p>").split(b"?>", 1)[1]
    _refused_quickly("laughs.docx", _with_part(build_docx(), "word/document.xml", part))


def test_deep_nesting_is_refused() -> None:
    body = b"<w:p>" * 100_000 + b"</w:p>" * 100_000
    _refused_quickly(
        "deep.docx", _with_part(build_docx(), "word/document.xml", _document_xml(body))
    )


def test_a_huge_attribute_is_refused() -> None:
    body = b'<w:p w:rsidR="' + b"A" * (12 * 2**20) + b'"/>'
    _refused_quickly(
        "attr.docx", _with_part(build_docx(), "word/document.xml", _document_xml(body))
    )


# --- PDF --------------------------------------------------------------------------


def test_a_stream_bomb_is_refused_past_the_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "invented")
    document.update_stream(page.get_contents()[0], b"BT ET\n" + b" " * (256 * 2**20))
    data = document.tobytes(deflate=True)
    document.close()
    monkeypatch.setenv("PRIVACY_ENGINE_PROBE_SECONDS", "0.5")
    error = _refused_quickly("bomb.pdf", data, seconds=10)
    assert isinstance(error, DocumentTooComplex)
    assert error.reason == "time"


def test_a_page_tree_that_contains_itself() -> None:
    data = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [2 0 R 3 0 R] /Count 2 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>",
        ]
    )
    _read_or_refused("cycle.pdf", data)


def test_many_objects() -> None:
    filler = [b"<< /N %d >>" % i for i in range(50_000)]
    data = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>",
            *filler,
        ]
    )
    _read_or_refused("objects.pdf", data)


def test_a_page_count_that_lies() -> None:
    data = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 2147483647 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>",
        ]
    )
    _read_or_refused("count.pdf", data)


def test_a_huge_page() -> None:
    data = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 14400000 14400000] >>",
        ]
    )
    _read_or_refused("huge.pdf", data)


def test_damaged_pdfs_are_refused_not_crashed() -> None:
    # Shapes the fuzzer found: MuPDF raised its own errors through the engine.
    rng = random.Random(7)  # noqa: S311 (reproducible)
    seed = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>",
            b"<< /Length 44 >>\nstream\nBT /F1 12 Tf 10 10 Td (900101300123) Tj ET\nendstream",
        ]
    )
    for _ in range(40):
        data = bytearray(seed)
        for _ in range(rng.randint(1, 6)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        _read_or_refused("damaged.pdf", bytes(data))


# --- images -----------------------------------------------------------------------


@pytest.mark.parametrize("build", [_png, _jpeg], ids=["png", "jpeg"])
def test_an_image_that_declares_billions_of_pixels_is_not_decoded(build: object) -> None:
    data = build(60_000, 60_000)  # type: ignore[operator]
    assert len(data) < 10_000
    started = time.monotonic()
    with pytest.raises(ImageError, match="too large"):
        decode(data)
    assert time.monotonic() - started < 1  # refused from its header
    suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg"
    _refused_quickly(f"huge{suffix}", data)


def test_a_huge_image_in_a_document_is_reported_not_decoded() -> None:
    data = _with_part(build_docx(), "word/media/huge.png", _png(60_000, 60_000))
    _read_or_refused("image.docx", data, seconds=30)


# --- text -------------------------------------------------------------------------


def test_a_csv_of_millions_of_cells_is_refused() -> None:
    error = _refused_quickly("cells.csv", b"1\n" * 3_000_000, seconds=60)  # 6 MB
    assert isinstance(error, DocumentTooComplex)
    assert error.reason == "memory"


def test_a_line_that_never_ends_is_read() -> None:
    _read_or_refused("line.csv", b"a," + b"x" * (20 * 2**20) + b"\n")
    _read_or_refused("quote.csv", b'"' + b"a,b\n" * 500_000)


# --- detection in linear time ---------------------------------------------------------


def test_card_numbers_are_found_in_linear_time() -> None:
    recognizer = PaymentCardRecognizer()
    started = time.monotonic()
    list(recognizer.find("12 " * 100_000))  # took minutes when each group read the rest
    assert time.monotonic() - started < 10


def test_spans_find_what_a_full_scan_finds() -> None:
    rng = random.Random(3)  # noqa: S311 (reproducible)
    spans = _Spans()
    plain: list[tuple[int, int]] = []
    for _ in range(2000):
        start = rng.randrange(10_000)
        end = start + rng.randint(1, 60)
        if rng.random() < 0.2 and plain:
            victim = plain.pop(rng.randrange(len(plain)))
            spans.remove(*victim)
            continue
        spans.add(start, end)
        plain.append((start, end))
        probe = rng.randrange(10_000)
        probe_end = probe + rng.randint(1, 80)
        expected = sorted((s, e) for s, e in plain if probe < e and s < probe_end)
        assert sorted(spans.overlapping(probe, probe_end)) == expected


def test_spacy_sees_long_words_without_colons() -> None:
    text = "IPv6 2001:db8::1, time 12:30, " + "1:" * (LONG_WORD // 2 + 10)
    calmed = calm(text)
    assert len(calmed) == len(text)
    assert calmed.startswith("IPv6 2001:db8::1, time 12:30, ")  # short words keep them
    assert ":" not in calmed[31:]
    assert calm("short: text") == "short: text"
