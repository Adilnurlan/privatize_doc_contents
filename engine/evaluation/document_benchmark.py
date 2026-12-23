"""Benchmark the whole pipeline on the synthetic documents (CLAUDE.md §13).

For every document: parse, analyze, anonymize with no human review (every detection is
replaced, as ``privacy-engine process`` does), verify, then measure the output with
readers independent of the engine's parsers where possible:

* **removal** (redaction completeness): share of gold values no longer found in their
  place, and anywhere in the file;
* **approved removal**: every value the engine replaced must be gone from the whole
  file (target 100 %);
* **extras**: replaced values that overlap no gold value (false positives);
* **text kept**: text outside the replacements is unchanged (blocks re-read with the
  format's parser; for PDF, words found again where they were);
* **structure kept**: format-specific items unchanged (paragraphs and run formatting,
  cell styles and formulas, pages and images, rows and encoding);
* time per document.

A value matches at word boundaries, with any whitespace between its words (a PDF line
may wrap inside a name). Scores describe this synthetic corpus only.
"""

from __future__ import annotations

import io
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import regex

from engine.core.anonymization.anonymizer import plan_replacements
from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import BlockKind, DocumentFormat
from engine.core.pipeline.documents import export_document, load_document
from engine.evaluation.document_corpus import TRAPS, DocumentCase, Gold, all_text, decode_text
from engine.parsers.base import DocumentError, SourceFile

__all__ = [
    "CaseResult",
    "contains",
    "evaluate_documents",
    "format_document_table",
]

DETERMINISTIC = (
    "KZ_IIN",
    "KZ_BIN",
    "KZ_IBAN",
    "PAYMENT_CARD",
    "PHONE_NUMBER",
    "EMAIL_ADDRESS",
    "IP_ADDRESS",
    "DATE_OF_BIRTH",
    "ADDRESS",
    "ORGANIZATION",
)
_POSITION_TOLERANCE = 1.0  # points


def contains(text: str, value: str) -> bool:
    words = [regex.escape(word) for word in value.split()]
    pattern = rf"(?<![^\W_]){r'\s+'.join(words)}(?![^\W_])"
    return regex.search(pattern, text) is not None


def _spaced(value: str) -> str:
    return " ".join(value.split())


@dataclass
class CaseResult:
    case: DocumentCase = field(repr=False)
    error: str | None = None
    verified: bool = False
    # (gold, removed from its place, removed from the whole file)
    removal: list[tuple[Gold, bool, bool]] = field(default_factory=list)
    replaced: int = 0
    replaced_left: list[str] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)
    text_total: int = 0
    text_kept: int = 0
    text_changed: list[str] = field(default_factory=list)
    structure_total: int = 0
    structure_kept: int = 0
    structure_changed: list[str] = field(default_factory=list)
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)


def evaluate_documents(
    analyzer: Analyzer,
    cases: Sequence[DocumentCase],
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER,
) -> list[CaseResult]:
    return [_evaluate(analyzer, case, mode) for case in cases]


def _evaluate(analyzer: Analyzer, case: DocumentCase, mode: AnonymizationMode) -> CaseResult:
    result = CaseResult(case)
    started = time.perf_counter()
    try:
        loaded = load_document(SourceFile(case.name, case.data))
        analysis = analyzer.analyze(loaded.document)
        outcome = export_document(loaded, analysis, mode=mode)
    except DocumentError as error:
        result.error = str(error)
        return result
    result.seconds = time.perf_counter() - started
    result.verified = outcome.report.verification.passed
    result.warnings = sorted({w.code for w in outcome.report.warnings})
    output = outcome.data

    everything = all_text(case.format, output)
    for gold in case.gold:
        in_place = not contains(case.place_text(gold.place, output), gold.text)
        result.removal.append((gold, in_place, not contains(everything, gold.text)))

    plan = plan_replacements(loaded.document, analysis, mode, PendingPolicy.REDACT)
    values = sorted({e.original_text for e in plan.replaced})
    result.replaced = len(values)
    result.replaced_left = [v for v in values if contains(everything, v)]
    gold_texts = {_spaced(g.text) for g in case.gold}
    result.extras = [
        v for v in values if not any(_spaced(v) in g or g in _spaced(v) for g in gold_texts)
    ]

    if case.format is DocumentFormat.PDF:
        _pdf_words_kept(result, case.data, output, values)
    else:
        _blocks_kept(result, loaded, plan, output)
    _structure(result, case.format, case.data, output)
    return result


# --- text kept -----------------------------------------------------------------------


