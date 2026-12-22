"""Check the anonymized output before it is handed out.

1. **Residuals.** No replaced value may still occur in the output: neither verbatim
   (case-insensitive, at word boundaries) nor, for phone numbers, IINs, BINs and card
   numbers, as the same digit sequence written differently, nor, for IBANs, with
   different spacing. Values the reviewer explicitly rejected somewhere
   in the document are allowed to remain; they are counted separately.
2. **Fresh scan.** The deterministic recognizers for the selected entity types run again on
   the output. Identifiers they find that the reviewer did not reject were never reviewed.

Verification fails on any residual and on any unreviewed identifier: the output is not
written. The report contains counts only, never values.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence

import regex

from engine.core.anonymization.models import VerificationReport
from engine.core.anonymization.placeholders import normalization_key
from engine.core.detection.entity_types import (
    KZ_BIN,
    KZ_IBAN,
    KZ_IIN,
    PAYMENT_CARD,
    PERSON,
    PHONE_NUMBER,
)
from engine.core.detection.models import DetectedEntity
from engine.core.text_search import WordIndex
from engine.recognizers.base import DeterministicRecognizer
from engine.recognizers.common.bic import BicRecognizer
from engine.recognizers.common.email import EmailRecognizer
from engine.recognizers.common.ip_address import IpRecognizer
from engine.recognizers.common.payment_card import PaymentCardRecognizer
from engine.recognizers.common.phone import PhoneRecognizer
from engine.recognizers.kazakh.bin import KzBinRecognizer
from engine.recognizers.kazakh.iban import KzIbanRecognizer, compact_iban
from engine.recognizers.kazakh.iin import KzIinRecognizer

__all__ = ["default_scanners", "verify_output"]

_DIGIT_RUN = regex.compile(r"\+?\d[\d\s().\-]{5,}\d")
_DIGIT_TYPES = {PHONE_NUMBER, KZ_IIN, KZ_BIN, PAYMENT_CARD}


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
    ]
    return [s for s in scanners if s.ENTITY in wanted]


def _occurs(value: str, index: WordIndex, entity_type: str) -> bool:
    # Names are matched case-sensitively: the approved surname "Ли" must not match the
    # Russian particle "ли". Everything else (e-mail, codes) case-insensitively.
    return index.contains(value.strip(), ignore_case=entity_type != PERSON)


def _digit_keys(text: str, entity_type: str) -> set[str]:
    return {normalization_key(entity_type, m.group()) for m in _DIGIT_RUN.finditer(text)}


def verify_output(
    output: str,
    replaced: Sequence[DetectedEntity],
    rejected: Sequence[DetectedEntity],
    scanners: Iterable[DeterministicRecognizer],
) -> VerificationReport:
    rejected_keys = {
        (e.entity_type, normalization_key(e.entity_type, e.original_text)) for e in rejected
    }
    rejected_texts = {e.original_text.casefold() for e in rejected}

    residual: Counter[str] = Counter()
    kept = 0
    index = WordIndex(output)
    digit_keys: dict[str, set[str]] = {}  # computed once per type, on first need
    compact: str | None = None  # the output without whitespace, upper case, for IBANs
    seen: set[tuple[str, str]] = set()
    for entity in replaced:
        key = (entity.entity_type, normalization_key(entity.entity_type, entity.original_text))
        if key in seen:
            continue
        seen.add(key)
        found = _occurs(entity.original_text, index, entity.entity_type)
        if not found and entity.entity_type in _DIGIT_TYPES:
            if entity.entity_type not in digit_keys:
                digit_keys[entity.entity_type] = _digit_keys(output, entity.entity_type)
            found = key[1] in digit_keys[entity.entity_type]
        if not found and entity.entity_type == KZ_IBAN:
            if compact is None:
                compact = compact_iban(output)
            found = len(key[1]) >= 8 and key[1] in compact
        if not found:
            continue
        if key in rejected_keys or entity.original_text.casefold() in rejected_texts:
            kept += 1
        else:
            residual[entity.entity_type] += 1

    unreviewed: Counter[str] = Counter()
    for scanner in scanners:
        for result in scanner.analyze(output, None):
            value = output[result.start : result.end]
            key = (result.entity_type, normalization_key(result.entity_type, value))
            if key not in rejected_keys:
                unreviewed[result.entity_type] += 1

    return VerificationReport(
        passed=not residual and not unreviewed,
        residual_by_type=dict(residual),
        kept_by_reviewer=kept,
        unreviewed_by_type=dict(unreviewed),
    )
