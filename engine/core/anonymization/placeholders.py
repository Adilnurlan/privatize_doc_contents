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

A person is one placeholder in all the forms of their name (:func:`_person_keys`):
``Сапаров Ержан``, ``Сапарову Ержану``, ``Сапаров Е.Б.``, ``Ержан Сапаровтың``. A name
is read by the rules of :mod:`engine.core.detection.person_names`:

* names with a surname and a first name are one person when nothing in them disagrees
  (case and Kazakh endings aside): ``Есенов`` and ``Есенова`` are two people;
* a surname with initials joins the one person it fits;
* a surname alone, a first name alone, or a first name with a patronymic joins a person
  only when exactly one person of the document fits.

A name whose reading is undecided joins no one: ``Иванова И.И.`` (a man in the
genitive, or a woman) next to ``Иванов Иван`` keeps its own placeholder. Two people under
one placeholder would change what the document says; a person under two only loses the
link between them, which the reviewer sees.

Names compare by their spelling skeleton (:func:`~engine.core.detection.person_names.skeleton`):
``Сәрсенбаев``, ``Сарсенбаев``, ``Särsenbaev`` and ``Sarsenbayev`` are one name.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Iterable, Mapping
from uuid import UUID

import phonenumbers
import regex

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
    PAYMENT_CARD,
    PERSON,
    PHONE_NUMBER,
    RU_BANK_ACCOUNT,
    RU_INN,
    RU_OGRN,
    RU_PASSPORT,
    RU_SNILS,
)
from engine.core.detection.models import DetectedEntity, ProcessingWarning
from engine.core.detection.person_names import (
    NameReading,
    compatible,
    readings,
    same_person,
    skeleton,
)
from engine.core.document_ir.models import DocumentIR
from engine.recognizers.common.address import address_key
from engine.recognizers.common.bic import normalize_bic
from engine.recognizers.common.dates import date_key, date_keys, month_year_key
from engine.recognizers.common.organization import organization_key
from engine.recognizers.common.payment_card import card_digits
from engine.recognizers.common.vehicle import VEHICLE_TYPES, vehicle_key
from engine.recognizers.kazakh.iban import compact_iban

__all__ = [
    "assign_placeholders",
    "fill_missing_placeholders",
    "normalization_key",
    "placeholder",
]

# Identifiers whose key is their digits.
_DIGIT_KEYED = frozenset({KZ_PASSPORT, RU_PASSPORT, RU_INN, RU_SNILS, RU_OGRN, RU_BANK_ACCOUNT})

# Between a phone number and its extension in a phone's key.
EXTENSION = ";ext="
_AFTER_HYPHEN = re.compile(r"(?<=[^\W_][-\u2010])[^\S\n]*\n\s*(?=[^\W_])")
_PLACEHOLDER = re.compile(r"\[([A-Z][A-Z0-9_]*)_(\d{3,})\]")


def placeholder(entity_type: str, number: int) -> str:
    return f"[{entity_type}_{number:03d}]"


def normalization_key(entity_type: str, text: str) -> str:
    value = unicodedata.normalize("NFKC", text).strip()
    # "Ромашка-\nТест": a line that ends in a hyphen.
    value = _AFTER_HYPHEN.sub("", value)
    if entity_type == EMAIL_ADDRESS:
        return re.sub(r"\s+", "", value).casefold()
    if entity_type == PHONE_NUMBER:
        # An extension is part of the number: "доб. 100" and "доб. 345" of one office
        # line reach two people. A number wrapped over a line is the same one.
        value = re.sub(r"\s+", " ", value)
        try:
            parsed = phonenumbers.parse(value, "KZ")
        except phonenumbers.NumberParseException:
            return re.sub(r"\D", "", value)
        key = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        return f"{key}{EXTENSION}{parsed.extension}" if parsed.extension else key
    if entity_type == PAYMENT_CARD:
        return card_digits(value)
    if entity_type == KZ_ID_CARD:
        # A spreadsheet number that lost its leading zero is the same card.
        return re.sub(r"\D", "", value).zfill(9)
    if entity_type in _DIGIT_KEYED:
        # "4506 123456" and "45 06 № 123456", "N12345678" and "N 12345678": one document.
        return re.sub(r"\D", "", value)
    if entity_type in VEHICLE_TYPES:
        # "123 ABC 02" in Latin letters and "123авс02" in Cyrillic ones: one plate.
        return vehicle_key(text) or value.casefold()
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
        return organization_key(re.sub(r"\s+", " ", value))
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


