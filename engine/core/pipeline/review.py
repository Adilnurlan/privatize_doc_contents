"""Human verification (Layer 4): change review states and add missed values.

These functions are what any front end calls: the CLI now, the desktop app later.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

import regex

from engine.core.anonymization.placeholders import fill_missing_placeholders, normalization_key
from engine.core.detection.conflicts import resolve_conflicts
from engine.core.detection.entity_types import (
    ADDRESS,
    BIC,
    DATE_OF_BIRTH,
    EMAIL_ADDRESS,
    IP_ADDRESS,
    KZ_BIN,
    KZ_IBAN,
    KZ_ID_CARD,
    KZ_IIN,
    KZ_PASSPORT,
    ORGANIZATION,
    OTHER,
    PAYMENT_CARD,
    PHONE_NUMBER,
    RU_BANK_ACCOUNT,
    RU_INN,
    RU_OGRN,
    RU_PASSPORT,
    RU_SNILS,
)
from engine.core.detection.models import (
    AnalysisResult,
    DetectedEntity,
    DetectionMethod,
    ReviewStatus,
)
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.text_search import NOT_AFTER_WORD, NOT_BEFORE_WORD, BlockIndex, is_broken
from engine.recognizers.common.dates import date_keys, find_dates
from engine.recognizers.common.organization import same_organization
from engine.recognizers.common.vehicle import VEHICLE_TYPES, code_keys, fold_code

__all__ = [
    "add_manual_entity",
    "occurrences",
    "same_value",
    "set_status",
    "set_status_everywhere",
    "set_status_where",
]


def _find(analysis: AnalysisResult, entity_id: UUID) -> DetectedEntity:
    for entity in analysis.entities:
        if entity.id == entity_id:
            return entity
    raise KeyError(str(entity_id))


def set_status(
    analysis: AnalysisResult,
    entity_id: UUID,
    status: ReviewStatus,
    replacement: str | None = None,
) -> None:
    entity = _find(analysis, entity_id)
    entity.status = status
    if replacement is not None:
        entity.replacement_override = replacement or None


def same_value(a: str, b: str) -> bool:
    """Two occurrences of one value: equal up to whitespace (a PDF line may wrap)."""
    return a.split() == b.split()


# Types whose values are compared by their normalized form, as their placeholders are:
# "12.08.1992" and "12 августа 1992", "+7 701 123 4567" and "87011234567" are one value.
_KEYED_TYPES = frozenset(
    {
        ADDRESS,
        BIC,
        DATE_OF_BIRTH,
        EMAIL_ADDRESS,
        IP_ADDRESS,
        KZ_BIN,
        KZ_IBAN,
        KZ_IIN,
        ORGANIZATION,
        PAYMENT_CARD,
        PHONE_NUMBER,
        KZ_ID_CARD,
        KZ_PASSPORT,
        RU_BANK_ACCOUNT,
        RU_INN,
        RU_OGRN,
        RU_PASSPORT,
        RU_SNILS,
        *VEHICLE_TYPES,
    }
)


def _same_entity_value(entity_type: str, a: str, b: str) -> bool:
    if same_value(a, b):
        return True
    if entity_type == ORGANIZATION:
        # "ТОО «Альфа»" and "Альфа" found elsewhere; not "АО «Альфа»".
        return same_organization(
            normalization_key(ORGANIZATION, a), normalization_key(ORGANIZATION, b)
        )
    return entity_type in _KEYED_TYPES and normalization_key(entity_type, a) == normalization_key(
        entity_type, b
    )


def set_status_where(
    analysis: AnalysisResult,
    status: ReviewStatus,
    *,
    entity_type: str | None = None,
    text: str | None = None,
    only_pending: bool = True,
) -> int:
    """Bulk change, e.g. approve every pending KZ_IIN, or reject every occurrence of
    "React". Returns how many changed."""
    changed = 0
    for entity in analysis.entities:
        if entity_type and entity.entity_type != entity_type:
            continue
        if text is not None and not _same_entity_value(entity.entity_type, entity.value, text):
            continue
        if only_pending and entity.status is not ReviewStatus.PENDING:
            continue
        entity.status = status
        changed += 1
    return changed


def occurrences(analysis: AnalysisResult, entity_id: UUID) -> list[DetectedEntity]:
    """The entity and every other pending detection of the same value and type."""
    entity = _find(analysis, entity_id)
    return [
        other
        for other in analysis.entities
        if other.id == entity.id
        or (
            other.status is ReviewStatus.PENDING
            and other.entity_type == entity.entity_type
            and _same_entity_value(entity.entity_type, other.value, entity.value)
        )
    ]


def set_status_everywhere(
    analysis: AnalysisResult,
    entity_id: UUID,
    status: ReviewStatus,
    replacement: str | None = None,
) -> int:
    """Decide one value once: the entity and every pending occurrence of the same value
    and type get the same status (and replacement). Returns how many were decided."""
    chosen = occurrences(analysis, entity_id)
    for entity in chosen:
        set_status(analysis, entity.id, status, replacement)
    return len(chosen)


def add_manual_entity(
    document: DocumentIR,
    analysis: AnalysisResult,
    value: str,
    entity_type: str,
    language: Language = Language.UNKNOWN,
) -> int:
    """Mark every occurrence of ``value`` (at word boundaries, whatever the whitespace
    between its words) as approved: a line of a PDF may break inside a name, or inside a
    word after a hyphen, and a name on
    two lines of a title page may be two blocks (a piece is marked in each).

    A date of birth is also marked wherever the same date is written another way: a
    spreadsheet shows "13.03.1998" for a date cell the document holds as "1998-03-13". So
    is a vehicle's number: "123авс02" for "123 ABC 02".
    Occurrences overlapping an existing detection replace it: a person's explicit choice
    wins over automatic detection. OTHER, any text at all (a whole clause, say), leaves
    the detections inside it alone: whoever keeps the text after all does not let the
    names in it through. It is looked for whatever its case ("Срок", "срок"), as the
    export's verification will. Returns the number of occurrences added.
    """
    value = value.strip()
    if not value:
        raise ValueError("empty value")
    analysis.check_against(document)
    words = r"\s+".join(regex.escape(word) for word in value.split())
    if entity_type == OTHER:
        # A sentence may stand right against the next one: "договора.Стороны".
        before = NOT_AFTER_WORD if value[0].isalnum() else ""
        after = NOT_BEFORE_WORD if value[-1].isalnum() else ""
        pattern = regex.compile(f"{before}{words}{after}", regex.IGNORECASE)
    else:
        pattern = regex.compile(rf"{NOT_AFTER_WORD}{words}{NOT_BEFORE_WORD}")
    readings = date_keys(value) if entity_type == DATE_OF_BIRTH else frozenset()
    added: list[DetectedEntity] = []
    over_blocks: dict[str, list[tuple[int, int]]] = {}
    rewritten: dict[str, list[tuple[int, int]]] = {}
    index = BlockIndex([block.text for block in document.blocks], document.follows())
    if entity_type == OTHER:
        for pieces in index.find_respaced(value, ignore_case=True):
            if len(pieces) == 1:
                [(number, start, end)] = pieces
                rewritten.setdefault(document.blocks[number].id, []).append((start, end))
    else:
        places = list(index.find_respaced(value))
        if entity_type in VEHICLE_TYPES:
            places += [pieces for _, pieces in index.find_codes(code_keys([value]), fold_code)]
        for pieces in places:
            found = over_blocks if len(pieces) > 1 else rewritten
            for number, start, end in pieces:
                found.setdefault(document.blocks[number].id, []).append((start, end))
    for block in document.blocks:
        spans = [m.span() for m in pattern.finditer(block.text)]
        if readings:
            spans.extend(
                (d.start, d.end)
                for d in find_dates(block.text)
                if not readings.isdisjoint(d.keys)
                and not any(d.start < e and s < d.end for s, e in spans)
            )
        pieces_here = over_blocks.get(block.id, [])
        for start, end in sorted({*spans, *pieces_here, *rewritten.get(block.id, [])}):
            added.append(
                DetectedEntity(
                    entity_type=entity_type,
                    original_text=block.text[start:end],
                    block_id=block.id,
                    start=start,
                    end=end,
                    score=1.0,
                    language=language,
                    location=document.location(block.id, start),
                    detection_method=DetectionMethod.MANUAL,
                    recognizer="manual",
                    status=ReviewStatus.APPROVED,
                    whole_text=value
                    if (start, end) in pieces_here or is_broken(block.text[start:end])
                    else None,
                )
            )
    if not added:
        return 0
    other = [e for e in analysis.entities if e.entity_type == OTHER]
    values = [e for e in analysis.entities if e.entity_type != OTHER]
    if entity_type == OTHER:
        # A text kept earlier does not come back whole because a part of it is hidden.
        other = [e for e in other if not (_is_rejected(e) and _overlaps_partly(e, added))]
        other = resolve_conflicts([*other, *added], document)
        _approve_merged_manual(other, added)
    else:
        values = resolve_conflicts([*values, *added], document)
        _approve_merged_manual(values, added)
    entities = [*values, *other]
    fill_missing_placeholders(entities, document)
    order = {block.id: index for index, block in enumerate(document.blocks)}
    entities.sort(key=lambda e: (order[e.block_id], e.start))
    analysis.entities = entities
    return len(added)


def _is_rejected(entity: DetectedEntity) -> bool:
    return entity.status is ReviewStatus.REJECTED


def _overlaps_partly(entity: DetectedEntity, added: Iterable[DetectedEntity]) -> bool:
    return any(
        a.block_id == entity.block_id
        and a.start < entity.end
        and entity.start < a.end
        and (a.start, a.end) != (entity.start, entity.end)
        for a in added
    )


def _approve_merged_manual(
    entities: Iterable[DetectedEntity], added: Iterable[DetectedEntity]
) -> None:
    # A manual span merged with another keeps the decision just made; values marked by
    # hand elsewhere keep theirs.
    spans: dict[str, list[tuple[int, int]]] = {}
    for entity in added:
        spans.setdefault(entity.block_id, []).append((entity.start, entity.end))
    for entity in entities:
        if entity.detection_method is DetectionMethod.MANUAL and any(
            start < entity.end and entity.start < end
            for start, end in spans.get(entity.block_id, ())
        ):
            entity.status = ReviewStatus.APPROVED
