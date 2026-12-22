"""Column-header hints for tables (contextual detection, layer 3).

A table cell has no sentence around it, so NER often misses a bare "Иванов Иван" and an
IIN with a typo gets no "ИИН" label next to it. The column header supplies that context:
in a column titled "ФИО", every value is a candidate person name; in a column titled
"ИИН", every value with enough digits is a candidate IIN, valid checksum or not; the same
for BINs, IBANs ("ИИК"), card numbers and, when asked for, BICs. A "ИИН/БИН" column
types each value by its shape.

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
    BIC,
    EMAIL_ADDRESS,
    IP_ADDRESS,
    KZ_BIN,
    KZ_IBAN,
    KZ_IIN,
    PAYMENT_CARD,
    PERSON,
    PHONE_NUMBER,
)
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import BlockKind, DocumentIR, Language, TextBlock
from engine.recognizers.kazakh.bin import is_bin_shaped
from engine.recognizers.kazakh.iban import compact_iban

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
    KZ_BIN: frozenset(
        {"бин", "bin", "бсн", "бин компании", "бин организации", "бин контрагента", "ұйым бсн"}
    ),
    KZ_IBAN: frozenset(
        {
            "иик",
            "iban",
            "жск",
            "р/с",
            "расчетный счет",
            "номер счета",
            "банковский счет",
            "счет",
            "иик/iban",
            "шот",
            "шот нөмірі",
            "банк шоты",
            "account",
            "account number",
            "bank account",
        }
    ),
    PAYMENT_CARD: frozenset(
        {
            "карта",
            "номер карты",
            "банковская карта",
            "карта нөмірі",
            "card",
            "card number",
            "card no",
            "pan",
        }
    ),
    BIC: frozenset({"бик", "бик банка", "bic", "swift", "swift код", "swift code", "бск"}),
}

# A column of both kinds of 12-digit identifiers ("ИИН/БИН" of counterparties): each
# value is typed by its 5th digit, a day (0..3) in an IIN, a BIN type (4..6) in a BIN.
IIN_OR_BIN = "KZ_IIN|KZ_BIN"
MIXED_ID_HEADERS = frozenset(
    {"иин/бин", "бин/иин", "иин бин", "бин иин", "iin/bin", "bin/iin", "жсн/бсн", "бсн/жсн"}
)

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
_NORMALIZED_MIXED = frozenset(normalize_header(k) for k in MIXED_ID_HEADERS)


def _keyword_type(header: str, wanted: frozenset[str]) -> str | None:
    normalized = normalize_header(header)
    if normalized in _NORMALIZED_MIXED and wanted & {KZ_IIN, KZ_BIN}:
        return IIN_OR_BIN
    for entity_type, keywords in _NORMALIZED_KEYWORDS.items():
        if entity_type in wanted and normalized in keywords:
            return entity_type
    return None


def _cell_type(column_type: str, text: str, wanted: frozenset[str]) -> str | None:
    if column_type != IIN_OR_BIN:
        return column_type
    digits = "".join(_DIGITS.findall(text))
    chosen = KZ_BIN if is_bin_shaped(digits) else KZ_IIN
    return chosen if chosen in wanted else None


_DIGITS = regex.compile(r"\d")
_LETTERS = regex.compile(r"\p{L}")
# Shapes only: the recognizers check the values; a hint is for a value they reject.
_IBAN_LIKE = regex.compile(r"KZ[0-9A-Z]{14,22}")
_CARD_CHARS = regex.compile(r"[\d*xX•∗]")
_BIC_LIKE = regex.compile(r"(?i)[a-z]{4}[a-z]{2}[0-9a-z]{2}(?:[0-9a-z]{3})?")

# Is a cell's text plausible for the type at all? Keeps "-", "н/д" and totals out.
_PLAUSIBLE: dict[str, Callable[[str], bool]] = {
    PERSON: lambda t: len(_LETTERS.findall(t)) >= 2,
    KZ_IIN: lambda t: len(_DIGITS.findall(t)) >= 6,
    EMAIL_ADDRESS: lambda t: "@" in t,
    PHONE_NUMBER: lambda t: len(_DIGITS.findall(t)) >= 6,
    IP_ADDRESS: lambda t: bool(_DIGITS.search(t)) and ("." in t or ":" in t),
    KZ_BIN: lambda t: len(_DIGITS.findall(t)) >= 6,
    KZ_IBAN: lambda t: _IBAN_LIKE.fullmatch(compact_iban(t)) is not None,
    PAYMENT_CARD: lambda t: len(_DIGITS.findall(t)) >= 4 and len(_CARD_CHARS.findall(t)) >= 12,
    BIC: lambda t: _BIC_LIKE.fullmatch(t.strip()) is not None,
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
            column_type = column_types.get(cell.origin.column or 0)
            if column_type is None or (cell.origin.row or 0) <= header_row:
                continue
            entity_type = _cell_type(column_type, cell.text, wanted)
            if entity_type is None or not _PLAUSIBLE[entity_type](cell.text):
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
