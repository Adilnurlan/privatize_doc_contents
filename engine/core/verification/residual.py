"""Check the anonymized output before it is handed out.

1. **Residuals.** No replaced value may still occur in the output: neither verbatim
   (case-insensitive, at word boundaries), nor, where the source had it so
   (``respaced``), with other spaces between its words, or a line break or the end of a
   block where the output has lines (``lines``), nor, for
   phone numbers, IINs, BINs and card numbers, as the same digit sequence written
   differently, also over a line break and with other numbers right before or after it
   (the next cell of a table), nor, for IBANs, with
   different spacing, nor, for the numbers of a vehicle, with other spaces or in
   look-alike letters, nor, for dates of birth, as the same calendar date written another
   way (either reading of "05/06/1979"; a spreadsheet formula's ``DATE(1979,6,5)``). A
   date of birth that is a year alone, or a month and a year, is checked by the fresh
   scan only: "1998" elsewhere in the output is not that person's birth year. Values the
   reviewer explicitly rejected somewhere in the document are allowed to remain; they
   are counted separately. So is a replaced value found only inside kept ones (a phone
   line inside a kept number with its extension, an ambiguous date through a reading of
   a kept date): every copy of it, in each way it is compared, must lie within a kept
   value of the same type, found at word boundaries and also when split over two XML
   text nodes (``"\n"`` between runs); one copy outside them is a residual.
2. **Fresh scan.** The deterministic recognizers for the selected entity types run again on
   the output. Identifiers they find that the reviewer did not reject were never reviewed;
   one within a kept value of its own type is that kept value.
   A date of birth is found by its label, and an output can put a label next to a date
   the analysis saw without one: a removed value leaves "Дата рождения:" at the end of a
   PDF line, a CSV header ends the line before the first record, the shared strings of a
   workbook put a header before a cell's text. So a date the source document already had
   (``known_dates``) is not a new finding there: the analysis looked at it and counted it
   among the dates without a birth label. A replaced date of birth is never such a date.
   Inside a block, a replacement can bring a label closer to a date ("Дата рождения
   [ФИО]: 13.03.1998" from a long name): the changed blocks, with the plan applied
   (``rescans``), are read again for dates of birth, a replaced date of birth standing
   as a redaction mark (its label went with it).

Verification fails on any residual and on any unreviewed identifier: the output is not
written. The report contains counts only, never values.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Iterable, Sequence

import regex

from engine.core.anonymization.models import VerificationReport
from engine.core.anonymization.placeholders import EXTENSION, normalization_key
from engine.core.detection.entity_types import (
    DATE_OF_BIRTH,
    EMAIL_ADDRESS,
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
from engine.core.detection.models import DetectedEntity
from engine.core.text_search import (
    NOT_AFTER_WORD,
    NOT_BEFORE_WORD,
    Respaced,
    WordIndex,
    find_codes,
)
from engine.recognizers.base import DeterministicRecognizer
from engine.recognizers.common.address import AddressRecognizer
from engine.recognizers.common.bic import BicRecognizer
from engine.recognizers.common.date_of_birth import DateOfBirthRecognizer
from engine.recognizers.common.dates import (
    date_keys,
    find_dates,
    find_month_years,
    month_year_key,
)
from engine.recognizers.common.email import EmailRecognizer
from engine.recognizers.common.ip_address import IpRecognizer
from engine.recognizers.common.organization import OrganizationRecognizer
from engine.recognizers.common.payment_card import PaymentCardRecognizer
from engine.recognizers.common.phone import PhoneRecognizer
from engine.recognizers.common.vehicle import (
    VEHICLE_TYPES,
    VehicleCertificateRecognizer,
    VehiclePlateRecognizer,
    VinRecognizer,
    code_keys,
    fold_code,
)
from engine.recognizers.kazakh.bin import KzBinRecognizer
from engine.recognizers.kazakh.iban import KzIbanRecognizer, compact_iban
from engine.recognizers.kazakh.id_documents import KzIdCardRecognizer, KzPassportRecognizer
from engine.recognizers.kazakh.iin import KzIinRecognizer
from engine.recognizers.russian.bank_account import RuBankAccountRecognizer
from engine.recognizers.russian.inn import RuInnRecognizer
from engine.recognizers.russian.ogrn import RuOgrnRecognizer
from engine.recognizers.russian.passport import RuPassportRecognizer
from engine.recognizers.russian.snils import RuSnilsRecognizer

__all__ = ["default_scanners", "document_dates", "verify_output"]

_DIGIT_RUN = regex.compile(r"\+?\d[\d\s().\-]{5,}\d")
_DIGIT_GROUP = regex.compile(r"\d+")
# No identifier has more digits (a Russian bank account).
_MOST_DIGITS = 20
# Numbers are compared in full only when their last digits agree: a country or trunk
# prefix stands at the beginning.
_LAST_DIGITS = 7
_DIGIT_TYPES = {
    PHONE_NUMBER,
    KZ_IIN,
    KZ_BIN,
    PAYMENT_CARD,
    KZ_ID_CARD,
    KZ_PASSPORT,
    RU_PASSPORT,
    RU_INN,
    RU_SNILS,
    RU_OGRN,
    RU_BANK_ACCOUNT,
}


def default_scanners(
    entity_types: Iterable[str], phone_regions: Sequence[str] | None = None
) -> list[DeterministicRecognizer]:
    wanted = set(entity_types)
    phone = PhoneRecognizer("ru", regions=phone_regions) if phone_regions else PhoneRecognizer("ru")
    scanners: list[DeterministicRecognizer] = [
        KzIinRecognizer("ru"),
        EmailRecognizer("ru"),
        phone,
        IpRecognizer("ru"),
        KzBinRecognizer("ru"),
        KzIbanRecognizer("ru"),
        PaymentCardRecognizer("ru"),
        BicRecognizer("ru"),
        DateOfBirthRecognizer("ru"),
        # The output joins text nodes and lines: only an address that needs no label,
        # within one line, is an address there.
        AddressRecognizer("ru", structured_only=True, within_lines=True),
        OrganizationRecognizer("ru", quoted_only=True),
        KzIdCardRecognizer("ru", structured_only=True),
        KzPassportRecognizer("ru"),
        RuPassportRecognizer("ru"),
        RuInnRecognizer("ru"),
        RuSnilsRecognizer("ru"),
        RuOgrnRecognizer("ru"),
        RuBankAccountRecognizer("ru"),
        # "Автомобиль" on a line, or any code after "Госномер", says less in an output,
        # whose lines are not those of the source.
        VehiclePlateRecognizer("ru", structured_only=True),
        VinRecognizer("ru", structured_only=True),
        VehicleCertificateRecognizer("ru", structured_only=True),
    ]
    return [s for s in scanners if s.ENTITY in wanted]


# Matched case-sensitively: the approved surname "Ли" must not match the Russian particle
# "ли", an organization "Альфа" not "альфа-версия". Everything else (e-mail, codes) is
# matched whatever its case.
_CASED = (PERSON, ORGANIZATION)


# A date in a spreadsheet formula, as the XML holds it: "DATE(1998,3,13)".
_DATE_CALL = regex.compile(
    r"(?<![\w.])DATE\s*\(\s*(\d{4})\s*[,;]\s*(\d{1,2})\s*[,;]\s*(\d{1,2})\s*\)", regex.I
)
_YEAR = regex.compile(r"(?<!\d)\d{4}(?!\d)")


def _scan_keys(value: str) -> frozenset[str]:
    """What a date of birth the fresh scan found is: its readings, month or year."""
    readings = date_keys(value)
    if readings:
        return readings
    month = month_year_key(value)
    if month is not None:
        return frozenset({month})
    return frozenset(m.group() for m in _YEAR.finditer(value))


def document_dates(texts: Iterable[str]) -> frozenset[str]:
    """Every date, month and year in ``texts``, as :func:`verify_output` takes them in
    ``known_dates``."""
    keys: set[str] = set()
    for text in texts:
        dates = find_dates(text)
        keys.update(k for d in dates for k in d.keys)
        keys.update(m.key for m in find_month_years(text, dates))
        keys.update(m.group() for m in _YEAR.finditer(text))
    return frozenset(keys)


Span = tuple[int, int]


def _digit_spans(text: str, entity_type: str) -> dict[str, list[Span]]:
    spans: dict[str, list[Span]] = {}
    for m in _DIGIT_RUN.finditer(text):
        spans.setdefault(normalization_key(entity_type, m.group()), []).append(m.span())
    return spans


def _last_digits(value: str) -> str:
    return regex.sub(r"\D", "", value)[-_LAST_DIGITS:]


def _numbers_ending(text: str, endings: frozenset[str]) -> dict[str, list[Span]]:
    """Where whole groups of digits next to each other end like one of ``endings``, by
    that ending. A run of digits may be several numbers ("+7 701 123 45\\n67\\n450000"
    is a phone number and an amount), so every sequence of groups in it is a candidate."""
    found: dict[str, list[Span]] = {}
    if not endings:
        return found
    for run in _DIGIT_RUN.finditer(text):
        groups = [m.span() for m in _DIGIT_GROUP.finditer(text, *run.span())]
        for first, (start, _) in enumerate(groups):
            if start > run.start() and text[start - 1] == "+":
                start -= 1
            digits = ""
            for group_start, end in groups[first:]:
                digits += text[group_start:end]
                if len(digits) > _MOST_DIGITS:
                    break
                ending = digits[-_LAST_DIGITS:]
                if ending in endings:
                    found.setdefault(ending, []).append((start, end))
    return found


def _date_spans(text: str) -> dict[str, list[Span]]:
    """The calendar dates of a text by key (every reading), a formula's DATE(y,m,d) too."""
    spans: dict[str, list[Span]] = {}
    for date in find_dates(text):
        for key in date.keys:
            spans.setdefault(key, []).append((date.start, date.end))
    for m in _DATE_CALL.finditer(text):
        year, month, day = (int(g) for g in m.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            spans.setdefault(f"{year:04d}-{month:02d}-{day:02d}", []).append(m.span())
    return spans


_IBAN_PIECE = regex.compile(r"[^\s-]+")


def _compact_positions(text: str) -> tuple[str, list[int]]:
    """The text as :func:`compact_iban` writes it, and where each character came from."""
    pieces: list[str] = []
    positions: list[int] = []
    for m in _IBAN_PIECE.finditer(text):
        piece = compact_iban(m.group())
        if len(piece) == len(m.group()):
            pieces.append(piece)
            positions.extend(range(m.start(), m.end()))
            continue
        for offset, char in enumerate(m.group()):  # upper case made it longer ("ß")
            compact = compact_iban(char)
            pieces.append(compact)
            positions.extend([m.start() + offset] * len(compact))
    return "".join(pieces), positions


def _value_pattern(value: str) -> str:
    """A value as a pattern that also matches it split over XML text nodes, which the
    XML surfaces join with line breaks (a Word run, a rich-text run)."""
    parts: list[str] = []
    for piece in regex.split(r"(\s+)", value):
        if piece.isspace():
            parts.append(r"\s+")
        elif piece:
            parts.append(r"\n?".join(regex.escape(char) for char in piece))
    return "".join(parts)


def _kept_spans(text: str, rejected: Sequence[DetectedEntity]) -> dict[str, list[Span]]:
    """Where the values the reviewer kept are, by type, merged: at word boundaries, names
    case-sensitively, as :meth:`_Surface.hits` matches them."""
    values: dict[str, set[str]] = {}
    for entity in rejected:
        value = entity.value.strip()
        if value:
            values.setdefault(entity.entity_type, set()).add(value)
    kept: dict[str, list[Span]] = {}
    for entity_type, texts in values.items():
        alternatives = "|".join(_value_pattern(v) for v in sorted(texts, key=len, reverse=True))
        pattern = regex.compile(
            rf"{NOT_AFTER_WORD}(?:{alternatives}){NOT_BEFORE_WORD}",
            0 if entity_type in _CASED else regex.I,
        )
        spans = sorted(m.span() for m in pattern.finditer(text, overlapped=True))
        merged: list[Span] = []
        for start, end in spans:
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        kept[entity_type] = merged
    return kept


class _Surface:
    """The output as the residual check reads it, with what it computes once."""

    def __init__(
        self,
        text: str,
        rejected: Sequence[DetectedEntity],
        endings: frozenset[str],
        lines: bool,
        respaced: Collection[str] | None,
        codes: frozenset[str],
    ) -> None:
        """``endings``: the last digits of the replaced numbers; ``codes``: the keys of
        the replaced numbers of vehicles."""
        self.text = text
        self._lines = lines
        # The next block's text goes on on the next line, at the same place in the text.
        self._respaced = Respaced(text.replace("\n\n", " \n"), lines=lines)
        self._respaced_values = respaced
        self._numbers = _numbers_ending(text, endings)
        self._codes: dict[str, list[Span]] = {}
        for key, start, end in find_codes(text, codes, fold_code):
            self._codes.setdefault(key, []).append((start, end))
        self.index = WordIndex(text)
        self._kept = _kept_spans(text, rejected)
        self._kept_starts = {t: [s for s, _ in spans] for t, spans in self._kept.items()}
        self._digits: dict[str, dict[str, list[Span]]] = {}
        self._compact: tuple[str, list[int]] | None = None
        self._dates: dict[str, list[Span]] | None = None

    def inside_kept(self, entity_type: str, span: Span) -> bool:
        """Whether ``span`` lies inside a value of this type the reviewer kept."""
        starts = self._kept_starts.get(entity_type)
        if not starts:
            return False
        index = bisect_right(starts, span[0]) - 1
        return index >= 0 and self._kept[entity_type][index][1] >= span[1]

    def hits(self, entity: DetectedEntity, key: str) -> list[Span]:
        """Every place a replaced value still is: as text, as the same digits, IBAN or
        calendar date written another way."""
        value, entity_type = entity.value.strip(), entity.entity_type
        if entity_type == DATE_OF_BIRTH:
            return self._date_hits(value)
        spans = list(self.index.find(value, ignore_case=entity_type not in _CASED))
        if entity_type == EMAIL_ADDRESS:
            if self._lines:
                spans += self._respaced.find_token("".join(value.split()))
        elif self._respaced_values is None or value in self._respaced_values:
            spans += self._respaced.find(value, ignore_case=entity_type not in _CASED)
        # A digit run has no extension: a phone with one is matched as text and rescanned.
        if entity_type in _DIGIT_TYPES and EXTENSION not in key:
            if entity_type not in self._digits:
                self._digits[entity_type] = _digit_spans(self.text, entity_type)
            spans += self._digits[entity_type].get(key, [])
            spans += [
                (start, end)
                for start, end in self._numbers.get(_last_digits(key), [])
                if normalization_key(entity_type, self.text[start:end]) == key
            ]
        if entity_type in VEHICLE_TYPES:
            spans += self._codes.get(key, [])
        if entity_type == KZ_IBAN and len(key) >= 8:
            if self._compact is None:
                self._compact = _compact_positions(self.text)
            compact, positions = self._compact
            start = compact.find(key)
            while start >= 0:
                spans.append((positions[start], positions[start + len(key) - 1] + 1))
                start = compact.find(key, start + 1)
        return spans

    def _date_hits(self, value: str) -> list[Span]:
        readings = date_keys(value)
        if not readings:
            # A year, or a month and a year, is left to the fresh scan; anything else is
            # matched as text.
            if regex.fullmatch(r"\d{4}", value) or month_year_key(value) is not None:
                return []
            return list(self.index.find(value, ignore_case=True))
        spans = list(self.index.find(value, ignore_case=True))
        if self._dates is None:
            self._dates = _date_spans(self.text)
        for reading in readings:
            spans += self._dates.get(reading, [])
        return spans


def verify_output(
    output: str,
    replaced: Sequence[DetectedEntity],
    rejected: Sequence[DetectedEntity],
    scanners: Iterable[DeterministicRecognizer],
    known_dates: frozenset[str] = frozenset(),
    rescans: Sequence[str] = (),
    *,
    lines: bool = False,
    respaced: Collection[str] | None = None,
) -> VerificationReport:
    rejected_keys = {(e.entity_type, normalization_key(e.entity_type, e.value)) for e in rejected}
    rejected_texts = {e.value.casefold() for e in rejected}

    residual: set[tuple[str, str]] = set()  # type and key: a value in two spellings is one
    kept: set[tuple[str, str]] = set()
    endings = frozenset(
        _last_digits(normalization_key(e.entity_type, e.value))
        for e in replaced
        if e.entity_type in _DIGIT_TYPES
    )
    codes = code_keys(e.value for e in replaced if e.entity_type in VEHICLE_TYPES)
    surface = _Surface(output, rejected, endings, lines, respaced, codes)
    seen: set[tuple[str, ...]] = set()
    for entity in replaced:
        key = (entity.entity_type, normalization_key(entity.entity_type, entity.value))
        # A date is checked by all its readings: "03/04/2015" and "03.04.2015" differ.
        readings = date_keys(entity.value) if entity.entity_type == DATE_OF_BIRTH else ()
        seen_key = (*key, entity.value.strip(), *sorted(readings))
        if seen_key in seen:
            continue
        seen.add(seen_key)
        hits = surface.hits(entity, key[1])
        if not hits:
            continue
        if key in rejected_keys or entity.value.casefold() in rejected_texts:
            kept.add(key)
        elif all(surface.inside_kept(entity.entity_type, hit) for hit in hits):
            # Only inside values the reviewer kept: "+7 727 250 00 00" in the kept "+7 727
            # 250 00 00 доб. 100", "03/04/2015" read as the kept "4 March 2015".
            kept.add(key)
        else:
            residual.add(key)

    replaced_dates = {
        k for e in replaced if e.entity_type == DATE_OF_BIRTH for k in _scan_keys(e.value)
    }
    seen_dates = known_dates - replaced_dates
    unreviewed: Counter[str] = Counter()
    scanners = list(scanners)
    for scanner in scanners:
        if scanner.ENTITY != DATE_OF_BIRTH:
            continue
        for text in rescans:
            for result in scanner.analyze(text, None):
                value = text[result.start : result.end]
                if (DATE_OF_BIRTH, normalization_key(DATE_OF_BIRTH, value)) not in rejected_keys:
                    unreviewed[DATE_OF_BIRTH] += 1
    for scanner in scanners:
        for result in scanner.analyze(output, None):
            if surface.inside_kept(result.entity_type, (result.start, result.end)):
                continue  # part of a value the reviewer kept: its main line, a date in it
            value = output[result.start : result.end]
            key = (result.entity_type, normalization_key(result.entity_type, value))
            if result.entity_type == DATE_OF_BIRTH and not _scan_keys(value).isdisjoint(seen_dates):
                continue  # the analysis saw this date in the source
            if key not in rejected_keys:
                unreviewed[result.entity_type] += 1

    return VerificationReport(
        passed=not residual and not unreviewed,
        residual_by_type=dict(Counter(entity_type for entity_type, _ in residual)),
        kept_by_reviewer=len(kept - residual),
        unreviewed_by_type=dict(unreviewed),
    )
