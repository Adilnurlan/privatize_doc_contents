"""Consistent placeholders: the same value always gets the same ``[TYPE_NNN]``.

Two detections refer to the same value when their *normalization keys* are equal:

* e-mail: case-folded;
* phone: E.164 (``8 701 123 45 67`` and ``+7 (701) 123-45-67`` are the same number);
* IIN, BIN: digits, an 11-digit spreadsheet number with its leading zero put back;
* card number: digits, also of a number written in E-notation;
* IBAN: no whitespace, upper case;
* BIC: upper case, ``XXX`` (head office) branch dropped;
* date of birth: the calendar date (``12.08.1992`` and ``12 августа 1992`` are one
  value); a year alone, its four digits;
* IP: canonical compressed form;
* address: its parts, marker words in one spelling, house markers left out
  (``г. Алматы, ул. Абая, д. 10`` and ``г. Алматы, улица Абая, 10`` are one address);
* organization: the family of its legal form and its name (``ТОО «Альфа»`` and ``«Альфа»
  ЖШС`` are one); the name alone, found elsewhere, is the one organization of that
  name, when there is exactly one;
* names and anything else: NFKC, case-folded, ``ё`` -> ``е``, whitespace and initials
  spacing collapsed.

Known limitation: inflected forms (``Иванов`` / ``Иванову``) and partial names
(``John Smith`` / ``Smith``) get different placeholders.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Iterable
from uuid import UUID

import phonenumbers

from engine.core.detection.entity_types import (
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
)
from engine.core.detection.models import DetectedEntity, ProcessingWarning
from engine.core.document_ir.models import DocumentIR
from engine.recognizers.common.address import address_key
from engine.recognizers.common.bic import normalize_bic
from engine.recognizers.common.dates import date_key, date_keys, month_year_key
from engine.recognizers.common.organization import organization_key
from engine.recognizers.common.payment_card import card_digits
from engine.recognizers.kazakh.iban import compact_iban

__all__ = [
    "assign_placeholders",
    "fill_missing_placeholders",
    "normalization_key",
    "placeholder",
]

# Between a phone number and its extension in a phone's key.
EXTENSION = ";ext="
_PLACEHOLDER = re.compile(r"\[([A-Z][A-Z0-9_]*)_(\d{3,})\]")


def placeholder(entity_type: str, number: int) -> str:
    return f"[{entity_type}_{number:03d}]"


def normalization_key(entity_type: str, text: str) -> str:
    value = unicodedata.normalize("NFKC", text).strip()
    if entity_type == EMAIL_ADDRESS:
        return value.casefold()
    if entity_type == PHONE_NUMBER:
        # An extension is part of the number: "доб. 100" and "доб. 345" of one office
        # line reach two people.
        try:
            parsed = phonenumbers.parse(value, "KZ")
        except phonenumbers.NumberParseException:
            return re.sub(r"\D", "", value)
        key = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        return f"{key}{EXTENSION}{parsed.extension}" if parsed.extension else key
    if entity_type == PAYMENT_CARD:
        return card_digits(value)
    if entity_type in (KZ_IIN, KZ_BIN):
        digits = re.sub(r"\D", "", value)
        # A spreadsheet number that lost its leading zero is the same identifier.
        return digits.zfill(12) if len(digits) == 11 else digits
    if entity_type == KZ_IBAN:
        return compact_iban(value)
    if entity_type == BIC:
        return normalize_bic(value)
    if entity_type == DATE_OF_BIRTH:
        # "12.08.1992" and "12 августа 1992" are one date, "март 1998" and "March 1998"
        # one month; a year alone is its digits.
        date_value = date_key(value) or month_year_key(value)
        if date_value is not None:
            return date_value
        if re.fullmatch(r"\d{4}", value):
            return value
    if entity_type == ADDRESS:
        return address_key(value)
    if entity_type == ORGANIZATION:
        return organization_key(value)
    if entity_type == IP_ADDRESS:
        try:
            return ipaddress.ip_address(value.split("%")[0]).compressed
        except ValueError:
            return value.casefold()
    value = value.casefold().replace("ё", "е")
    value = re.sub(r"\s*\.\s*", ". ", value)
    return re.sub(r"\s+", " ", value).strip()


def _numbers_in_document(document: DocumentIR) -> dict[str, set[int]]:
    """Placeholder numbers that already occur literally in the document, by type."""
    taken: dict[str, set[int]] = {}
    for block in document.blocks:
        for match in _PLACEHOLDER.finditer(block.text):
            taken.setdefault(match.group(1), set()).add(int(match.group(2)))
    return taken


def _placeholder_keys(entities: Iterable[DetectedEntity]) -> dict[UUID, tuple[str, str]]:
    """The key each entity's placeholder goes by, by entity id.

    An ambiguous date of birth ("03/04/2015") is the date it was linked with when
    exactly one of its readings is another date of birth of the document ("4 March
    2015"): they get one placeholder. When both readings are (two people's dates), it
    keeps its own first reading's.
    """
    entities = list(entities)
    keys = {
        e.id: (e.entity_type, normalization_key(e.entity_type, e.original_text)) for e in entities
    }
    births = [e for e in entities if e.entity_type == DATE_OF_BIRTH]
    plain = {keys[e.id][1] for e in births if len(date_keys(e.original_text)) < 2}
    for entity in births:
        present = date_keys(entity.original_text) & plain
        if len(date_keys(entity.original_text)) > 1 and len(present) == 1:
            keys[entity.id] = (DATE_OF_BIRTH, next(iter(present)))
    # "Альфа" alone is "ТОО «Альфа»" when that is the one organization of that name.
    full: dict[str, set[str]] = {}
    for entity_type, key in keys.values():
        if entity_type == ORGANIZATION and not key.startswith("|"):
            full.setdefault(key.partition("|")[2], set()).add(key)
    for entity in entities:
        entity_type, key = keys[entity.id]
        if entity_type == ORGANIZATION and key.startswith("|"):
            named = full.get(key[1:], set())
            if len(named) == 1:
                keys[entity.id] = (ORGANIZATION, next(iter(named)))
    return keys


def assign_placeholders(
    entities: Iterable[DetectedEntity], document: DocumentIR
) -> list[ProcessingWarning]:
    """Set ``suggested_replacement`` on every entity, numbering by first appearance.

    Numbers that already occur literally in the document (``[PERSON_001]`` typed by
    someone) are skipped, so a replacement can never be confused with original text.
    """
    order = {block.id: index for index, block in enumerate(document.blocks)}
    taken = _numbers_in_document(document)

    warnings: list[ProcessingWarning] = []
    if taken:
        warnings.append(
            ProcessingWarning(
                code="placeholder_collision",
                message="The document already contains placeholder-like text; "
                "those numbers are skipped.",
            )
        )

    entities = list(entities)
    keys = _placeholder_keys(entities)
    assigned: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}
    for entity in sorted(entities, key=lambda e: (order[e.block_id], e.start)):
        key = keys[entity.id]
        if key not in assigned:
            number = counters.get(entity.entity_type, 0) + 1
            while number in taken.get(entity.entity_type, set()):
                number += 1
            counters[entity.entity_type] = number
            assigned[key] = placeholder(entity.entity_type, number)
        entity.suggested_replacement = assigned[key]
    return warnings


def fill_missing_placeholders(entities: Iterable[DetectedEntity], document: DocumentIR) -> None:
    """Give a placeholder to entities that have none (added by hand during review).

    A value already seen gets its existing placeholder; a new value gets the next free
    number of its type. Placeholders already assigned are never renumbered, because the
    reviewer has seen them.
    """
    entities = list(entities)
    order = {block.id: index for index, block in enumerate(document.blocks)}
    taken = _numbers_in_document(document)
    keys = _placeholder_keys(entities)
    known: dict[tuple[str, str], str] = {}
    for entity in entities:
        found = _PLACEHOLDER.fullmatch(entity.suggested_replacement)
        if found:
            taken.setdefault(found.group(1), set()).add(int(found.group(2)))
            known.setdefault(keys[entity.id], entity.suggested_replacement)
    for entity in sorted(entities, key=lambda e: (order[e.block_id], e.start)):
        if entity.suggested_replacement:
            continue
        key = keys[entity.id]
        if key not in known:
            used = taken.setdefault(entity.entity_type, set())
            number = max(used, default=0) + 1
            used.add(number)
            known[key] = placeholder(entity.entity_type, number)
        entity.suggested_replacement = known[key]
