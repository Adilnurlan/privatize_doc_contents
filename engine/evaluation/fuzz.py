"""A mutation fuzzer of documents, without dependencies (ADR 0023).

Seeds are synthetic documents with invented values. Each case mutates one seed with a
:class:`random.Random` of its own number, so a case is reproduced from ``(seed, case)``:

* bytes: bits flipped, bytes overwritten, chunks deleted, repeated, inserted, the end
  cut off;
* DOCX and XLSX: an entry's XML mutated (tags dropped or repeated, deep nesting, huge
  attributes, an entity, a DOCTYPE, numbers made extreme), an entry dropped or
  duplicated, then the archive written again;
* PDF: numbers of the objects made extreme (/Length, /Count, /Size, boxes), keywords
  removed, objects repeated;
* PNG and JPEG: the declared size made huge or zero, chunk lengths changed.

The oracle (:func:`run_case`) reads the mutated document as the engine reads a file
from outside (:func:`~engine.core.pipeline.documents.load_untrusted`), detects with the
deterministic recognizers and exports it. A case fails when:

* anything but a document error is raised (a crash of the engine's code);
* a seed's value appears in the log or in an error message;
* it takes longer than its time limit.
"""

from __future__ import annotations

import io
import logging
import random
import re
import time
import warnings
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import export_document, load_untrusted
from engine.core.pipeline.probe import ProbeLimits
from engine.evaluation.document_corpus import DocumentCase
from engine.parsers.base import DocumentError, SourceFile
from engine.safe_logging import ScrubbingFormatter

__all__ = ["CaseResult", "Seed", "code_seeds", "image_seeds", "mutate", "run_case", "seeds_of"]

_SUFFIXES = {
    DocumentFormat.DOCX: ".docx",
    DocumentFormat.XLSX: ".xlsx",
    DocumentFormat.PDF: ".pdf",
    DocumentFormat.CSV: ".csv",
    DocumentFormat.TEXT: ".txt",
}
_EXTREME = (b"0", b"-1", b"2147483647", b"4294967296", b"99999999999999999999", b"1e308")


@dataclass(frozen=True)
class Seed:
    name: str  # with the suffix the format has
    data: bytes = field(repr=False)
    values: tuple[str, ...] = field(repr=False)  # invented values the document holds


@dataclass(frozen=True)
class CaseResult:
    seed: str
    case: int
    outcome: str  # "read", "refused", "failed"
    seconds: float
    detail: str = ""  # for a failure: what went wrong (no values)
    data: bytes = field(default=b"", repr=False)


# --- mutations ------------------------------------------------------------------------


def _bytes_mutation(data: bytes, rng: random.Random) -> bytes:
    buffer = bytearray(data)
    if not buffer:
        return bytes(rng.randbytes(rng.randint(1, 64)))
    kind = rng.randrange(6)
    at = rng.randrange(len(buffer))
    size = rng.randint(1, min(4096, len(buffer)))
    if kind == 0:
        for _ in range(rng.randint(1, 8)):
            position = rng.randrange(len(buffer))
            buffer[position] ^= 1 << rng.randrange(8)
    elif kind == 1:
        buffer[at : at + size] = rng.randbytes(len(buffer[at : at + size]))
    elif kind == 2:
        del buffer[at : at + size]
    elif kind == 3:
        chunk = buffer[at : at + size]
        buffer[at:at] = chunk * rng.randint(2, 64)
    elif kind == 4:
        buffer[at:at] = rng.randbytes(size)
    else:
        del buffer[at:]
    return bytes(buffer)


_TAG = re.compile(rb"<[A-Za-z][^<>]{0,200}>")
_NUMBER = re.compile(rb"(?<![\w.])-?\d{1,12}(?![\w.])")


