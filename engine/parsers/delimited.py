"""CSV and TSV.

The file is kept as one text stream (``DocumentIR.text``) and every non-empty field is a
block pointing into it, so the exporter can replace values in place: the output is
byte-for-byte the input outside the replaced spans (same encoding, BOM, quoting, line
endings, delimiter).

The standard library ``csv`` module is not used because it does not report where a field
is in the file. The scanner below follows RFC 4180 and is lenient the way spreadsheet
programs are:

* fields are separated by the delimiter, records by ``\\r\\n``, ``\\n`` or ``\\r``;
* a field starting with ``"`` is quoted: it may contain the delimiter and line breaks,
  and ``""`` stands for one quote. A block of a quoted field is the text between the
  quotes, as written (with ``""``);
* text after a closing quote, or a quote in the middle of an unquoted field, makes the
  field *malformed*: it is kept as written, from its first to its last character, so
  no character is left unscanned;
* an unterminated quote runs to the end of the file, with a warning;
* an Excel ``sep=;`` first line sets the delimiter.

Encodings: UTF-8 (with or without BOM), UTF-16 with BOM, else Windows-1251 with a warning.
The delimiter is guessed from the first records: the candidate (``,`` ``;`` tab ``|``)
that gives the most consistent number of columns, more than one.
"""

from __future__ import annotations

import codecs
from collections import Counter
from dataclasses import dataclass

from engine.core.detection.models import ProcessingWarning
from engine.core.document_ir.models import (
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
    cell_name,
)
from engine.parsers.base import DocumentError, ParseResult, SourceFile, UnsupportedEncodingError

__all__ = [
    "MAX_CSV_BYTES",
    "CsvField",
    "CsvParser",
    "DecodedCsv",
    "decode_csv",
    "guess_delimiter",
    "scan",
]

MAX_CSV_BYTES = 100 * 2**20
DELIMITERS = (",", ";", "\t", "|")
_SNIFF_CHARS = 64 * 1024
_SNIFF_RECORDS = 50

_BOMS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


