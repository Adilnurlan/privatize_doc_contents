"""Synthetic documents built from the annotated text corpus (Phase 2, step 6).

Each language group of the corpus (en, ru, kk, mixed; negative samples join the group of
their language) becomes one DOCX, XLSX, PDF and CSV file. Samples are dealt round robin
over the places the format keeps text in, so every place holds real annotated text, and
some values are copied where real files copy them (a chart caches its labels, a formula
caches its result). Places where anonymizers usually miss text are traps (``TRAPS``).

Every gold value records its place. ``DocumentCase.place_text`` reads one place back
from any version of the file, source or output, so removal is measured per place;
``all_text`` reads everything the file holds, independently of the engine's parsers.

All values come from the text corpus and are invented (``tests/fixtures/corpus``); so
are the authors below.
"""

from __future__ import annotations

import csv
import fnmatch
import io
import posixpath
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from xml.sax.saxutils import escape

from lxml import etree

from engine.core.document_ir.models import DocumentFormat
from engine.evaluation.corpus import Sample

__all__ = [
    "GROUPS",
    "TRAPS",
    "DocumentCase",
    "Gold",
    "all_text",
    "build_cases",
    "decode_text",
]

GROUPS = ("en", "ru", "kk", "mixed")
PERSON = "PERSON"
KZ_IIN = "KZ_IIN"
PHONE = "PHONE_NUMBER"
EMAIL = "EMAIL_ADDRESS"
KZ_IBAN = "KZ_IBAN"
ADDRESS = "ADDRESS"
DATE_OF_BIRTH = "DATE_OF_BIRTH"

# Where anonymizers usually miss text.
TRAPS: Mapping[str, str] = {
    "split-runs": "DOCX: values split over runs with different formatting",
    "deleted": "DOCX: tracked deletion (w:delText is still in the file)",
    "hidden-sheet": "XLSX: a hidden sheet",
    "number-cell": "XLSX: an IIN stored as a number",
    "date-cell": "XLSX: a date of birth stored as a date (a number shown as a date)",
    "formula": "XLSX: a formula's string literal and its cached result",
    "chart-cache": "XLSX: a chart's cached copy of its labels",
    "invisible-layer": "PDF: invisible text over an image (an OCR layer)",
    "note": "CSV: values inside quoted multi-line fields",
}

_DATE = datetime(2026, 1, 1)
_PDF_DATE = "D:20260101000000Z"
_AUTHORS = {
    "en": "Laura Bennett",
    "ru": "Смирнова Ольга",
    "kk": "Жұмабекова Әсел",
    "mixed": "Ким Виктор",
}


@dataclass(frozen=True)
class _Labels:
    name: str
    iin: str
    phone: str
    email: str
    note: str
    see: str
    deleted: str
    responsible: str
    score: str
    notes_sheet: str
    archive_sheet: str
    register_sheet: str
    account: str
    birth: str
    address: str


_EN = _Labels(
    "Name", "IIN", "Phone", "Email", "Note", "See the comment.", "Removed:",
    "Responsible:", "Score", "Notes", "Archive", "Register", "IBAN", "Date of birth",
    "Address",
)  # fmt: skip
_RU = _Labels(
    "ФИО", "ИИН", "Телефон", "Email", "Примечание", "См. комментарий.", "Удалено:",
    "Ответственный:", "Ставка", "Заметки", "Архив", "Реестр", "ИИК", "Дата рождения",
    "Адрес",
)  # fmt: skip
_KK = _Labels(
    "Аты-жөні", "ЖСН", "Телефон", "Email", "Ескертпе", "Түсініктемені қараңыз.",
    "Жойылды:", "Жауапты:", "Ставка", "Жазбалар", "Мұрағат", "Тізілім", "ЖСК",
    "Туған күні", "Мекенжайы",
)  # fmt: skip
_LABELS = {"en": _EN, "ru": _RU, "kk": _KK, "mixed": _RU}

