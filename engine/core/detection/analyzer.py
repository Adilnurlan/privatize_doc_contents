"""Analysis orchestrator: DocumentIR -> AnalysisResult.

For each block:
1. split it into language runs (see :mod:`engine.core.detection.language`);
2. run the Presidio analyzer on each run with that run's language: deterministic
   recognizers plus the NER model of the language;
3. convert results to engine entities.

Then, for the whole document: add column-header hints for tables, resolve overlaps,
propagate repeated values, link dates of birth (to each other and to IINs), assign
placeholders. Every entity starts in review state ``pending``.

An organization that only a model found (no legal form, no column header) is a
*suggestion*: the models tag technologies, contacts and abbreviations as organizations,
so it is shown for review and replaced only when approved (ADR 0012). One that overlaps
a detection of a rule is dropped (see :mod:`engine.core.detection.conflicts`).

Nothing in this module logs document text; detected values are registered with the
scrubbing log formatter while the analysis runs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from presidio_analyzer import AnalyzerEngine, EntityRecognizer, RecognizerResult

from engine import __version__
from engine.config import DETECTION_LANGUAGES, EngineSettings
from engine.core.anonymization.placeholders import assign_placeholders
from engine.core.detection.birth_dates import link_birth_dates, unlabelled_dates_warning
from engine.core.detection.conflicts import resolve_conflicts
from engine.core.detection.entity_types import (
    ADDRESS,
    DATE_OF_BIRTH,
    MODEL_ORGANIZATION,
    ORGANIZATION,
    PERSON,
)
from engine.core.detection.language import (
    LanguageDetector,
    LanguageRun,
    ScriptLanguageDetector,
    language_runs,
)
from engine.core.detection.models import (
    AnalysisResult,
    DetectedEntity,
    DetectionMethod,
    ProcessingWarning,
)
from engine.core.detection.name_filter import is_plausible_person
from engine.core.detection.nlp_engine import LocalSpacyNlpEngine
from engine.core.detection.presidio_adapter import to_entity
from engine.core.detection.propagation import propagate
from engine.core.detection.table_hints import author_hints, column_hints
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.kazakh_latin import is_latin_script, to_cyrillic
from engine.models.registry import ModelIntegrityError, ModelNotInstalledError
from engine.recognizers.registry import build_registry
from engine.safe_logging import sensitive_values

__all__ = ["Analyzer"]

logger = logging.getLogger(__name__)

KazakhNerFactory = Callable[[], EntityRecognizer]


def default_kazakh_ner_factory() -> EntityRecognizer:
    from engine.recognizers.kazakh.xlmr_ner import KazakhNerRecognizer

    recognizer = KazakhNerRecognizer()
    recognizer.versions()  # verifies the model files now rather than on first use
    return recognizer


class _UseDefault:
    pass


_DEFAULT = _UseDefault()


class Analyzer:
    def __init__(
        self,
        settings: EngineSettings | None = None,
        *,
        language_detector: LanguageDetector | None = None,
        kazakh_ner_factory: KazakhNerFactory | _UseDefault | None = _DEFAULT,
    ) -> None:
        """``kazakh_ner_factory=None`` means no Kazakh NER model is available."""
        self.settings = settings or EngineSettings()
        self.detector = language_detector or ScriptLanguageDetector()
        self.warnings: list[ProcessingWarning] = []

        # XLM-R first: a language it cannot serve falls back to spaCy, if spaCy has a model.
        xlmr_wanted = self.settings.ner_languages & self.settings.xlmr_languages
        model_ner = self._load_xlmr(kazakh_ner_factory, xlmr_wanted) if xlmr_wanted else {}
        spacy_languages = frozenset(
            lang
            for lang in self.settings.ner_languages
            if lang in self.settings.spacy_models and lang not in model_ner
        )
        self.nlp_engine = LocalSpacyNlpEngine(
            {
                lang: self.settings.spacy_models[lang] if lang in spacy_languages else None
                for lang in DETECTION_LANGUAGES
            }
        )
        self.nlp_engine.load()
        self.models = self.nlp_engine.versions()
        for recognizer in model_ner.values():
            versions = getattr(recognizer, "versions", None)
            if callable(versions):
                self.models.update(versions())

        self.engine = AnalyzerEngine(
            registry=build_registry(
                self.settings, spacy_languages=spacy_languages, model_ner=model_ner
            ),
            nlp_engine=self.nlp_engine,
            supported_languages=[lang.value for lang in DETECTION_LANGUAGES],
            default_score_threshold=self.settings.score_threshold,
        )

    def _load_xlmr(
        self, factory: KazakhNerFactory | _UseDefault | None, wanted: frozenset[Language]
    ) -> dict[Language, EntityRecognizer]:
        """The XLM-R recognizer of every wanted language; empty if the model is missing."""
        if isinstance(factory, _UseDefault):
            factory = default_kazakh_ner_factory
        try:
            if factory is None:
                raise ModelNotInstalledError("no XLM-R NER model configured")
            kazakh = factory()
        except (ModelNotInstalledError, ModelIntegrityError) as error:
            if not self.settings.allow_degraded:
                raise
            if Language.KK in wanted:
                self.warnings.append(
                    ProcessingWarning(
                        code="kk_ner_unavailable",
                        message="Kazakh name recognition is unavailable "
                        f"({type(error).__name__}); Kazakh text is checked for "
                        "identifiers and initials-style names only.",
                    )
                )
            if Language.RU in wanted:
                self.warnings.append(
                    ProcessingWarning(
                        code="ru_ner_fallback",
                        message="The XLM-R model is unavailable "
                        f"({type(error).__name__}); Russian names are found by the "
                        "spaCy model, which misses more of them.",
                    )
                )
            return {}
        recognizers: dict[Language, EntityRecognizer] = {}
        for language in wanted:
            if language is Language.KK:
                recognizers[language] = kazakh
            elif callable(other := getattr(kazakh, "for_language", None)):
                recognizers[language] = other(language.value)
        return recognizers

    def _analyze_kazakh_latin(self, text: str, entities: list[str]) -> list[RecognizerResult]:
        return _analyze_kazakh_latin_with(
            self.engine, text, entities, self.settings.score_threshold
        )

    def analyze(self, document: DocumentIR) -> AnalysisResult:
        entities: list[DetectedEntity] = []
        runs: dict[str, list[LanguageRun]] = {}
        entity_types = sorted(self.settings.entities)
        # The models' organizations, where a model of the language finds them.
        asked = {
            language: [*entity_types, MODEL_ORGANIZATION]
            if ORGANIZATION in entity_types
            and MODEL_ORGANIZATION in self.engine.get_supported_entities(language.value)
            else entity_types
            for language in DETECTION_LANGUAGES
        }
        # Tables repeat values ("Алматы", "да", the same name): each distinct text is
        # analyzed once per language. Analysis is deterministic, so this changes nothing
        # but the time.
        runs_cache: dict[str, list[LanguageRun]] = {}
        results_cache: dict[tuple[str, Language], list[RecognizerResult]] = {}
        for block in document.blocks:
            if block.text not in runs_cache:
                runs_cache[block.text] = language_runs(block.text, self.detector)
            runs[block.id] = runs_cache[block.text]
            for run in runs[block.id]:
                text = block.text[run.start : run.end]
                key = (text, run.language)
                if key not in results_cache:
                    # No letters (amounts, phone numbers, dates): no name can be there, so
                    # the NER models are skipped; deterministic recognizers still run.
                    artifacts = (
                        None
                        if any(c.isalpha() for c in text)
                        else self.nlp_engine.tokenize_only(text, run.language.value)
                    )
                    wanted = asked.get(run.language, entity_types)
                    if run.language is Language.KK and is_latin_script(text):
                        results_cache[key] = self._analyze_kazakh_latin(text, wanted)
                    else:
                        results_cache[key] = self.engine.analyze(
                            text=text,
                            language=run.language.value,
                            entities=wanted,
                            score_threshold=self.settings.score_threshold,
                            nlp_artifacts=artifacts,
                        )
                for result in results_cache[key]:
                    entity = to_entity(
                        result,
                        document=document,
                        block=block,
                        offset=run.start,
                        language=run.language,
                    )
                    # Before propagation, so a non-name does not spread to its copies.
                    if (
                        entity.entity_type == PERSON
                        and entity.detection_method is DetectionMethod.NER
                        and not is_plausible_person(block.text, entity.start, entity.end)
                    ):
                        continue
                    if entity.entity_type == MODEL_ORGANIZATION:
                        entity = entity.model_copy(
                            update={"entity_type": ORGANIZATION, "suggestion": True}
                        )
                    entities.append(entity)

        language_at = _language_at(runs)
        entities.extend(
            author_hints(document, entity_types, lambda block: language_at(block.id, 0))
        )
        if self.settings.column_hints:
            entities.extend(
                column_hints(document, entity_types, lambda block: language_at(block.id, 0))
            )

        with sensitive_values(e.original_text for e in entities):
            entities = resolve_conflicts(entities, document)
            if self.settings.propagate:
                entities = propagate(entities, document, language_at)
                entities = resolve_conflicts(entities, document)
            if DATE_OF_BIRTH in self.settings.entities:
                entities = link_birth_dates(
                    entities, document, language_at, propagate=self.settings.propagate
                )
                entities = resolve_conflicts(entities, document)
            order = {block.id: index for index, block in enumerate(document.blocks)}
            entities.sort(key=lambda e: (order[e.block_id], e.start))
            warnings = [*self.warnings, *assign_placeholders(entities, document)]
            if DATE_OF_BIRTH in self.settings.entities:
                dates_warning = unlabelled_dates_warning(entities, document)
                if dates_warning is not None:
                    warnings.append(dates_warning)
            logger.info(
                "analysis done: %d entities in %d blocks", len(entities), len(document.blocks)
            )

        return AnalysisResult(
            document_id=document.id,
            format=document.format,
            source_sha256=document.source_sha256,
            engine_version=__version__,
            nlp_models=dict(self.models),
            entity_types=entity_types,
            entities=entities,
            warnings=warnings,
        )


# Found in Kazakh written in Latin letters as it is: e-mail addresses, numbers and codes,
# which transliteration would spoil ("CASPKZKA", "a.nurlanova@example.kz").
_IN_ANY_SCRIPT_EXCLUDED = frozenset({PERSON, ORGANIZATION, MODEL_ORGANIZATION, ADDRESS})
# Found in its Cyrillic transliteration: by the Kazakh model and the Kazakh rules.
_FROM_CYRILLIC = frozenset({PERSON, ORGANIZATION, MODEL_ORGANIZATION, ADDRESS, DATE_OF_BIRTH})


def _analyze_kazakh_latin_with(
    engine: AnalyzerEngine, text: str, entities: list[str], threshold: float
) -> list[RecognizerResult]:
    """Kazakh in Latin letters (Phase 4, step 4): identifiers in the text as it is,
    names, organizations, addresses and dates in its Cyrillic transliteration, their
    spans moved back to the Latin text."""
    direct = engine.analyze(
        text=text,
        language=Language.KK.value,
        entities=[e for e in entities if e not in _IN_ANY_SCRIPT_EXCLUDED],
        score_threshold=threshold,
    )
    cyrillic = to_cyrillic(text)
    found: list[RecognizerResult] = list(direct)
    for result in engine.analyze(
        text=cyrillic.text,
        language=Language.KK.value,
        entities=[e for e in entities if e in _FROM_CYRILLIC],
        score_threshold=threshold,
    ):
        # The name filter knows months and labels in Cyrillic: "24 qarasha" is a date.
        if result.entity_type == PERSON and not is_plausible_person(
            cyrillic.text, result.start, result.end
        ):
            continue
        start, end = cyrillic.source_span(result.start, result.end)
        if start < end:
            found.append(
                RecognizerResult(
                    entity_type=result.entity_type,
                    start=start,
                    end=end,
                    score=result.score,
                    analysis_explanation=result.analysis_explanation,
                    recognition_metadata=result.recognition_metadata,
                )
            )
    return found


def _language_at(runs: dict[str, list[LanguageRun]]) -> Callable[[str, int], Language]:
    def language_at(block_id: str, offset: int) -> Language:
        for run in runs[block_id]:
            if run.start <= offset < run.end:
                return run.language
        return runs[block_id][-1].language

    return language_at
