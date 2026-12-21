"""Names written with initials, the usual form in Russian and Kazakh documents.

``Иванов И.И.``, ``Иванов И. И.``, ``И.И. Иванов``, ``Нұрланов Ә.Б.``,
``Петрова А.`` (one initial, only with a typical surname ending).

NER models often miss these forms or cut the initials off, so they get a dedicated
pattern. A single capitalised word followed by one initial ("Приложение А.") is too
ambiguous and is only accepted when the word looks like a surname.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import PERSON
from engine.recognizers.base import Candidate, DeterministicRecognizer

__all__ = ["NameInitialsRecognizer"]

_UPPER = "А-ЯЁӘҒҚҢӨҰҮҺІ"
_LOWER = "а-яёәғқңөұүһі"
_SURNAME = rf"[{_UPPER}][{_LOWER}]+(?:-[{_UPPER}][{_LOWER}]+)?"
_INITIAL = rf"[{_UPPER}]\."
_TWO_INITIALS = rf"{_INITIAL}\s?{_INITIAL}"
# Typical surname endings (Russian and Kazakh), checked when there is only one initial.
_SURNAME_ENDING = (
    r"(?:ов|ев|ёв|ин|ын|ова|ева|ёва|ина|ына|ский|цкий|ская|цкая|енко|ук|юк|ич|"
    r"ұлы|улы|қызы|кызы|бек|бай|баев|баева|бекова|беков)"
)

_PATTERNS: tuple[tuple[regex.Pattern[str], float, str], ...] = (
    (
        regex.compile(rf"(?<![\w.])({_SURNAME})\s{_TWO_INITIALS}(?![\w])"),
        0.75,
        "name: surname with two initials",
    ),
    (
        regex.compile(rf"(?<![\w.]){_TWO_INITIALS}\s?{_SURNAME}(?![\w])"),
        0.75,
        "name: two initials before surname",
    ),
    (
        regex.compile(rf"(?<![\w.])[{_UPPER}][{_LOWER}]*{_SURNAME_ENDING}\s{_INITIAL}(?![\w.])"),
        0.6,
        "name: surname with one initial",
    ),
)


class NameInitialsRecognizer(DeterministicRecognizer):
    ENTITY = PERSON
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "фио",
        "гражданин",
        "гражданка",
        "директор",
        "руководитель",
        "исполнитель",
        "подпись",
        "азамат",
        "басшы",
        "орындаушы",
        "қолы",
        "т.а.ә",
    )

    def find(self, text: str) -> Iterable[Candidate]:
        taken: list[tuple[int, int]] = []
        for pattern, score, reason in _PATTERNS:
            for match in pattern.finditer(text):
                start, end = match.span()
                if any(start < e and s < end for s, e in taken):
                    continue
                taken.append((start, end))
                yield Candidate(start, end, score, validated=False, reason=reason)