@dataclass(frozen=True, slots=True)
class DecodedCsv:
    text: str
    encoding: str
    bom: bytes
    delimiter: str
    # Where the data starts: after an Excel "sep=" line, else 0.
    data_start: int
    warnings: tuple[ProcessingWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class CsvField:
    row: int  # 1-based record number (records, not lines: quoted fields span lines)
    column: int  # 1-based
    start: int  # content start in the text (inside the quotes for a quoted field)
    end: int
    quoted: bool  # well-formed quoted field: a quote in a replacement must be doubled


def decode_csv(data: bytes, suffix: str = "") -> DecodedCsv:
    if len(data) > MAX_CSV_BYTES:
        raise DocumentError(f"CSV file is larger than {MAX_CSV_BYTES // 2**20} MiB")
    warnings: list[ProcessingWarning] = []
    bom = b""
    for candidate, codec in _BOMS:
        if data.startswith(candidate):
            bom, encoding = candidate, codec
            break
    else:
        encoding = "utf-8"
    try:
        text = data[len(bom) :].decode(encoding)
    except UnicodeDecodeError as error:
        if bom:
            raise UnsupportedEncodingError(f"file has a {encoding} BOM but is not valid") from error
        try:
            text = data.decode("cp1251")
        except UnicodeDecodeError as cp_error:
            raise UnsupportedEncodingError(
                "file is neither UTF-8, UTF-16 nor Windows-1251"
            ) from cp_error
        encoding = "cp1251"
        warnings.append(
            ProcessingWarning(
                code="encoding_cp1251",
                message="File was not UTF-8; decoded as Windows-1251. Output keeps that "
                "encoding where possible.",
            )
        )
    if "\x00" in text:
        raise UnsupportedEncodingError("file looks binary (contains NUL bytes)")

    delimiter, data_start = _sep_directive(text)
    if delimiter is None:
        delimiter = guess_delimiter(text, prefer_tab=suffix == ".tsv")
    return DecodedCsv(text, encoding, bom, delimiter, data_start, tuple(warnings))


def _sep_directive(text: str) -> tuple[str | None, int]:
    """Excel's ``sep=;`` first line: the delimiter, and where the data starts."""
    if text[:4].lower() == "sep=" and len(text) >= 5 and text[4] not in "\r\n":
        rest = text[5:]
        for newline in ("\r\n", "\n", "\r"):
            if rest.startswith(newline):
                return text[4], 5 + len(newline)
        if not rest:
            return text[4], 5
    return None, 0


def guess_delimiter(text: str, prefer_tab: bool = False) -> str:
    sample = text[:_SNIFF_CHARS]
    best: tuple[float, int, int] | None = None
    chosen = "\t" if prefer_tab else ","
    for preference, delimiter in enumerate(DELIMITERS):
        rows: Counter[int] = Counter()
        widths: dict[int, int] = {}
        for field in scan(sample, delimiter, max_records=_SNIFF_RECORDS):
            widths[field.row] = max(widths.get(field.row, 0), field.column)
        rows.update(widths.values())
        if not rows:
            continue
        width, count = rows.most_common(1)[0]
        if width < 2:
            continue
        consistency = count / sum(rows.values())
        bonus = 1 if prefer_tab and delimiter == "\t" else 0
        score = (consistency + bonus, width, -preference)
        if best is None or score > best:
            best, chosen = score, delimiter
    return chosen


def scan(
    text: str, delimiter: str, start: int = 0, max_records: int | None = None
) -> list[CsvField]:
    """Every field of every record, empty ones included, with its position in ``text``."""
    fields: list[CsvField] = []
    n = len(text)
    pos, row = start, 1
    while pos < n and (max_records is None or row <= max_records):
        column = 1
        while True:
            field_start = pos
            quoted = False
            if pos < n and text[pos] == '"':
                content_start = pos + 1
                close = _closing_quote(text, content_start)
                if close is None:  # unterminated: the rest of the file
                    fields.append(CsvField(row, column, content_start, n, quoted=True))
                    return fields
                pos = close + 1
                if pos >= n or text[pos] in (delimiter, "\r", "\n"):
                    fields.append(CsvField(row, column, content_start, close, quoted=True))
                else:  # text after the closing quote: keep the field as written
                    pos = _field_end(text, pos, delimiter)
                    fields.append(CsvField(row, column, field_start, pos, quoted=False))
            else:
                pos = _field_end(text, pos, delimiter)
                fields.append(CsvField(row, column, field_start, pos, quoted=quoted))
            if pos < n and text[pos] == delimiter:
                pos += 1
                column += 1
                if pos == n:  # trailing delimiter at the very end: one more empty field
                    fields.append(CsvField(row, column, pos, pos, quoted=False))
                    return fields
                continue
            if text.startswith("\r\n", pos):
                pos += 2
            elif pos < n:  # \n or \r
                pos += 1
            break
        row += 1
    return fields


def _closing_quote(text: str, pos: int) -> int | None:
    while True:
        index = text.find('"', pos)
        if index == -1:
            return None
        if text.startswith('""', index):
            pos = index + 2
            continue
        return index


def _field_end(text: str, pos: int, delimiter: str) -> int:
    n = len(text)
    while pos < n and text[pos] not in (delimiter, "\r", "\n"):
        pos += 1
    return pos


def unterminated(text: str, fields: list[CsvField]) -> bool:
    last = fields[-1] if fields else None
    return bool(
        last and last.quoted and last.end == len(text) and _closing_quote(text, last.start) is None
    )


def build_csv_document(source: SourceFile, decoded: DecodedCsv) -> ParseResult:
    text = decoded.text
    fields = scan(text, decoded.delimiter, start=decoded.data_start)
    warnings = list(decoded.warnings)
    if unterminated(text, fields):
        warnings.append(
            ProcessingWarning(
                code="csv_unterminated_quote",
                message="A quoted field is not closed; it was read to the end of the file.",
            )
        )
    blocks: list[TextBlock] = []
    for field in fields:
        raw = text[field.start : field.end]
        stripped = raw.strip()
        if not stripped:
            continue
        offset = field.start + len(raw) - len(raw.lstrip())
        blocks.append(
            TextBlock(
                id=f"r{field.row}c{field.column}",
                kind=BlockKind.TABLE_CELL,
                text=stripped,
                offset=offset,
                origin=BlockOrigin(
                    row=field.row,
                    column=field.column,
                    cell=cell_name(field.row, field.column),
                ),
            )
        )
    document = DocumentIR(
        format=DocumentFormat.CSV,
        source_name=source.name,
        source_sha256=source.sha256,
        text=text,
        blocks=tuple(blocks),
    )
    return ParseResult(document, warnings)


class CsvParser:
    def parse(self, source: SourceFile) -> ParseResult:
        return build_csv_document(source, decode_csv(source.data, source.suffix))

    def surfaces(self, source: SourceFile) -> list[str]:
        return [decode_csv(source.data, source.suffix).text]
