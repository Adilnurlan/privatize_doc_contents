"""Person names from a spaCy NER pipeline (English, Russian).

The spaCy pipeline itself runs inside Presidio's NLP engine; this recognizer turns the
entities in the resulting ``NlpArtifacts`` into results and trims their edges.
"""

from __future__ import annotations

from typing import Any, ClassVar

from presidio_analyzer import AnalysisExplanation, LocalRecognizer, RecognizerResult

from engine.core.detection.entity_types import PERSON
from engine.core.detection.models import DetectionMethod
from engine.recognizers.base import DETECTION_METHOD_KEY

__all__ = ["SpacyNerRecognizer", "trim_span"]

# Characters NER models sometimes glue to the edge of a name.
_EDGE = " \t\r\n.,;:!?\"'«»“”„()[]{}<>—–-/\\|*"


def trim_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start] in _EDGE:
        start += 1
    while end > start and text[end - 1] in _EDGE:
        # Keep the dot of a trailing initial: "Иванов И.И."
        if text[end - 1] == "." and end - 2 >= start and text[end - 2].isupper():
            break
        end -= 1
    return start, end


class SpacyNerRecognizer(LocalRecognizer):
    name: str
    ENTITIES: ClassVar[tuple[str, ...]] = (PERSON,)

    def __init__(self, supported_language: str, model: str, score: float = 0.85) -> None:
        self.model = model
        self.score = score
        super().__init__(
            supported_entities=list(self.ENTITIES),
            supported_language=supported_language,
            name=f"spacy:{model}",
        )

    def load(self) -> None:
        pass

    def analyze(
        self, text: str, entities: list[str] | None, nlp_artifacts: Any = None
    ) -> list[RecognizerResult]:
        if nlp_artifacts is None:
            return []
        results: list[RecognizerResult] = []
        for entity in nlp_artifacts.entities:
            label = entity.label_
            if label not in self.ENTITIES or (entities and label not in entities):
                continue
            start, end = trim_span(text, entity.start_char, entity.end_char)
            if end - start < 2 or not any(c.isalpha() for c in text[start:end]):
                continue
            results.append(
                RecognizerResult(
                    entity_type=label,
                    start=start,
                    end=end,
                    score=self.score,
                    analysis_explanation=AnalysisExplanation(
                        recognizer=self.name,
                        original_score=self.score,
                        textual_explanation=f"ner: {label} from {self.model}",
                    ),
                    recognition_metadata={
                        RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                        RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                        RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY: True,
                        DETECTION_METHOD_KEY: DetectionMethod.NER.value,
                    },
                )
            )
        return results