Locator = Callable[[bytes], str]


@dataclass(frozen=True)
class Gold:
    text: str
    entity_type: str
    place: str


@dataclass(frozen=True)
class DocumentCase:
    id: str
    format: DocumentFormat
    lang: str
    name: str
    data: bytes = field(repr=False)
    gold: tuple[Gold, ...]
    places: Mapping[str, Locator] = field(repr=False)

    def place_text(self, place: str, data: bytes | None = None) -> str:
        return self.places[place](self.data if data is None else data)


@dataclass(frozen=True)
class _Row:
    name: str
    iin: str
    phone: str
    email: str
    note: str
    account: str
    birth: str
    address: str


def build_cases(samples: Sequence[Sample]) -> list[DocumentCase]:
    cases = []
    for group in GROUPS:
        members = [s for s in samples if s.lang == group]
        if not members:
            continue
        for build in (_build_docx, _build_xlsx, _build_pdf, _build_csv):
            cases.append(build(group, members))
    return cases


def all_text(document_format: DocumentFormat, data: bytes) -> str:
    """Everything a file holds as text, read without the engine's parsers."""
    if document_format is DocumentFormat.XLSX:
        # A date cell holds a number; what it shows is the date.
        return _ooxml_text(data, ("*",), raw=True) + "\n" + _workbook_dates(data)
    if document_format is DocumentFormat.DOCX:
        return _ooxml_text(data, ("*",), raw=True)
    if document_format is DocumentFormat.PDF:
        return _pdf_all_text(data)
    return decode_text(data)


# --- samples -------------------------------------------------------------------------