def _xml_mutation(data: bytes, rng: random.Random) -> bytes:
    tags = list(_TAG.finditer(data))
    kind = rng.randrange(7)
    if kind == 0 and tags:  # a tag dropped
        tag = rng.choice(tags)
        return data[: tag.start()] + data[tag.end() :]
    if kind == 1 and tags:  # a tag repeated
        tag = rng.choice(tags)
        return data[: tag.end()] + tag.group() * rng.randint(2, 2000) + data[tag.end() :]
    if kind == 2 and tags:  # deep nesting
        tag = rng.choice(tags)
        depth = rng.choice((300, 5000, 100_000))
        return data[: tag.end()] + b"<w:x>" * depth + b"</w:x>" * depth + data[tag.end() :]
    if kind == 3 and tags:  # a huge attribute
        tag = rng.choice(tags)
        size = rng.choice((2**16, 2**22, 12 * 2**20))
        inner = tag.end() - 1
        return data[:inner] + b' huge="' + b"A" * size + b'"' + data[inner:]
    if kind == 4:  # an entity, then a DOCTYPE that defines it
        declaration = data.find(b"?>") + 2
        doctype = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>'
        return data[:declaration] + doctype + data[declaration:].replace(b"</", b"&b;</", 1)
    if kind == 5:  # numbers made extreme
        numbers = list(_NUMBER.finditer(data))
        if numbers:
            number = rng.choice(numbers)
            return data[: number.start()] + rng.choice(_EXTREME) + data[number.end() :]
    return _bytes_mutation(data, rng)


def _zip_mutation(data: bytes, rng: random.Random) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [(info, archive.read(info)) for info in archive.infolist()]
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        return _bytes_mutation(data, rng)
    if not entries:
        return _bytes_mutation(data, rng)
    kind = rng.randrange(4)
    index = rng.randrange(len(entries))
    if kind == 0:
        info, content = entries[index]
        entries[index] = (info, _xml_mutation(content, rng))
    elif kind == 1:
        del entries[index]
    elif kind == 2:
        entries.append(entries[index])
    else:
        info, content = entries[index]
        entries[index] = (info, _bytes_mutation(content, rng))
    output = io.BytesIO()
    with (
        warnings.catch_warnings(),  # a duplicate name is the point
        zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive,
    ):
        warnings.simplefilter("ignore")
        for info, content in entries:
            archive.writestr(info.filename, content)
    return output.getvalue()


_PDF_KEYS = re.compile(
    rb"/(Length|Count|Size|W|Index|First|N|Prev|MediaBox|CropBox|Width|Height|BitsPerComponent)"
    rb"\s*\[?\s*(-?\d+)"
)


def _pdf_mutation(data: bytes, rng: random.Random) -> bytes:
    kind = rng.randrange(4)
    if kind == 0:
        keys = list(_PDF_KEYS.finditer(data))
        if keys:
            key = rng.choice(keys)
            return data[: key.start(2)] + rng.choice(_EXTREME) + data[key.end(2) :]
    if kind == 1:
        for word in (b"endstream", b"endobj", b"xref", b"trailer", b"startxref"):
            if word in data and rng.random() < 0.5:
                return data.replace(word, b"", 1)
    if kind == 2:
        start = data.find(b" obj", rng.randrange(max(len(data), 1)))
        end = data.find(b"endobj", start)
        if start != -1 and end != -1:
            body = data[start : end + 6]
            return data[:end] + body * rng.randint(2, 200) + data[end:]
    return _bytes_mutation(data, rng)


def _image_mutation(data: bytes, rng: random.Random) -> bytes:
    buffer = bytearray(data)
    if data.startswith(b"\x89PNG") and len(buffer) >= 24 and rng.random() < 0.5:
        width = rng.choice((0, 1, 65_535, 2**31 - 1))
        height = rng.choice((0, 1, 65_535, 2**31 - 1))
        buffer[16:24] = width.to_bytes(4, "big") + height.to_bytes(4, "big")
        return bytes(buffer)
    if data.startswith(b"\xff\xd8") and rng.random() < 0.5:
        sof = data.find(b"\xff\xc0")
        if sof != -1 and sof + 9 <= len(data):
            buffer[sof + 5 : sof + 9] = rng.randbytes(4)
            return bytes(buffer)
    return _bytes_mutation(data, rng)


def mutate(seed: Seed, case: int) -> bytes:
    """The ``case``-th mutation of ``seed``: the same bytes every time."""
    rng = random.Random(f"{seed.name}:{case}")  # noqa: S311 (reproducible, not secret)
    suffix = seed.name.rsplit(".", 1)[-1].lower()
    mutation: Callable[[bytes, random.Random], bytes] = {
        "docx": _zip_mutation,
        "xlsx": _zip_mutation,
        "pdf": _pdf_mutation,
        "png": _image_mutation,
        "jpg": _image_mutation,
    }.get(suffix, _bytes_mutation)
    data = seed.data
    for _ in range(rng.choice((1, 1, 1, 2, 3))):
        data = mutation(data, rng)
    return data


# --- the oracle -----------------------------------------------------------------------


