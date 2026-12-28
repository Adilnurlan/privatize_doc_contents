"""E-mail addresses, including internationalized ones (``ivan@почта.рф``).

Presidio's own EmailRecognizer is not used: it validates through ``tldextract``, which can
download the Public Suffix List at runtime. Validation here is purely structural and local.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import EMAIL_ADDRESS
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = ["EmailRecognizer", "is_valid_email"]

_LOCAL = r"[\w!#$%&'*+/=?^`{|}~-]+(?:\.[\w!#$%&'*+/=?^`{|}~-]+)*"
_LABEL = r"[^\W_](?:[\w-]{0,61}[^\W_])?"
_TLD = r"(?:[^\W\d_]{2,63}|xn--[a-z0-9-]{1,59})"
# A line may break after the "@": nothing else ends with one. After a dot it may be the end
# of a sentence; such an address is found if it stands whole elsewhere in the document.
_WRAP = r"(?:[^\S\r\n]*(?:\r\n|\n)[^\S\r\n]*)?"
_EMAIL = regex.compile(
    rf"(?<![\w.!#$%&'*+/=?^`{{|}}~-])(?P<local>{_LOCAL})@{_WRAP}(?P<domain>(?:{_LABEL}\.)+{_TLD})(?![\w-])",
    regex.IGNORECASE,
)


def is_valid_email(value: str) -> bool:
    local, sep, domain = value.rpartition("@")
    if not sep or not local or len(local) > 64 or len(value) > 254:
        return False
    labels = domain.split(".")
    return len(labels) >= 2 and all(
        0 < len(label) <= 63 and not label.startswith("-") and not label.endswith("-")
        for label in labels
    )


class EmailRecognizer(DeterministicRecognizer):
    ENTITY = EMAIL_ADDRESS
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "email",
        "e-mail",
        "mail",
        "почта",
        "эл. почта",
        "электронная почта",
        "электрондық пошта",
        "пошта",
    )
    SCORE: ClassVar[float] = 1.0

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _EMAIL.finditer(text):
            if is_valid_email(f"{match['local']}@{match['domain']}"):
                start, end = match.span()
                yield Candidate(start, end, self.SCORE, True, "email: structure valid")