def _values(sample: Sample) -> list[tuple[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for start, end, entity_type in sample.gold:
        seen[(sample.text[start:end], entity_type)] = None
    return list(seen)


def _first(sample: Sample, entity_type: str) -> str:
    return next((text for text, kind in _values(sample) if kind == entity_type), "")


def _row(sample: Sample) -> _Row:
    iin = _first(sample, KZ_IIN)
    return _Row(
        _first(sample, PERSON),
        iin,
        _first(sample, PHONE),
        _first(sample, EMAIL),
        sample.text.strip(),
        _first(sample, KZ_IBAN),
        _first(sample, DATE_OF_BIRTH) or _iin_birth(iin),
        _first(sample, ADDRESS),
    )


_CENTURY = {"1": 1800, "2": 1800, "3": 1900, "4": 1900, "5": 2000, "6": 2000}


def _iin_birth(iin: str) -> str:
    """A register lists a person's date of birth next to their IIN: the date it encodes."""
    century = _CENTURY.get(iin[6:7])
    if len(iin) != 12 or century is None:
        return ""
    try:
        birth = date(century + int(iin[:2]), int(iin[2:4]), int(iin[4:6]))
    except ValueError:
        return ""
    return birth.strftime("%d.%m.%Y")


def _row_birth(row: _Row, values: Sequence[tuple[str, str]], place: str) -> list[Gold]:
    """Gold for a birth date the row adds (one derived from the IIN)."""
    if not row.birth or (row.birth, DATE_OF_BIRTH) in values:
        return []
    return [Gold(row.birth, DATE_OF_BIRTH, place)]


def _calendar_date(text: str) -> date | None:
    """``03.11.1987`` as a date, to store it the way a spreadsheet does."""
    try:
        return datetime.strptime(text, "%d.%m.%Y").date()
    except ValueError:
        return None


def _lines(sample: Sample) -> list[str]:
    return [line for line in sample.text.strip().split("\n") if line.strip()]


def _deal(samples: Sequence[Sample], places: Sequence[str]) -> list[tuple[str, Sample]]:
    return [(places[i % len(places)], sample) for i, sample in enumerate(samples)]


# --- DOCX ----------------------------------------------------------------------------


def _build_docx(group: str, samples: Sequence[Sample]) -> DocumentCase:
    import docx
    from docx.oxml import parse_xml

    labels, author = _LABELS[group], _AUTHORS[group]
    document = docx.Document()
    properties = document.core_properties
    properties.author = properties.last_modified_by = author
    properties.title = "Synthetic corpus"
    properties.created = properties.modified = _DATE
    section = document.sections[0]
    gold = [Gold(author, PERSON, "authors")]
    rows: list[_Row] = []
    revision = 100
    places = ("body", "split-runs", "table", "header", "footer", "comment", "deleted")
    for place, sample in _deal(samples, places):
        values = _values(sample)
        gold += [Gold(text, kind, place) for text, kind in values]
        lines = _lines(sample)
        if place == "body":
            for line in lines:
                document.add_paragraph(line)
        elif place == "split-runs":
            for line in lines:
                paragraph = document.add_paragraph()
                for index in range(0, len(line), 4):
                    run = paragraph.add_run(line[index : index + 4])
                    run.bold = index % 8 == 0
                    run.italic = index % 12 == 0
        elif place == "table":
            rows.append(_row(sample))
            gold += _row_birth(rows[-1], values, place)
        elif place in ("header", "footer"):
            story = section.header if place == "header" else section.footer
            for line in lines:
                story.add_paragraph(line)
        elif place == "comment":
            paragraph = document.add_paragraph(labels.see)
            comment = document.add_comment(paragraph.runs, lines[0], author=author, initials="")
            for line in lines[1:]:
                comment.add_paragraph(line)
        else:  # deleted
            for line in lines:
                revision += 1
                paragraph = document.add_paragraph(labels.deleted + " ")
                # python-docx has no API for revisions.
                deletion: Any = parse_xml(
                    '<w:del xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                    f'2006/main" w:id="{revision}" w:author="{escape(author)}" '
                    'w:date="2026-01-01T00:00:00Z"><w:r><w:delText xml:space="preserve">'
                    f"{escape(line)}</w:delText></w:r></w:del>"
                )
                paragraph._p.append(deletion)
    if rows:
        titles = (
            labels.name,
            labels.iin,
            labels.phone,
            labels.email,
            labels.note,
            labels.account,
            labels.birth,
            labels.address,
        )
        table = document.add_table(rows=1, cols=len(titles))
        for cell, title in zip(table.rows[0].cells, titles, strict=True):
            cell.text = title
        for row in rows:
            cells = table.add_row().cells
            texts = (
                row.name,
                row.iin,
                row.phone,
                row.email,
                row.note,
                row.account,
                row.birth,
                row.address,
            )
            for cell, text in zip(cells, texts, strict=True):
                cell.text = text
    buffer = io.BytesIO()
    document.save(buffer)
    main = ("word/document.xml",)
    locators: dict[str, Locator] = {
        "body": _parts(main),
        "split-runs": _parts(main),
        "table": _parts(main),
        "deleted": _parts(main),
        "header": _parts(("word/header*.xml",)),
        "footer": _parts(("word/footer*.xml",)),
        "comment": _parts(("word/comments*.xml",)),
        "authors": _parts(("*",)),
    }
    return _case(group, DocumentFormat.DOCX, "docx", buffer.getvalue(), gold, locators)


# --- XLSX ----------------------------------------------------------------------------

_X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_SST = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"


def _build_xlsx(group: str, samples: Sequence[Sample]) -> DocumentCase:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.comments import Comment

    labels, author = _LABELS[group], _AUTHORS[group]
    workbook = Workbook()
    notes = workbook.active
    assert notes is not None  # noqa: S101 - a new workbook always has a sheet
    notes.title = labels.notes_sheet
    archive = workbook.create_sheet(labels.archive_sheet)
    archive.sheet_state = "hidden"
    register = workbook.create_sheet(labels.register_sheet)
    workbook.properties.creator = workbook.properties.lastModifiedBy = author
    workbook.properties.created = workbook.properties.modified = _DATE

    gold = [Gold(author, PERSON, "authors")]
    rows: list[_Row] = []
    for place, sample in _deal(samples, ("cell", "hidden-sheet", "table", "comment")):
        values = _values(sample)
        if place == "table":
            row = _row(sample)
            rows.append(row)
            for text, kind in values:
                numeric = kind == KZ_IIN and text == row.iin and not text.startswith("0")
                gold.append(Gold(text, kind, "number-cell" if numeric else "table"))
            if _calendar_date(row.birth) is None:
                gold += _row_birth(row, values, "table")
            continue
        gold += [Gold(text, kind, place) for text, kind in values]
        if place == "cell":
            notes.append([sample.text.strip()])
        elif place == "hidden-sheet":
            archive.append([sample.text.strip()])
        else:  # comment
            notes.append([labels.see])
            cell = notes.cell(row=notes.max_row, column=1)
            cell.comment = Comment(sample.text.strip(), author)

    register.append(
        [
            labels.name,
            labels.iin,
            labels.phone,
            labels.email,
            labels.note,
            labels.score,
            labels.account,
            labels.birth,
            labels.address,
        ]
    )
    cached: dict[str, str] = {}
    for index, row in enumerate(rows, start=2):
        # "900101 300126" is a text.
        number = row.iin.isdecimal() and not row.iin.startswith("0")
        iin: str | int = int(row.iin) if number else row.iin
        birth: str | date = _calendar_date(row.birth) or row.birth
        if isinstance(birth, date):
            gold.append(Gold(birth.isoformat(), DATE_OF_BIRTH, "date-cell"))
        register.append(
            [
                row.name,
                iin,
                row.phone,
                row.email,
                row.note,
                index * 10,
                row.account,
                birth,
                row.address,
            ]
        )
        if row.email:
            register.cell(row=index, column=4).hyperlink = f"mailto:{row.email}"
            gold.append(Gold(row.email, EMAIL, "hyperlink"))
        if row.name:
            gold.append(Gold(row.name, PERSON, "chart-cache"))
            result = f"{labels.responsible} {row.name}"
            notes.append([f'="{result}"'])
            cached[f"A{notes.max_row}"] = result
            gold.append(Gold(row.name, PERSON, "formula"))
    names = [row.name for row in rows if row.name]
    if names and notes.oddHeader is not None:
        notes.oddHeader.center.text = f"{labels.responsible} {names[0]}"
        gold.append(Gold(names[0], PERSON, "header-footer"))
    if rows:
        chart = BarChart()
        last = len(rows) + 1
        chart.add_data(
            Reference(register, min_col=6, min_row=1, max_row=last), titles_from_data=True
        )
        chart.set_categories(Reference(register, min_col=1, min_row=2, max_row=last))
        register.add_chart(chart, "H2")

    buffer = io.BytesIO()
    workbook.save(buffer)
    files = _unzip(buffer.getvalue())
    _cache_formulas(files, "xl/worksheets/sheet1.xml", cached)
    _cache_chart_labels(files, [row.name for row in rows])
    _share_strings(files)
    locators: dict[str, Locator] = {
        "cell": _sheet(labels.notes_sheet),
        "formula": _sheet(labels.notes_sheet),
        "header-footer": _sheet(labels.notes_sheet),
        "hidden-sheet": _sheet(labels.archive_sheet),
        "table": _sheet(labels.register_sheet),
        "number-cell": _sheet(labels.register_sheet),
        "date-cell": _sheet_dates(labels.register_sheet),
        "hyperlink": _sheet(labels.register_sheet, relationships=True),
        "comment": _parts(("xl/comments*",)),
        "chart-cache": _parts(("xl/charts/*",)),
        "authors": _parts(("*",)),
    }
    return _case(group, DocumentFormat.XLSX, "xlsx", _zip(files), gold, locators)


def _cache_formulas(files: dict[str, bytes], part: str, cached: Mapping[str, str]) -> None:
    """Add the cached results Excel saves with formulas (openpyxl writes none)."""
    root = etree.fromstring(files[part])
    for cell in root.iter(f"{{{_X}}}c"):
        result = cached.get(cell.get("r", ""))
        if result is None:
            continue
        for value in cell.findall(f"{{{_X}}}v"):
            cell.remove(value)
        cell.set("t", "str")
        etree.SubElement(cell, f"{{{_X}}}v").text = result
    files[part] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _cache_chart_labels(files: dict[str, bytes], labels: Sequence[str]) -> None:
    """Give the chart's category axis the string cache Excel saves with it."""
    for part in [n for n in files if fnmatch.fnmatch(n, "xl/charts/chart*.xml")]:
        root = etree.fromstring(files[part])
        for category in root.iter(f"{{{_C}}}cat"):
            formula = category.find(f".//{{{_C}}}f")
            reference = formula.text if formula is not None else ""
            for child in list(category):
                category.remove(child)
            string_ref = etree.SubElement(category, f"{{{_C}}}strRef")
            etree.SubElement(string_ref, f"{{{_C}}}f").text = reference
            cache = etree.SubElement(string_ref, f"{{{_C}}}strCache")
            etree.SubElement(cache, f"{{{_C}}}ptCount", val=str(len(labels)))
            for index, label in enumerate(labels):
                point = etree.SubElement(cache, f"{{{_C}}}pt", idx=str(index))
                etree.SubElement(point, f"{{{_C}}}v").text = label
        files[part] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _share_strings(files: dict[str, bytes]) -> None:
    """Move inline strings into a shared-string table, as Excel saves them."""
    table: dict[str, int] = {}
    for part in sorted(n for n in files if fnmatch.fnmatch(n, "xl/worksheets/sheet*.xml")):
        root = etree.fromstring(files[part])
        for cell in root.iter(f"{{{_X}}}c"):
            inline = cell.find(f"{{{_X}}}is")
            if cell.get("t") != "inlineStr" or inline is None:
                continue
            index = table.setdefault("".join(inline.itertext()), len(table))
            cell.remove(inline)
            cell.set("t", "s")
            etree.SubElement(cell, f"{{{_X}}}v").text = str(index)
        files[part] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    items = "".join(f'<si><t xml:space="preserve">{escape(text)}</t></si>' for text in table)
    files["xl/sharedStrings.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<sst xmlns="{_X}" '
        f'count="{len(table)}" uniqueCount="{len(table)}">{items}</sst>'
    ).encode()
    types = etree.fromstring(files["[Content_Types].xml"])
    if not any(o.get("PartName") == "/xl/sharedStrings.xml" for o in types):
        etree.SubElement(
            types, f"{{{_CT}}}Override", PartName="/xl/sharedStrings.xml", ContentType=_SST
        )
    files["[Content_Types].xml"] = etree.tostring(
        types, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    rels = etree.fromstring(files["xl/_rels/workbook.xml.rels"])
    if not any(r.get("Target", "").endswith("sharedStrings.xml") for r in rels):
        etree.SubElement(
            rels,
            f"{{{_PR}}}Relationship",
            Id="rIdCorpusSst",
            Type=f"{_R}/sharedStrings",
            Target="sharedStrings.xml",
        )
    files["xl/_rels/workbook.xml.rels"] = etree.tostring(
        rels, xml_declaration=True, encoding="UTF-8", standalone=True
    )


def _sheet(title: str, relationships: bool = False) -> Locator:
    """One sheet's text: cells (shared strings resolved), formulas, headers; or the
    targets of its relationships (hyperlinks)."""

    def read(data: bytes) -> str:
        files = _unzip(data)
        workbook = _parse(files["xl/workbook.xml"])
        targets = {
            r.get("Id"): _target("xl", r.get("Target", ""))
            for r in _parse(files["xl/_rels/workbook.xml.rels"])
        }
        part = next(
            targets[s.get(f"{{{_R}}}id")]
            for s in workbook.iter(f"{{{_X}}}sheet")
            if s.get("name") == title
        )
        if relationships:
            folder, name = posixpath.split(part)
            rels = files.get(f"{folder}/_rels/{name}.rels")
            return _xml_text(_parse(rels)) if rels else ""
        shared = []
        if "xl/sharedStrings.xml" in files:
            shared = [
                "".join(t.text or "" for t in item.iter(f"{{{_X}}}t"))
                for item in _parse(files["xl/sharedStrings.xml"]).iter(f"{{{_X}}}si")
            ]
        root = _parse(files[part])
        texts = [_xml_text(root)]
        for cell in root.iter(f"{{{_X}}}c"):
            value = cell.find(f"{{{_X}}}v")
            if cell.get("t") == "s" and value is not None and value.text:
                texts.append(shared[int(value.text)])
        return "\n".join(texts)

    return read


def _sheet_dates(title: str) -> Locator:
    """The dates a sheet's cells hold as dates (numbers in a date format), ISO, read
    with openpyxl: a date anonymized into text is no longer one."""
    return lambda data: _workbook_dates(data, title)


def _workbook_dates(data: bytes, title: str | None = None) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data))
    sheets = [workbook[title]] if title is not None else workbook.worksheets
    return "\n".join(
        cell.value.date().isoformat()
        for sheet in sheets
        for row in sheet.iter_rows()
        for cell in row
        if isinstance(cell.value, datetime)
    )


def _target(folder: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(folder, target))


# --- PDF -----------------------------------------------------------------------------


def _build_pdf(group: str, samples: Sequence[Sample]) -> DocumentCase:
    import pymupdf

    author = _AUTHORS[group]
    document = pymupdf.open()
    gold = [Gold(author, PERSON, "authors")]
    pages: dict[str, list[int]] = {}
    toc: list[list[Any]] = []
    subject = ""
    places = (
        "page", "rotated-page", "invisible-layer", "annotation", "form-field", "outline",
        "metadata",
    )  # fmt: skip
    for index, (place, sample) in enumerate(_deal(samples, places)):
        gold += [Gold(text, kind, place) for text, kind in _values(sample)]
        text = sample.text.strip()
        if place == "outline":
            toc.append([1, " ".join(_lines(sample)), 1])
            continue
        if place == "metadata":
            subject = " ".join(filter(None, (subject, *_lines(sample))))
            continue
        page = document.new_page()
        pages.setdefault(place, []).append(page.number)
        if place in ("page", "rotated-page"):
            _write(page, text)
            if place == "rotated-page":
                page.set_rotation(90)
        elif place == "invisible-layer":
            scan = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 32, 32), False)
            scan.set_rect(scan.irect, (235,))
            page.insert_image(page.rect, pixmap=scan)
            _write(page, text, render_mode=3)
        elif place == "annotation":
            _write(page, f"Note {index}")
            annotation = page.add_text_annot((72, 200), text)
            annotation.set_info(title=author, content=text)
            annotation.update()
        else:  # form-field
            _write(page, f"Form {index}")
            widget = pymupdf.Widget()
            widget.field_type = _constant("PDF_WIDGET_TYPE_TEXT")
            widget.field_name = f"note{index}"
            widget.field_flags = _constant("PDF_TX_FIELD_IS_MULTILINE")
            widget.rect = pymupdf.Rect(72, 200, 520, 400)
            widget.field_value = text
            page.add_widget(widget)
    if document.page_count == 0:
        _write(document.new_page(), "Synthetic corpus")
    if toc:
        document.set_toc(toc)
    document.set_metadata(
        {
            "author": author,
            "title": "Synthetic corpus",
            "subject": subject,
            "creator": "corpus",
            "producer": "corpus",
            "creationDate": _PDF_DATE,
            "modDate": _PDF_DATE,
        }
    )
    data = document.tobytes(garbage=3, deflate=True)
    document.close()
    locators: dict[str, Locator] = {place: _pdf_pages(numbers) for place, numbers in pages.items()}
    locators |= {
        "annotation": _pdf_annotations,
        "form-field": _pdf_fields,
        "outline": _pdf_outline,
        "metadata": _pdf_metadata,
        "authors": _pdf_authors,
    }
    return _case(group, DocumentFormat.PDF, "pdf", data, gold, locators)


