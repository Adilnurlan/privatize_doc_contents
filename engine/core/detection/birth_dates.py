"""Dates of birth across a document.

Three document-level rules, run after the recognizers:

0. **A label in the paragraph before.** A paragraph that is only a birth label ("Год
   рождения:") labels the date, month or year that starts the next paragraph of the same
   part (a DOCX form typed with Enter). An empty paragraph between separates them, as a
   blank line does in text. Method ``context``.

1. **Same date, other spelling.** A date of birth found once is the same date elsewhere
   in the document, however it is written: ``12.08.1992`` under "Дата рождения" and
   ``12 августа 1992`` further down are one value. Every date whose calendar key equals
   a detected full date of birth is added, method ``propagated``. A date such as
   ``05/06/1979`` has two readings (5 June, May 6); a date equal to either is the same
   value. A year alone, or a month and a year, is never spread: "1998" in a birth line
   says nothing about "1998" in a revenue table.
2. **The date inside an IIN.** An IIN's first six digits are its holder's date of birth.
   A date in the document equal to the birth date of a valid IIN detected in it is
   reported as a date of birth (method ``context``), with no label needed.

Both rules only add dates that are not already covered by another detection.

Dates, and months with a year, that no detection covers are counted, so the report can
say that a date of birth written without a label would not have been found.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable
from itertools import pairwise

from engine.core.detection.entity_types import DATE_OF_BIRTH, KZ_IIN
from engine.core.detection.models import DetectedEntity, DetectionMethod, ProcessingWarning
from engine.core.document_ir.models import BlockKind, DocumentIR, Language, TextBlock
from engine.recognizers.common.date_of_birth import DateOfBirthRecognizer, is_birth_label
from engine.recognizers.common.dates import FoundDate, date_keys, find_dates, find_month_years
from engine.recognizers.kazakh.iin import iin_birth_date, is_valid_iin

__all__ = [
    "IIN_LINK_SCORE",
    "IIN_RECOGNIZER",
    "PREVIOUS_LABEL_RECOGNIZER",
    "link_birth_dates",
    "unlabelled_dates_warning",
]

IIN_LINK_SCORE = 0.6
IIN_RECOGNIZER = "iin-birth-date"
PREVIOUS_LABEL_RECOGNIZER = "dob-label-in-previous-paragraph"
SCORE_FACTOR = 0.95

LanguageAt = Callable[[str, int], Language]


def _iin_birth_dates(entities: list[DetectedEntity], today: dt.date) -> set[str]:
    keys: set[str] = set()
    for entity in entities:
        if entity.entity_type != KZ_IIN:
            continue
        digits = re.sub(r"\D", "", entity.original_text)
        digits = digits.zfill(12) if len(digits) == 11 else digits
        if is_valid_iin(digits, today):
            birth = iin_birth_date(digits)
            if birth is not None:
                keys.add(birth.isoformat())
    return keys


def link_birth_dates(
    entities: list[DetectedEntity],
    document: DocumentIR,
    language_at: LanguageAt,
    *,
    propagate: bool = True,
    today: Callable[[], dt.date] = dt.date.today,
) -> list[DetectedEntity]:
    """Return ``entities`` plus the dates of birth the rules add."""
    entities = entities + _labelled_by_previous_paragraph(entities, document, language_at, today)
    now = today()
    sources: dict[str, DetectedEntity] = {}
    if propagate:
        for entity in sorted(entities, key=lambda e: -e.score):
            if entity.entity_type != DATE_OF_BIRTH:
                continue
            if entity.detection_method is DetectionMethod.PROPAGATED:
                continue
            for key in sorted(date_keys(entity.original_text, today)):
                sources.setdefault(key, entity)
    from_iin = _iin_birth_dates(entities, now)
    if not sources and not from_iin:
        return entities

    covered: dict[str, list[tuple[int, int]]] = {}
    for entity in entities:
        covered.setdefault(entity.block_id, []).append((entity.start, entity.end))

    added: list[DetectedEntity] = []
    for block in document.blocks:
        dates: list[FoundDate] = [
            d
            for d in find_dates(block.text, today)
            if any(k in sources or k in from_iin for k in d.keys)
        ]
        for date in dates:
            spans = covered.setdefault(block.id, [])
            if any(date.start < e and s < date.end for s, e in spans):
                continue
            spans.append((date.start, date.end))
            source = next((sources[k] for k in sorted(date.keys) if k in sources), None)
            if source is not None:
                method, score = DetectionMethod.PROPAGATED, round(source.score * SCORE_FACTOR, 4)
                recognizer = f"propagated:{source.recognizer}"
            else:
                method, score, recognizer = DetectionMethod.CONTEXT, IIN_LINK_SCORE, IIN_RECOGNIZER
            added.append(
                DetectedEntity(
                    entity_type=DATE_OF_BIRTH,
                    original_text=block.text[date.start : date.end],
                    block_id=block.id,
                    start=date.start,
                    end=date.end,
                    score=score,
                    language=language_at(block.id, date.start),
                    location=document.location(block.id, date.start),
                    detection_method=method,
                    recognizer=recognizer,
                )
            )
    return entities + added


def _next_paragraph(previous: TextBlock, block: TextBlock) -> bool:
    """``block`` is the paragraph right after ``previous``, in the same part and cell."""
    a, b = previous.origin, block.origin
    return (
        previous.kind is block.kind
        and block.kind not in (BlockKind.METADATA, BlockKind.TIMESTAMP)
        and a.part is not None
        and a.part == b.part
        and a.paragraph is not None
        and b.paragraph == a.paragraph + 1
        and (a.table, a.row, a.column) == (b.table, b.row, b.column)
    )


def _labelled_by_previous_paragraph(
    entities: list[DetectedEntity],
    document: DocumentIR,
    language_at: LanguageAt,
    today: Callable[[], dt.date],
) -> list[DetectedEntity]:
    covered: dict[str, list[tuple[int, int]]] = {}
    for entity in entities:
        covered.setdefault(entity.block_id, []).append((entity.start, entity.end))
    recognizer = DateOfBirthRecognizer("ru", today=today)
    added: list[DetectedEntity] = []
    for previous, block in pairwise(document.blocks):
        if not _next_paragraph(previous, block) or not is_birth_label(previous.text):
            continue
        label = previous.text.strip()
        offset = len(label) + 1
        lead = len(block.text) - len(block.text.lstrip())
        found = [
            (c.start - offset, c.end - offset, c.score)
            for c in recognizer.find(label + "\n" + block.text)
            if c.start >= offset
        ]
        if not any(start == lead for start, _, _ in found):
            continue  # the label is for the start of the paragraph only
        spans = covered.setdefault(block.id, [])
        for start, end, score in found:
            if any(start < e and s < end for s, e in spans):
                continue
            spans.append((start, end))
            added.append(
                DetectedEntity(
                    entity_type=DATE_OF_BIRTH,
                    original_text=block.text[start:end],
                    block_id=block.id,
                    start=start,
                    end=end,
                    score=score,
                    language=language_at(block.id, start),
                    location=document.location(block.id, start),
                    detection_method=DetectionMethod.CONTEXT,
                    recognizer=PREVIOUS_LABEL_RECOGNIZER,
                )
            )
    return added


def unlabelled_dates_warning(
    entities: list[DetectedEntity],
    document: DocumentIR,
    today: Callable[[], dt.date] = dt.date.today,
) -> ProcessingWarning | None:
    """A warning with the number of dates no detection covers, if there are any.

    A date inside another detection (an address, an account line) goes with it."""
    marked: dict[str, list[tuple[int, int]]] = {}
    for entity in entities:
        marked.setdefault(entity.block_id, []).append((entity.start, entity.end))
    count = 0
    for block in document.blocks:
        if block.kind is BlockKind.TIMESTAMP:
            continue  # the file's own dates, not the content's
        spans = marked.get(block.id, [])
        dates = find_dates(block.text, today)
        found = [(d.start, d.end) for d in dates]
        found += [(m.start, m.end) for m in find_month_years(block.text, dates)]
        count += sum(1 for a, b in found if not any(a < e and s < b for s, e in spans))
    if not count:
        return None
    return ProcessingWarning(
        code="dates_without_birth_label",
        count=count,
        message=f"{count} date(s) have no birth label next to them and were not marked as "
        "dates of birth. If the document lists birth dates without a label (a column with "
        "no header, a date after a name), check those dates and mark them by hand.",
    )
