"""Kazakhstan IBAN: the bank account code (ИИК / ЖСК / IBAN).

Structure, 20 characters: ``KZ kk bbb aaaaaaaaaaaaa``

* ``KZ`` country;
* ``kk`` check digits;
* ``bbb`` bank code (the National Bank's "код банка"), digits;
* ``a…`` account, 13 digits or Latin capitals.

Check (ISO 13616, ISO 7064 mod 97-10): move the first four characters to the end, replace
each letter by a number (A = 10 … Z = 35); the result modulo 97 must be 1.

The electronic form has no spaces; the printed form groups by four
(``KZ86 125K ZT50 0410 0100``) and a PDF line may break between groups. Between any two
characters one or two spaces (any width), a tab, a hyphen or a line break are accepted:
the checksum makes a chance match unlikely (1 in 97 among IBAN-shaped strings). A
Cyrillic letter that looks Latin ("КZ…" typed in the Russian layout) is read as Latin.

Russian 20-digit accounts are not covered.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import KZ_IBAN
from engine.recognizers.base import Candidate, DeterministicRecognizer, has_label_before

__all__ = [
    "KzIbanRecognizer",
    "compact_iban",
    "find_kz_ibans",
    "is_valid_iban",
    "is_valid_kz_iban",
]

KZ_IBAN_LENGTH = 20

# Cyrillic capitals that look like Latin ones, typed with the wrong keyboard layout
# ("КZ…" with a Cyrillic К). Read as Latin.
_LOOKALIKES = str.maketrans("АВЕКМНОРСТХ", "ABEKMHOPCTX")
_LETTER = "A-Za-zАВЕКМНОРСТХ"
# Between two characters: nothing, one or two spaces of any width, a tab, a hyphen, or a
# line break with the spaces around it.
_SPACE = r"[ \t\u00a0\u2007\u2009\u202f]"
_SEP = rf"(?:{_SPACE}{{1,2}}|-|{_SPACE}*\r?\n{_SPACE}*)?"
_CANDIDATE = regex.compile(
    rf"(?<![0-9A-Za-z])[KkКк][Zz](?:{_SEP}[0-9]){{5}}(?:{_SEP}[0-9{_LETTER}]){{13}}"
    r"(?![0-9A-Za-z])"
)
_NOT_IN_IBAN = regex.compile(r"[\s-]+")


def compact_iban(value: str) -> str:
    """Electronic form: no whitespace or hyphens, upper case, Latin letters."""
    return _NOT_IN_IBAN.sub("", value).upper().translate(_LOOKALIKES)


def is_valid_iban(value: str) -> bool:
    """ISO 13616 check digits (mod 97 = 1), any country. Whitespace is ignored."""
    compact = compact_iban(value)
    if len(compact) < 5 or not compact.isascii() or not compact.isalnum():
        return False
    if not compact[:2].isalpha() or not compact[2:4].isdigit():
        return False
    rearranged = compact[4:] + compact[:4]
    number = "".join(str(int(char, 36)) for char in rearranged)
    return int(number) % 97 == 1


def is_valid_kz_iban(value: str) -> bool:
    compact = compact_iban(value)
    return (
        len(compact) == KZ_IBAN_LENGTH
        and compact.startswith("KZ")
        and compact[2:7].isdigit()
        and is_valid_iban(compact)
    )


def find_kz_ibans(text: str) -> list[tuple[int, int]]:
    """Spans of valid Kazakh IBANs: other recognizers must not read inside them."""
    return [m.span() for m in _CANDIDATE.finditer(text) if is_valid_kz_iban(m.group())]


class KzIbanRecognizer(DeterministicRecognizer):
    ENTITY = KZ_IBAN
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "иик",
        "iban",
        "жск",
        "р/с",
        "расчетный счет",
        "расчётный счёт",
        "счет",
        "счёт",
        "шот",
        "account",
        "бик",
        "bic",
        "swift",
        "бск",
    )
    VALID_SCORE: ClassVar[float] = 0.9
    # IBAN-shaped, checksum wrong, an account label directly before it: likely a typo.
    CONTEXT_ONLY_SCORE: ClassVar[float] = 0.4

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _CANDIDATE.finditer(text):
            start, end = match.span()
            if is_valid_kz_iban(match.group()):
                yield Candidate(start, end, self.VALID_SCORE, True, "iban: kz, checksum valid")
            elif has_label_before(text, start, self._context_re):
                yield Candidate(
                    start,
                    end,
                    self.CONTEXT_ONLY_SCORE,
                    validated=False,
                    reason="iban: invalid checksum, account label before it",
                    context_boost=False,
                )