def _constant(name: str) -> int:
    """A PyMuPDF constant its type stubs do not declare."""
    import pymupdf

    return int(getattr(pymupdf, name))


def _write(page: Any, text: str, render_mode: int = 0) -> None:
    import pymupdf

    writer = pymupdf.TextWriter(page.rect)
    box = pymupdf.Rect(72, 72, page.rect.width - 72, page.rect.height - 72)
    writer.fill_textbox(box, text, font=pymupdf.Font("helv"), fontsize=11)
    writer.write_text(page, render_mode=render_mode)


def _open_pdf(data: bytes) -> Any:
    import pymupdf

    return pymupdf.open(stream=data, filetype="pdf")


def _pdf_pages(numbers: Sequence[int]) -> Locator:
    def read(data: bytes) -> str:
        with _open_pdf(data) as document:
            return "\n".join(str(document[n].get_text()) for n in numbers)

    return read


def _pdf_annotations(data: bytes) -> str:
    with _open_pdf(data) as document:
        return "\n".join(
            f"{a.info.get('content', '')}\n{a.info.get('subject', '')}"
            for page in document
            for a in page.annots()
        )


def _pdf_fields(data: bytes) -> str:
    with _open_pdf(data) as document:
        return "\n".join(str(w.field_value) for page in document for w in page.widgets())


