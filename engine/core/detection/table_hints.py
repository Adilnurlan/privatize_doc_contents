"""Column-header hints for tables (contextual detection, layer 3).

A table cell has no sentence around it, so NER often misses a bare "Иванов Иван" and an
IIN with a typo gets no "ИИН" label next to it. The column header supplies that context:
in a column titled "ФИО", every value is a candidate person name; in a column titled
"ИИН", every value with enough digits is a candidate IIN, valid checksum or not.

Hints are candidates for review (method ``context``, score 0.6), never silent decisions.
The header is the first row of a table (a sheet, a DOCX table, or the whole CSV file)
with at least one recognized column title, among its first rows: a sheet often starts
with a caption such as "Список сотрудников" above the real header. Keywords are a small
fixed list, compared after normalization (case, "ё", punctuation, spaces); a header
matches when it *is* a keyword, so "Наименование товара" or "Name of product" do not
make a column personal.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import regex

from engine.core.detection.entity_types import (
    EMAIL_ADDRESS,
    IP_ADDRESS,
    KZ_IIN,
    PERSON,
    PHONE_NUMBER,
)
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import BlockKind, DocumentIR, Language, TextBlock

__all__ = ["HEADER_KEYWORDS", "HINT_SCORE", "author_hints", "column_hints", "normalize_header"]

HINT_SCORE = 0.6
RECOGNIZER = "column-hint"
# How many of a table's first rows are searched for the header row.
HEADER_SEARCH_ROWS = 10

HEADER_KEYWORDS: dict[str, frozenset[str]] = {
    PERSON: frozenset(
        {
            # ru
            "фио",
            "фамилия имя отчество",
            "фамилия",
            "имя",
            "отчество",
            "фамилия и имя",
            "фио сотрудника",
            "фио клиента",
            "сотрудник",
            "клиент",
            "работник",
            "ответственный",
            "руководитель",
            "контактное лицо",
            "подписант",
            # kk
            "аты-жөні",
            "аты жөні",
            "тегі",
            "аты",
            "әкесінің аты",
            "қызметкер",
            "жауапты тұлға",
            # en
            "name",
            "full name",
            "first name",
            "last name",
            "surname",
            "given name",
            "employee",
            "employee name",
            "customer name",
            "client name",
            "contact person",
        }
    ),
    KZ_IIN: frozenset({"иин", "жсн", "iin", "иин сотрудника", "иин клиента"}),
    EMAIL_ADDRESS: frozenset(
        {
            "email",
            "e-mail",
            "эл почта",
            "электронная почта",
            "почта",
            "e-mail адрес",
            "электрондық пошта",
            "эл пошта",
            "email address",
            "mail",
        }
    ),
    PHONE_NUMBER: frozenset(
        {
            "телефон",
            "тел",
            "моб телефон",
            "мобильный телефон",
            "мобильный",
            "контактный телефон",
            "номер телефона",
            "ұялы телефон",
            "телефон нөмірі",
            "phone",
            "phone number",
            "mobile",
            "mobile phone",
            "tel",
            "telephone",
        }
    ),
    IP_ADDRESS: frozenset({"ip", "ip адрес", "ip-адрес", "ip address", "ip-address"}),
}

_SEPARATORS = regex.compile(r"[\s._:;,()\[\]/\\*№#]+")


def normalize_header(text: str) -> str:
    """ "Ф.И.О.:" -> "фио", "E-mail " -> "e-mail", "Моб. телефон" -> "моб телефон"."""
    text = text.casefold().replace("ё", "е")
    words = [w for w in _SEPARATORS.split(text) if w]
    joined = " ".join(words)
    # Abbreviations written letter by letter with dots: "ф и о" -> "фио".
    if all(len(w) == 1 for w in words):
        joined = "".join(words)
    return joined


_NORMALIZED_KEYWORDS = {
    entity_type: frozenset(normalize_header(k) for k in keywords)
    for entity_type, keywords in HEADER_KEYWORDS.items()
}


def _keyword_type(header: str, wanted: frozenset[str]) -> str | None:
    normalized = normalize_header(header)
    for entity_type, keywords in _NORMALIZED_KEYWORDS.items():
        if entity_type in wanted and normalized in keywords:
            return entity_type
    return None


_DIGITS = regex.compile(r"\d")
_LETTERS = regex.compile(r"\p{L}")

# Is a cell's text plausible for the type at all? Keeps "-", "н/д" and totals out.
_PLAUSIBLE: dict[str, Callable[[str], bool]] = {
    PERSON: lambda t: len(_LETTERS.findall(t)) >= 2,
    KZ_IIN: lambda t: len(_DIGITS.findall(t)) >= 6,
    EMAIL_ADDRESS: lambda t: "@" in t,
    PHONE_NUMBER: lambda t: len(_DIGITS.findall(t)) >= 6,
    IP_ADDRESS: lambda t: bool(_DIGITS.search(t)) and ("." in t or ":" in t),
}


def column_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate entity for every plausible cell under a recognized header."""
    wanted = frozenset(entity_types)
    tables: dict[tuple[str | None, str | None], list[TextBlock]] = {}
    for block in document.blocks:
        if block.kind is BlockKind.TABLE_CELL and block.origin.row and block.origin.column:
            tables.setdefault((block.origin.sheet, block.origin.table), []).append(block)

    hints: list[DetectedEntity] = []
    for cells in tables.values():
        header_row, column_types = _header(cells, wanted)
        if not column_types:
            continue
        for cell in cells:
            entity_type = column_types.get(cell.origin.column or 0)
            if entity_type is None or (cell.origin.row or 0) <= header_row:
                continue
            if not _PLAUSIBLE[entity_type](cell.text):
                continue
            start = len(cell.text) - len(cell.text.lstrip())
            end = len(cell.text.rstrip())
            hints.append(
                DetectedEntity(
                    entity_type=entity_type,
                    original_text=cell.text[start:end],
                    block_id=cell.id,
                    start=start,
                    end=end,
                    score=HINT_SCORE,
                    language=language_of(cell),
                    location=document.location(cell.id, start),
                    detection_method=DetectionMethod.CONTEXT,
                    recognizer=RECOGNIZER,
                )
            )
    return hints