def _blocks_kept(result: CaseResult, loaded: Any, plan: Any, output: bytes) -> None:
    """Every block reads as the original with exactly the planned replacements."""
    from engine.exporters.ooxml import apply_to_value

    after = {
        b.id: b.text
        for b in loaded.handler.parser.parse(SourceFile(loaded.source.name, output)).document.blocks
    }
    edits = defaultdict(list)
    for replacement in plan.replacements:
        edits[replacement.block_id].append((replacement.start, replacement.end, replacement.text))
    for block in loaded.document.blocks:
        if block.kind is BlockKind.AUTHOR:  # identity removal changes these by design
            continue
        result.text_total += 1
        if after.get(block.id) == apply_to_value(block.text, edits.get(block.id, ())):
            result.text_kept += 1
        else:
            result.text_changed.append(block.id)


def _pdf_words(data: bytes) -> list[list[tuple[str, float, float]]]:
    """Words of the page content only: annotations and form fields are removed first,
    as their appearances are rebuilt when a value in them is replaced."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        pages = []
        for page in document:
            for widget in list(page.widgets()):
                page.delete_widget(widget)
            for annotation in list(page.annots()):
                page.delete_annot(annotation)
            pages.append([(w[4], w[0], w[3]) for w in page.get_text("words")])
        return pages


def _pdf_words_kept(
    result: CaseResult, source: bytes, output: bytes, replaced: Sequence[str]
) -> None:
    before, after = _pdf_words(source), _pdf_words(output)
    punctuation = ".,;:!?()[]«»\"'—"
    # Words of replaced values are gone by design; any other word must stay put.
    removed = {w.strip(punctuation) for value in replaced for w in value.split()}
    for number, words in enumerate(before):
        found: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for word, x, y in after[number] if number < len(after) else ():
            found[word].append((x, y))
        for word, x, y in words:
            core = word.strip(punctuation)
            if not core or core in removed or any(v in word for v in replaced):
                continue
            result.text_total += 1
            if any(
                abs(x - fx) <= _POSITION_TOLERANCE and abs(y - fy) <= _POSITION_TOLERANCE
                for fx, fy in found.get(word, ())
            ):
                result.text_kept += 1
            else:
                result.text_changed.append(f"page {number + 1}")


# --- structure kept ------------------------------------------------------------------


def _structure(
    result: CaseResult, document_format: DocumentFormat, source: bytes, output: bytes
) -> None:
    readers = {
        DocumentFormat.DOCX: _docx_items,
        DocumentFormat.XLSX: _xlsx_items,
        DocumentFormat.PDF: _pdf_items,
        DocumentFormat.CSV: _csv_items,
    }
    reader = readers.get(document_format)
    if reader is None:
        return
    before, after = reader(source), reader(output)
    for key, value in before.items():
        result.structure_total += 1
        if after.get(key) == value:
            result.structure_kept += 1
        else:
            result.structure_changed.append(key)


def _docx_items(data: bytes) -> dict[str, object]:
    import docx

    document = docx.Document(io.BytesIO(data))
    items: dict[str, object] = {}

    def paragraphs(prefix: str, container: Any) -> None:
        for index, paragraph in enumerate(container.paragraphs):
            items[f"{prefix} p{index}"] = (
                paragraph.style.name if paragraph.style is not None else None,
                paragraph.alignment,
                tuple(
                    (r.bold, r.italic, r.underline, r.font.size, r.font.name)
                    for r in paragraph.runs
                ),
            )

    paragraphs("body", document)
    for t, table in enumerate(document.tables):
        items[f"table {t} shape"] = (len(table.rows), len(table.columns))
        for r, row in enumerate(table.rows):
            for c, cell in enumerate(row.cells):
                paragraphs(f"table {t} r{r}c{c}", cell)
    for s, section in enumerate(document.sections):
        items[f"section {s} page"] = (
            section.page_width,
            section.page_height,
            section.left_margin,
            section.top_margin,
        )
        paragraphs(f"section {s} header", section.header)
        paragraphs(f"section {s} footer", section.footer)
    items["comments"] = len(list(document.comments))
    items["inline shapes"] = len(document.inline_shapes)
    return items


def _xlsx_items(data: bytes) -> dict[str, object]:
    import zipfile

    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data))
    items: dict[str, object] = {"sheets": tuple((s.title, s.sheet_state) for s in workbook)}
    for sheet in workbook:
        name = sheet.title
        items[f"{name} size"] = sheet.dimensions
        items[f"{name} merged"] = tuple(str(r) for r in sheet.merged_cells.ranges)
        items[f"{name} widths"] = tuple(
            (k, d.width) for k, d in sorted(sheet.column_dimensions.items())
        )
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None and not cell.has_style:
                    continue
                formula = isinstance(cell.value, str) and cell.value.startswith("=")
                items[f"{name}!{cell.coordinate}"] = (
                    cell.style_id,
                    cell.number_format,
                    formula,
                    cell.comment is not None,
                    cell.hyperlink is not None,
                )
    items["defined names"] = tuple(sorted(workbook.defined_names))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        items["charts"] = sum(n.startswith("xl/charts/chart") for n in archive.namelist())
    return items


def _pdf_items(data: bytes) -> dict[str, object]:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        items: dict[str, object] = {"pages": document.page_count}
        for page in document:
            number = page.number
            items[f"page {number} box"] = tuple(page.mediabox)
            items[f"page {number} rotation"] = page.rotation
            items[f"page {number} images"] = len(page.get_images())
            items[f"page {number} annotations"] = tuple(sorted(a.type[1] for a in page.annots()))
            items[f"page {number} fields"] = tuple(
                sorted(str(w.field_name) for w in page.widgets())
            )
        items["outline"] = len(document.get_toc())
        return items


def _csv_items(data: bytes) -> dict[str, object]:
    import csv

    text = decode_text(data)
    delimiter = (
        ";" if text.split("\n", 1)[0].count(";") > text.split("\n", 1)[0].count(",") else ","
    )
    items: dict[str, object] = {
        "bom": data.startswith(b"\xef\xbb\xbf"),
        "utf-8": _is_utf8(data),
        "line endings": text.count("\r\n"),
        "delimiter": delimiter,
    }
    for number, row in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)):
        items[f"row {number}"] = len(row)
    return items


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


# --- report --------------------------------------------------------------------------


def _share(part: int, whole: int) -> str:
    return f"{part / whole:7.1%}" if whole else "      -"


def format_document_table(results: Sequence[CaseResult]) -> str:
    header = (
        f"{'format':7} {'docs':>4} {'verif':>5} {'gold':>5} {'removed':>7} {'anywhere':>8} "
        f"{'person':>7} {'determ':>7} {'approved':>8} {'extras':>6} {'text':>7} "
        f"{'struct':>7} {'s/doc':>6}"
    )
    lines = [header, "-" * len(header)]
    by_format: dict[str, list[CaseResult]] = defaultdict(list)
    for result in results:
        by_format[result.case.format.value].append(result)
    for name, group in [*sorted(by_format.items()), ("all", list(results))]:
        removal = [r for result in group for r in result.removal]

        def removed(entity_types: Sequence[str] | None, rows: list[Any] = removal) -> str:
            chosen = [r for r in rows if entity_types is None or r[0].entity_type in entity_types]
            return _share(sum(r[1] for r in chosen), len(chosen))

        replaced = sum(r.replaced for r in group)
        left = sum(len(r.replaced_left) for r in group)
        timed = [r.seconds for r in group if r.error is None]
        text = _share(sum(r.text_kept for r in group), sum(r.text_total for r in group))
        structure = _share(
            sum(r.structure_kept for r in group), sum(r.structure_total for r in group)
        )
        lines.append(
            f"{name:7} {len(group):4} {sum(r.verified for r in group):5} {len(removal):5} "
            f"{removed(None)} {_share(sum(r[2] for r in removal), len(removal)):>8} "
            f"{removed(('PERSON',))} {removed(DETERMINISTIC)} "
            f"{_share(replaced - left, replaced):>8} {sum(len(r.extras) for r in group):6} "
            f"{text} {structure} "
            f"{(sum(timed) / len(timed) if timed else 0):6.2f}"
        )
    lines.append(
        "verif: documents that passed export verification.  removed: gold values gone "
        "from their place;\nanywhere: from the whole file.  approved: replaced values gone "
        "from the whole file.\nextras: replaced values that are not gold.  text/struct: "
        "kept unchanged outside the replacements."
    )

    places: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for result in results:
        for gold, in_place, _ in result.removal:
            places[(result.case.format.value, gold.place)].append(in_place)
    lines += ["", f"{'format':7} {'place':16} {'gold':>5} {'removed':>7}  trap"]
    for (name, place), flags in sorted(places.items()):
        trap = TRAPS.get(place, "")
        lines.append(f"{name:7} {place:16} {len(flags):5} {_share(sum(flags), len(flags))}  {trap}")
    errors = [r for r in results if r.error]
    if errors:
        lines.append("")
        lines += [f"refused: {r.case.id}: {r.error}" for r in errors]
    return "\n".join(lines)