def _pdf_outline(data: bytes) -> str:
    with _open_pdf(data) as document:
        return "\n".join(str(entry[1]) for entry in document.get_toc())


def _pdf_metadata(data: bytes) -> str:
    with _open_pdf(data) as document:
        values = [str(v) for v in (document.metadata or {}).values()]
        return "\n".join([*values, document.get_xml_metadata() or ""])


def _pdf_authors(data: bytes) -> str:
    with _open_pdf(data) as document:
        titles = [str(a.info.get("title", "")) for page in document for a in page.annots()]
        return "\n".join([str((document.metadata or {}).get("author", "")), *titles])


def _pdf_all_text(data: bytes) -> str:
    """Page text, values, object dictionaries, decoded streams and the raw bytes."""
    import re

    raw = data.decode("latin-1")
    texts = [raw]
    for match in re.finditer(r"<FEFF((?:[0-9A-Fa-f]{4})+)>", raw, re.IGNORECASE):
        texts.append(bytes.fromhex(match.group(1)).decode("utf-16-be", "replace"))
    with _open_pdf(data) as document:
        for page in document:
            texts.append(page.get_text())
            for annotation in page.annots():
                texts.extend(str(v) for v in annotation.info.values())
            texts.extend(str(w.field_value) for w in page.widgets())
            texts.extend(str(link.get("uri")) for link in page.get_links())
        texts.extend(str(entry[1]) for entry in document.get_toc())
        texts.extend(str(v) for v in (document.metadata or {}).values())
        texts.append(document.get_xml_metadata() or "")
        for xref in range(1, document.xref_length()):
            texts.append(document.xref_object(xref))
            for key in document.xref_get_keys(xref):
                kind, value = document.xref_get_key(xref, key)
                if kind == "string":
                    texts.append(value)
            if document.xref_is_stream(xref):
                stream = (document.xref_stream(xref) or b"").decode("latin-1")
                # A font's ToUnicode map lists glyph codes in hex ("<0008> <2019>"), not
                # document text; a year such as "2019" would match one of its codes.
                if "begincmap" not in stream:
                    texts.append(stream)
    return "\n".join(texts)