def run_case(
    seed: Seed,
    case: int,
    analyzer: Analyzer,
    limits: ProbeLimits,
    max_seconds: float,
    data: bytes | None = None,
) -> CaseResult:
    """Read, detect, look at and export the mutated document; see the module's description."""
    data = mutate(seed, case) if data is None else data
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(ScrubbingFormatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    level = root.level
    root.setLevel(logging.DEBUG)
    started = time.monotonic()
    outcome, detail = "read", ""
    try:
        loaded = load_untrusted(SourceFile(seed.name, data), limits)
        analysis = analyzer.analyze(loaded.document)
        analysis.warnings[:0] = loaded.warnings
        if loaded.handler.formatting is not None:
            loaded.handler.formatting(loaded.source)
        export_document(
            loaded,
            analysis,
            AnonymizationMode.PLACEHOLDER,
            PendingPolicy.REDACT,
            allow_unsupported=True,
        )
    except DocumentError as error:
        outcome = "refused"
        detail = str(error)
    except Exception as error:  # what the fuzzer looks for
        outcome, detail = "failed", f"{type(error).__name__} raised"
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
    seconds = time.monotonic() - started
    if outcome != "failed":
        leaked = _leaked(seed.values, stream.getvalue(), detail)
        if leaked:
            outcome, detail = "failed", f"a value of the seed appears in the {leaked}"
        elif seconds > max_seconds:
            outcome, detail = "failed", f"took {seconds:.1f} s"
        else:
            detail = ""
    return CaseResult(seed.name, case, outcome, seconds, detail, data)


def _leaked(values: Sequence[str], log: str, message: str) -> str:
    for value in values:
        if value in log:
            return "log"
        if value in message:
            return "error message"
    return ""


# --- seeds ----------------------------------------------------------------------------


def seeds_of(cases: Sequence[DocumentCase]) -> list[Seed]:
    """Seeds from the synthetic document corpus (DOCX, XLSX, PDF, CSV)."""
    return [
        Seed(f"{case.id}{_SUFFIXES[case.format]}", case.data, tuple(g.text for g in case.gold))
        for case in cases
    ]


def code_seeds() -> list[Seed]:
    """A PDF, a PNG, a DOCX and an XLSX with a QR code, for the library that reads codes."""
    import docx
    import numpy as np
    import openpyxl
    import pymupdf
    import zxingcpp

    link = "https://example.kz/check?iin=900101300126"
    made = zxingcpp.create_barcode(link, zxingcpp.BarcodeFormat.QRCode)
    pixels = np.array(zxingcpp.write_barcode_to_image(made, scale=6), dtype=np.uint8)
    height, width = pixels.shape
    picture = pymupdf.Pixmap(pymupdf.csGRAY, width, height, pixels.tobytes(), False)
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Invoice for the services of March", fontsize=12)
    page.insert_image((72, 100, 222, 250), pixmap=picture)
    png = picture.tobytes("png")
    text, word = io.BytesIO(), docx.Document()
    word.add_paragraph("Invoice for the services of March")
    word.add_picture(io.BytesIO(png))
    word.save(text)
    cells, book = io.BytesIO(), openpyxl.Workbook()
    book.create_sheet("Invoice", 0)["A1"] = "Invoice for the services of March"
    book.save(cells)
    with zipfile.ZipFile(cells) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    # By hand: openpyxl adds pictures with Pillow only, which nothing else needs.
    files["xl/media/image1.png"] = png
    types = files["[Content_Types].xml"]
    default = b'<Default Extension="png" ContentType="image/png"/><Default '
    files["[Content_Types].xml"] = types.replace(b"<Default ", default, 1)
    cells = io.BytesIO()
    with zipfile.ZipFile(cells, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    seeds = [
        Seed("code.pdf", document.tobytes(), (link,)),
        Seed("code.png", png, (link,)),
        Seed("code.docx", text.getvalue(), (link,)),
        Seed("code.xlsx", cells.getvalue(), (link,)),
    ]
    document.close()
    return seeds


def image_seeds() -> list[Seed]:
    """A PNG and a JPEG with invented text."""
    import pymupdf

    values = ("Айгерим Тестова", "900101300123")
    document = pymupdf.open()
    page = document.new_page(width=300, height=120)
    page.insert_text((10, 40), "IIN 900101300123", fontsize=14)
    pixmap = page.get_pixmap(dpi=96)
    seeds = [
        Seed("scan.png", pixmap.tobytes("png"), values),
        Seed("scan.jpg", pixmap.tobytes("jpeg"), values),
    ]
    document.close()
    return seeds