def _placeholder_keys(
    entities: Iterable[DetectedEntity], texts: Mapping[str, str]
) -> dict[UUID, tuple[str, str]]:
    """The key each entity's placeholder goes by, by entity id.

    An ambiguous date of birth ("03/04/2015") is the date it was linked with when
    exactly one of its readings is another date of birth of the document ("4 March
    2015"): they get one placeholder. When both readings are (two people's dates), it
    keeps its own first reading's.
    """
    entities = list(entities)
    keys = {e.id: (e.entity_type, normalization_key(e.entity_type, e.value)) for e in entities}
    births = [e for e in entities if e.entity_type == DATE_OF_BIRTH]
    plain = {keys[e.id][1] for e in births if len(date_keys(e.value)) < 2}
    for entity in births:
        present = date_keys(entity.value) & plain
        if len(date_keys(entity.value)) > 1 and len(present) == 1:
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
    keys.update(_person_keys((e for e in entities if e.entity_type == PERSON), texts))
    return keys


# A person's key: no normalized text starts with whitespace.
_PERSON_KEY = "\x1fperson:{}"


def _person_keys(
    entities: Iterable[DetectedEntity], texts: Mapping[str, str]
) -> dict[UUID, tuple[str, str]]:
    """Keys of the names that are one person in several forms, by entity id.

    ``entities`` come in document order, which decides ties; ``texts`` are the blocks'
    texts by id. Names with a surname and a first name come first: each is a new person,
    or the one person it could be. Then a surname with initials, then the rest
    (a surname, a first name, a first name with a patronymic), join the one person they
    could be. A name that could be two people, or whose readings disagree on the surname
    (``Иванова``: Иванов or Иванова), keeps the key of its text, unless it can be read as
    a first name and no one in the document has it as a surname (``Ержану``).
    """
    people: list[list[list[NameReading]]] = []  # a person: the readings of each name
    uncertain: set[int] = set()  # people of one undecided name with initials
    keys: dict[UUID, tuple[str, str]] = {}
    mentions = [(e, readings(e.value)) for e in entities]
    full = [(e, r) for e, r in mentions if r and all(x.surname and x.given for x in r)]
    # The most complete names first: "Иванов Иван" could be "Иванов Иван Петрович" or
    # "Иванов Иван Сергеевич", which are both known by then.
    full.sort(key=lambda item: -min(_parts(r) for r in item[1]))
    initials = [
        (e, r)
        for e, r in mentions
        if r and all(x.complete for x in r) and not all(x.given for x in r)
    ]
    rest = [(e, r) for e, r in mentions if r and not all(x.complete for x in r)]

    def could_be(found: list[NameReading], person: list[list[NameReading]]) -> bool:
        # Nothing in the name disagrees with any form of the person.
        return all(_agree(found, name) for name in person)

    def shares(found: list[NameReading], person: list[list[NameReading]]) -> bool:
        return any(same_person(a, b) for name in person for a in found for b in name)

    def join(entity: DetectedEntity, found: list[NameReading], number: int) -> None:
        people[number].append(found)
        keys[entity.id] = (PERSON, _PERSON_KEY.format(number))

    for entity, found in full:
        candidates = [n for n, person in enumerate(people) if could_be(found, person)]
        if not candidates:
            people.append([])
            join(entity, found, len(people) - 1)
        elif len(candidates) == 1 and shares(found, people[candidates[0]]):
            join(entity, found, candidates[0])
    alone: dict[frozenset[tuple[str | None, ...]], int] = {}
    for entity, found in initials:
        candidates = [
            n for n, person in enumerate(people) if n not in uncertain and could_be(found, person)
        ]
        # "Омарова А.А." (Омаров in the genitive, or Омарова) is decided by the document:
        # whichever of the two is there.
        if len(candidates) == 1 and shares(found, people[candidates[0]]):
            join(entity, found, candidates[0])
            continue
        # Its own person, shared with the same name in another case ("Иванов И.И.",
        # "Иванову И.И.").
        shape = frozenset(
            (
                *(skeleton(x) if x else None for x in (r.surname, r.given_initial)),
                skeleton(r.patronymic_initial) if r.patronymic_initial else None,
                r.sex,
            )
            for r in found
        )
        if shape not in alone:
            people.append([])
            alone[shape] = len(people) - 1
            if not _decided(found):
                uncertain.add(alone[shape])
        join(entity, found, alone[shape])
    surnames = {
        skeleton(r.surname) for person in people for name in person for r in name if r.surname
    }
    for entity, found in rest:
        if not _decided(found):
            found = _as_first_name(found, surnames)
        if not found or _in_longer_name(entity, texts):
            continue
        candidates = [n for n, person in enumerate(people) if could_be(found, person)]
        # Every part of the name is known of the person: "Виктор Романович" is not
        # "Виктор Васильев", whose patronymic is not known.
        if len(candidates) == 1 and _known(found, people[candidates[0]]):
            join(entity, found, candidates[0])
    return keys