# --- CSV -----------------------------------------------------------------------------


def _build_csv(group: str, samples: Sequence[Sample]) -> DocumentCase:
    labels = _LABELS[group]
    # Russian exports from Excel are usually cp1251 with ";"; the rest UTF-8 with ",".
    encoding, delimiter, newline = (
        ("cp1251", ";", "\r\n") if group == "ru" else ("utf-8-sig", ",", "\n")
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator=newline)
    writer.writerow(
        [
            "№",
            labels.name,
            labels.iin,
            labels.phone,
            labels.email,
            labels.note,
            labels.account,
            labels.birth,
            labels.address,
        ]
    )
    gold = []
    for number, sample in enumerate(samples, start=1):
        row = _row(sample)
        columns = {row.name, row.iin, row.phone, row.email, row.account, row.birth, row.address}
        writer.writerow(
            [
                number,
                row.name,
                row.iin,
                row.phone,
                row.email,
                row.note,
                row.account,
                row.birth,
                row.address,
            ]
        )
        values = _values(sample)
        for text, kind in values:
            gold.append(Gold(text, kind, "column" if text in columns else "note"))
        gold += _row_birth(row, values, "column")
    locators: dict[str, Locator] = {"column": decode_text, "note": decode_text}
    data = buffer.getvalue().encode(encoding)
    return _case(group, DocumentFormat.CSV, "csv", data, gold, locators)


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("cp1251", "replace")


