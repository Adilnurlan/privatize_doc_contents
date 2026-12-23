"""Engine settings."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from engine.core.detection.entity_types import DEFAULT_ENTITY_TYPES
from engine.core.document_ir.models import Language
from engine.models.registry import SPACY_MODELS
from engine.recognizers.common.phone import DEFAULT_PHONE_REGIONS

__all__ = ["DETECTION_LANGUAGES", "XLMR_LANGUAGES", "EngineSettings"]

# Languages a text run can be classified as. Deterministic recognizers run for all of them.
DETECTION_LANGUAGES: tuple[Language, ...] = (Language.EN, Language.RU, Language.KK)
# Languages the XLM-R KazNERD model is measured on and may be used for (ADR 0014).
XLMR_LANGUAGES: frozenset[Language] = frozenset({Language.KK, Language.RU})


class EngineSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: frozenset[str] = DEFAULT_ENTITY_TYPES
    # Languages for which statistical NER (names) is enabled.
    ner_languages: frozenset[Language] = frozenset(DETECTION_LANGUAGES)
    # Names of these languages come from XLM-R KazNERD, of the others from spaCy. Russian
    # falls back to spaCy if the XLM-R model is missing (with allow_degraded).
    xlmr_languages: frozenset[Language] = XLMR_LANGUAGES
    spacy_models: dict[Language, str] = Field(
        default_factory=lambda: {lang: spec.package for lang, spec in SPACY_MODELS.items()}
    )
    # Low on purpose: every detection is reviewed by a person, so recall comes first.
    score_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    phone_regions: tuple[str, ...] = DEFAULT_PHONE_REGIONS
    # Mark other occurrences of detected values in the document too.
    propagate: bool = True
    # In tables, treat values under headers such as "ФИО" or "ИИН" as candidates.
    column_hints: bool = True
    # If a model needed by ner_languages is missing: False -> error, True -> continue and
    # put a warning in the analysis result.
    allow_degraded: bool = False

    @field_validator("xlmr_languages")
    @classmethod
    def _measured_languages_only(cls, value: frozenset[Language]) -> frozenset[Language]:
        if not value <= XLMR_LANGUAGES:
            raise ValueError("XLM-R is used for Kazakh and Russian only")
        return value