# A capitalised word or an initial right after the name, or a surname and a comma right
# before it: "Emma" of "Emma S. Collins", "Andrew" of "Walker, Andrew".
_NAME_AFTER = regex.compile(r"\s+(?:\p{Lu}\.|\p{Lu}\p{Ll})")
_SURNAME_BEFORE = regex.compile(r"\p{Lu}\p{Ll}+,\s*$")


def _in_longer_name(entity: DetectedEntity, texts: Mapping[str, str]) -> bool:
    """The name is a piece of a longer name that was not found whole."""
    text = texts.get(entity.block_id, "")
    return bool(_NAME_AFTER.match(text, entity.end) or _SURNAME_BEFORE.search(text[: entity.start]))


def _known(found: list[NameReading], person: list[list[NameReading]]) -> bool:
    """Some reading of the name could be the person, and every part of it is known of
    the person: as some form of their name has it, or by its initial. Initials alone
    take two: "Михаил Сергеевич" is "Алексеев М.С.", "Михаил" alone is not."""
    forms = [r for name in person for r in name]

    def keys(values: Iterable[str | None]) -> set[str]:
        return {skeleton(v) for v in values if v is not None}

    surnames = keys(r.surname for r in forms)
    given = keys(r.given for r in forms)
    given_initials = keys(r.given_initial for r in forms)
    patronymics = keys(r.patronymic for r in forms)
    patronymic_initials = keys(r.patronymic_initial for r in forms)

    def known(r: NameReading) -> bool:
        exact = by_initial = 0
        for value, values, initial, initials in (
            (r.surname, surnames, None, set()),
            (r.given, given, r.given_initial, given_initials),
            (r.patronymic, patronymics, r.patronymic_initial, patronymic_initials),
        ):
            if value is None:
                continue
            if skeleton(value) in values:
                exact += 1
            elif initial is not None and skeleton(initial) in initials:
                by_initial += 1
            else:
                return False
        return exact >= 1 or by_initial >= 2

    return any(
        known(r) and all(any(compatible(r, x) for x in name) for name in person) for r in found
    )


def _decided(found: list[NameReading]) -> bool:
    """The readings agree on the surname, where they have one: "Иванова" does not
    (Иванов in the genitive, or Иванова)."""
    return len({skeleton(r.surname) for r in found if r.surname}) <= 1


def _as_first_name(found: list[NameReading], surnames: set[str]) -> list[NameReading]:
    """The readings of one word as a first name, when it is no surname the document has:
    "Ержану" could be the surname Ержан or Ержану, but next to "Сапаров Ержан" it is his
    first name. Empty if the word can only be a surname, or is one of the document's."""
    if any(r.surname and (r.given or skeleton(r.surname) in surnames) for r in found):
        return []
    return [r for r in found if r.surname is None and r.given is not None]


def _parts(reading: NameReading) -> int:
    return sum(x is not None for x in (reading.surname, reading.given, reading.patronymic))


def _agree(a: list[NameReading], b: list[NameReading]) -> bool:
    """Some reading of ``a`` and some of ``b`` disagree in nothing."""
    return any(compatible(x, y) for x in a for y in b)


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

    entities = sorted(entities, key=lambda e: (order[e.block_id], e.start))
    keys = _placeholder_keys(entities, {block.id: block.text for block in document.blocks})
    assigned: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}
    for entity in entities:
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
    order = {block.id: index for index, block in enumerate(document.blocks)}
    entities = sorted(entities, key=lambda e: (order[e.block_id], e.start))
    taken = _numbers_in_document(document)
    keys = _placeholder_keys(entities, {block.id: block.text for block in document.blocks})
    known: dict[tuple[str, str], str] = {}
    for entity in entities:
        found = _PLACEHOLDER.fullmatch(entity.suggested_replacement)
        if found:
            taken.setdefault(found.group(1), set()).add(int(found.group(2)))
            known.setdefault(keys[entity.id], entity.suggested_replacement)
    for entity in entities:
        if entity.suggested_replacement:
            continue
        key = keys[entity.id]
        if key not in known:
            used = taken.setdefault(entity.entity_type, set())
            number = max(used, default=0) + 1
            used.add(number)
            known[key] = placeholder(entity.entity_type, number)
        entity.suggested_replacement = known[key]