# --- shared --------------------------------------------------------------------------


def _case(
    group: str,
    document_format: DocumentFormat,
    suffix: str,
    data: bytes,
    gold: list[Gold],
    locators: dict[str, Locator],
) -> DocumentCase:
    return DocumentCase(
        id=f"{suffix}-{group}",
        format=document_format,
        lang=group,
        name=f"corpus-{group}.{suffix}",
        data=data,
        gold=tuple(dict.fromkeys(gold)),
        places=locators,
    )


def _unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _zip(files: Mapping[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), content)
    return buffer.getvalue()


_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


def _parse(data: bytes) -> Any:
    return etree.fromstring(data, parser=_PARSER)


def _parts(patterns: Sequence[str]) -> Locator:
    return lambda data: _ooxml_text(data, patterns)


def _ooxml_text(data: bytes, patterns: Sequence[str], raw: bool = False) -> str:
    texts = []
    for name, content in _unzip(data).items():
        if not any(fnmatch.fnmatch(name, p) for p in patterns):
            continue
        try:
            texts.append(_xml_text(_parse(content)))
        except etree.XMLSyntaxError:
            if raw:  # binary parts, and VML that is not well-formed
                texts.append(content.decode("utf-8", "replace"))
    return "\n".join(texts)


_TEXT = {"t", "delText", "instrText", "v", "f", "oddHeader", "evenHeader", "firstHeader",
         "oddFooter", "evenFooter", "firstFooter"}  # fmt: skip
_BREAKS = {"br", "cr", "tab"}
_PARAGRAPHS = {"p", "si", "is", "c", "pt", "comment", "text"}


def _xml_text(root: Any) -> str:
    """Attribute values, text nodes, and paragraphs with their runs joined (a value split
    over runs is found whole)."""
    texts = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        texts.extend(element.attrib.values())
        if element.text and element.text.strip():
            texts.append(element.text)
        if etree.QName(element).localname in _PARAGRAPHS:
            texts.append(_joined(element))
    return "\n".join(texts)


def _joined(paragraph: Any) -> str:
    parts = []
    for node in paragraph.iter():
        if not isinstance(node.tag, str):
            continue
        name = etree.QName(node).localname
        if name in _BREAKS:
            parts.append("\n")
        elif name in _TEXT and node.text:
            parts.append(node.text)
    return "".join(parts)