def author_hints(
    document: DocumentIR,
    entity_types: Iterable[str],
    language_of: Callable[[TextBlock], Language],
) -> list[DetectedEntity]:
    """A candidate person for every author block (document, comment, revision author).

    Authors are removed on export anyway; the candidate makes their copies elsewhere
    visible to review and to propagation - Excel starts a comment with "Author name:".
    """
    if PERSON not in frozenset(entity_types):
        return []
    hints = []
    for block in document.blocks:
        if block.kind is not BlockKind.AUTHOR or not _PLAUSIBLE[PERSON](block.text):
            continue
        start = len(block.text) - len(block.text.lstrip())
        end = len(block.text.rstrip())
        hints.append(
            DetectedEntity(
                entity_type=PERSON,
                original_text=block.text[start:end],
                block_id=block.id,
                start=start,
                end=end,
                score=HINT_SCORE,
                language=language_of(block),
                location=document.location(block.id, start),
                detection_method=DetectionMethod.CONTEXT,
                recognizer="author",
            )
        )
    return hints


def _header(cells: list[TextBlock], wanted: frozenset[str]) -> tuple[int, dict[int, str]]:
    """The header row and its recognized columns: the first of the first rows that has
    a recognized title."""
    rows = sorted({cell.origin.row or 0 for cell in cells})[:HEADER_SEARCH_ROWS]
    by_row: dict[int, list[TextBlock]] = {}
    for cell in cells:
        by_row.setdefault(cell.origin.row or 0, []).append(cell)
    for row in rows:
        column_types: dict[int, str] = {}
        for cell in by_row[row]:
            entity_type = _keyword_type(cell.text, wanted) if cell.origin.column else None
            if entity_type and cell.origin.column:
                column_types[cell.origin.column] = entity_type
        if column_types:
            return row, column_types
    return 0, {}
