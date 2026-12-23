"""Russian bank accounts: 20 digits, the 9th a key computed with the bank's БИК.

An account is reported when its key agrees with a БИК of the same text (one random
number in ten passes the key with a given БИК), or under an account label ("р/с",
"расчётный счёт", "счёт №") with a low score. A correspondent account (``30101…``) is the
bank's, not a client's: it is reported with the bank's code, as a BIC
(:mod:`engine.recognizers.common.bic`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

from engine.core.detection.entity_types import RU_BANK_ACCOUNT
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before
from engine.recognizers.russian.identifiers import (
    ACCOUNT_LABEL_RE,
    ACCOUNT_LABELS,
    account_key_valid,
    find_accounts,
    find_biks,
    is_correspondent,
)

__all__ = ["RuBankAccountRecognizer"]

_LABEL_DISTANCE = 20


class RuBankAccountRecognizer(DeterministicRecognizer):
    ENTITY = RU_BANK_ACCOUNT
    CONTEXT: ClassVar[tuple[str, ...]] = ACCOUNT_LABELS
    KEYED_SCORE: ClassVar[float] = 0.85
    LABEL_ONLY_SCORE: ClassVar[float] = 0.5

    def find(self, text: str) -> Iterable[Candidate]:
        accounts = find_accounts(text)
        if not accounts:
            return
        biks = find_biks(text)
        for start, end, digits in accounts:
            if is_correspondent(digits):
                continue
            if any(account_key_valid(digits, bik) for bik in biks):
                yield Candidate(start, end, self.KEYED_SCORE, True, "account: key agrees with BIK")
            elif has_label_before(text, start, ACCOUNT_LABEL_RE, _LABEL_DISTANCE):
                yield Candidate(
                    start, end, self.LABEL_ONLY_SCORE, False, "account: label, key unchecked", False
                )
