"""Base class for deterministic (Layer 1) recognizers.

Deterministic recognizers find candidates with a pattern or parser, validate them
(checksums, date checks, address parsing) and score them. They do not depend on an NLP
model, so they behave the same for every language. Presidio binds a recognizer instance to
one language; :func:`engine.recognizers.registry` creates one instance per language.

Context handling is done here rather than by Presidio's lemma-based enhancer: it is
character-window based, works for Kazakh (no lemmatizer available) and is easy to test.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

import regex
from presidio_analyzer import AnalysisExplanation, LocalRecognizer, RecognizerResult

from engine.core.detection.models import DetectionMethod

__all__ = [
    "DETECTION_METHOD_KEY",
    "REDACTION_MARK",
    "Candidate",
    "DeterministicRecognizer",
    "context_pattern",
    "has_barrier",
    "has_context",
    "has_label_after",
    "has_label_before",
    "label_gap",
    "label_regex",
    "same_line_after",
]

DETECTION_METHOD_KEY = "detection_method"

# Default context window around a match, in characters.
CONTEXT_BEFORE = 40
CONTEXT_AFTER = 20


@dataclass(frozen=True, slots=True)
class Candidate:
    start: int
    end: int
    score: float
    validated: bool
    # Short machine-readable reason. Must never contain the matched text.
    reason: str
    # False when context was already what qualified the candidate: do not count it twice.
    context_boost: bool = True


def context_pattern(words: Iterable[str]) -> regex.Pattern[str]:
    """Compile context words as prefixes that start at a word boundary.

    ``тел`` matches ``тел.`` and ``телефон`` but not ``отель``.
    """
    alternatives = sorted({w.casefold() for w in words if w}, key=len, reverse=True)
    if not alternatives:
        return regex.compile(r"(?!)")
    joined = "|".join(label_regex(w) for w in alternatives)
    return regex.compile(rf"(?<!\w)(?:{joined})", regex.IGNORECASE)


def label_regex(label: str) -> str:
    """A label as a regex: a space in it matches any run of whitespace (no-break spaces,
    common in PDF and DOCX, or a line break where the label wraps), and a dot inside it
    may be followed by spaces ("г.р" matches "г. р")."""
    return r"\s+".join(
        r"\.\s*".join(regex.escape(piece) for piece in part.split(".")) for part in label.split()
    )


def has_context(
    text: str,
    start: int,
    end: int,
    pattern: regex.Pattern[str],
    before: int = CONTEXT_BEFORE,
    after: int = CONTEXT_AFTER,
) -> bool:
    """True if a context word occurs near the match, on the same line."""
    left = _same_line_before(text, start, before)
    right = same_line_after(text, end, after)
    return pattern.search(left + " " + right) is not None


def has_label_before(
    text: str, start: int, pattern: regex.Pattern[str], max_distance: int = 15
) -> bool:
    """True if a context word directly labels the match: "ИИН: 900…", "IIN 900…".

    Stricter than :func:`has_context`: the word must be close, before the match, and
    nothing between them may contain a digit (so a label does not cover the next number)
    or a redaction mark (a blacked-out value took the label with it). A format hint in
    brackets after the label does not count towards the distance ("Дата рождения
    (число, месяц, год): …").

    The label may end the previous line when the match starts its own line, as when a PDF
    line wraps after the label ("card ending in\n*9921"); a blank line in between
    separates them, and so do words before the match ("ИИН:\nДоговор № 1234…"). A label
    may itself wrap ("Дата\nрождения: …").
    """
    return label_gap(text, start, pattern, max_distance) is not None


def label_gap(
    text: str, start: int, pattern: regex.Pattern[str], max_distance: int = 15
) -> int | None:
    """How far the closest label of :func:`has_label_before` ends before the match, in
    characters after its word ("ИНН: " is 2), or ``None`` without one. Of two labels
    that both qualify ("Идентификационный номер налогоплательщика (ИНН): …"), the
    closer one names the value."""
    left = text[max(0, start - (max_distance + 80)) : start]
    best: int | None = None
    for found in pattern.finditer(left):
        if _BLANK_LINE.search(found.group()):
            continue  # "Дата" and "рождения" in two paragraphs are not one label
        gap = left[found.end() :]
        if has_barrier(gap):
            continue
        breaks = list(_LINE_BREAK.finditer(gap))
        if len(breaks) > 1 or (breaks and gap[breaks[-1].end() :].strip()):
            continue  # a blank line between, or words before the match on its line
        tail = regex.sub(r"^\w*", "", gap)  # rest of the label word, e.g. "ИИН" -> "ИИН:"
        tail = _FORMAT_HINT.sub("", tail, count=1)
        if len(tail) <= max_distance and (best is None or len(tail) < best):
            best = len(tail)
    return best


# "(число, месяц, год)", "(полностью)", "(дд.мм.гггг)": not "(не указана)". Also after
# a word of the label's own ("Дата рождения заявителя (полностью): ...").
_FORMAT_HINT = regex.compile(
    r"\s*\((?![^)]*(?<!\w)(?:не|нет|not|жоқ|n/a)(?!\w))[^()\d\r\n]{1,60}\)", regex.IGNORECASE
)


# What a blackout replacement is made of. In anonymized output it stands where a value
# was; a label before it belonged to that value, not to the next one, just as a
# placeholder's digits ("[KZ_IIN_001]") stop it.
REDACTION_MARK = "█"


def has_barrier(gap: str) -> bool:
    """Whether text between a label and a value separates them: a digit or a redaction
    mark."""
    return any(c.isdigit() or c == REDACTION_MARK for c in gap)


def has_label_after(
    text: str, end: int, pattern: regex.Pattern[str], max_distance: int = 8
) -> bool:
    """True if a context word directly follows the match on its line: "1998 г.р.".

    Nothing between them may contain a digit or a redaction mark, and the label must
    start within ``max_distance`` characters of the match.
    """
    right = same_line_after(text, end, max_distance + 40)
    found = pattern.search(right)
    return (
        found is not None
        and found.start() <= max_distance
        and not has_barrier(right[: found.start()])
    )


_LINE_BREAK = regex.compile(r"\r\n|\r|\n")
_BLANK_LINE = regex.compile(r"(?:\r\n|\r|\n)[^\S\r\n]*(?:\r\n|\r|\n)")


def _same_line_before(text: str, start: int, size: int) -> str:
    window = text[max(0, start - size) : start]
    cut = max(window.rfind("\n"), window.rfind("\r"))
    return window[cut + 1 :]


def same_line_after(text: str, end: int, size: int) -> str:
    """Up to ``size`` characters after ``end``, up to the end of its line."""
    window = text[end : end + size]
    breaks = [i for i in (window.find("\n"), window.find("\r")) if i >= 0]
    return window[: min(breaks)] if breaks else window


class DeterministicRecognizer(LocalRecognizer):
    name: str  # set by EntityRecognizer.__init__
    ENTITY: ClassVar[str]
    CONTEXT: ClassVar[Sequence[str]] = ()
    CONTEXT_BOOST: ClassVar[float] = 0.15

    def __init__(
        self,
        supported_language: str = "en",
        context: Sequence[str] | None = None,
        name: str | None = None,
    ) -> None:
        words = list(context if context is not None else self.CONTEXT)
        self._context_re = context_pattern(words)
        super().__init__(
            supported_entities=[self.ENTITY],
            supported_language=supported_language,
            context=words,
            name=name or type(self).__name__,
        )

    def load(self) -> None:
        pass

    @abstractmethod
    def find(self, text: str) -> Iterable[Candidate]:
        """Yield scored candidates. Subclasses must not log the text."""

    def has_context(self, text: str, start: int, end: int) -> bool:
        return has_context(text, start, end, self._context_re)

    def analyze(
        self,
        text: str,
        entities: list[str] | None,
        nlp_artifacts: Any = None,
    ) -> list[RecognizerResult]:
        if entities and self.ENTITY not in entities:
            return []
        results: list[RecognizerResult] = []
        for candidate in self.find(text):
            score = candidate.score
            boosted = False
            if (
                candidate.context_boost
                and score < 1.0
                and self.has_context(text, candidate.start, candidate.end)
            ):
                score = min(1.0, score + self.CONTEXT_BOOST)
                boosted = True
            explanation = AnalysisExplanation(
                recognizer=self.name,
                original_score=candidate.score,
                textual_explanation=candidate.reason,
                validation_result=candidate.validated,
            )
            if boosted:
                explanation.set_improved_score(score)
            method = (
                DetectionMethod.PATTERN_VALIDATED
                if candidate.validated
                else DetectionMethod.PATTERN
            )
            results.append(
                RecognizerResult(
                    entity_type=self.ENTITY,
                    start=candidate.start,
                    end=candidate.end,
                    score=score,
                    analysis_explanation=explanation,
                    recognition_metadata={
                        RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                        RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                        # Context already applied here; stop Presidio from applying it again.
                        RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY: True,
                        DETECTION_METHOD_KEY: method.value,
                    },
                )
            )
        return results
