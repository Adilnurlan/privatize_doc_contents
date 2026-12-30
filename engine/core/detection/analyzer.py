"""Analysis orchestrator: DocumentIR -> AnalysisResult.

For each block:
1. split it into language runs (see :mod:`engine.core.detection.language`);
2. run the Presidio analyzer on each run with that run's language: deterministic
   recognizers plus the NER model of the language;
3. where a run holds words in the other script, read them with the other script's
   recognizers too (:func:`other_script`): a Russian name inside an English sentence is
   found, a name inside a Russian one is widened ("Clark" to "M. Clark");
4. convert results to engine entities.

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
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import regex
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
    QR_CODE,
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
from engine.core.detection.table_hints import (
    author_hints,
    column_hints,
    id_card_hints,
    vehicle_hints,
)
from engine.core.document_ir.models import (
    BlockKind,
    DocumentIR,
    Language,
    TextBlock,
)
from engine.core.kazakh_latin import is_latin_script, to_cyrillic
from engine.models.registry import ModelIntegrityError, ModelNotInstalledError
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.registry import build_registry
from engine.safe_logging import sensitive_values

__all__ = ["AnalysisTooLong", "Analyzer"]

logger = logging.getLogger(__name__)

KazakhNerFactory = Callable[[], EntityRecognizer]


class AnalysisTooLong(RuntimeError):
    """Detection went past ``EngineSettings.max_seconds``: nothing was found."""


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
        self._model_ner = model_ner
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

    def _read_ahead(self, blocks: Sequence[TextBlock], deadline: float) -> None:
        """Let the names' model read the document's texts several at a time (ADR 0035).
        The analysis then goes through the document in order, with the same results."""
        if not {PERSON, ORGANIZATION} & self.settings.entities:
            return  # the model is not asked at all
        texts: list[str] = []
        for text in dict.fromkeys(b.text for b in blocks):
            for run in language_runs(text, self.detector):
                part = text[run.start : run.end]
                if run.language is Language.KK and is_latin_script(part):
                    texts.append(to_cyrillic(part).text)
                elif run.language in self._model_ner or (
                    (other := other_script(part, run.language, self.detector)) is not None
                    and other.language in self._model_ner
                ):
                    texts.append(part)
        # One model, shared by its languages.
        for recognizer in self._model_ner.values():
            prepare = getattr(recognizer, "prepare", None)
            if callable(prepare):
                prepare(texts, stop=lambda: time.perf_counter() > deadline)
                return

    def _forget(self) -> None:
        for recognizer in self._model_ner.values():
            if callable(forget := getattr(recognizer, "forget", None)):
                forget()

    def _analyze_kazakh_latin(self, text: str, entities: list[str]) -> list[RecognizerResult]:
        return _analyze_kazakh_latin_with(
            self.engine, text, entities, self.settings.score_threshold
        )

    def _with_other_script(
        self,
        text: str,
        language: Language,
        found: list[RecognizerResult],
        asked: dict[Language, list[str]],
    ) -> list[tuple[RecognizerResult, Language]]:
        """The run's results, and names in its words of the other script found by that
        script's recognizers.

        * In an English run, Cyrillic words are read as Russian or Kazakh, and the English
          model's results on them are dropped: it calls a Russian name in an English
          sentence an organization.
        * In a Russian or Kazakh run, the English reading only widens a name the run's own
          model found ("Clark" to "M. Clark"). Out of context the English model calls
          brands and titles in a Russian sentence names ("Depeche Mode", "Skoda Octavia"):
          on FactRuEval, adding its names cost 4 points of precision and found none.
        """
        results = [(result, language) for result in found]
        other = other_script(text, language, self.detector)
        if other is None:
            return results
        if other.language is not Language.EN:
            results = [
                (result, lang)
                for result, lang in results
                if not (_is_ner(result) and other.covers(result.start, result.end))
            ]
            wanted = [e for e in asked.get(other.language, []) if e in _NAME_TYPES]
        else:
            wanted = [PERSON] if PERSON in asked.get(other.language, []) else []
        if not wanted:
            return results
        names = [r for r in found if r.entity_type == PERSON]
        for result in self.engine.analyze(
            text=text,
            language=other.language.value,
            entities=wanted,
            score_threshold=self.settings.score_threshold,
        ):
            if not other.covers(result.start, result.end):
                continue
            if other.language is Language.EN and not any(
                r.start < result.end and result.start < r.end for r in names
            ):
                continue
            results.append((result, other.language))
        return results

    def analyze(self, document: DocumentIR) -> AnalysisResult:
        try:
            return self._analyze(document)
        finally:
            self._forget()

    def _analyze(self, document: DocumentIR) -> AnalysisResult:
        entities: list[DetectedEntity] = []
        runs: dict[str, list[LanguageRun]] = {}
        entity_types = sorted(self.settings.entities)
        in_text = [e for e in entity_types if e != QR_CODE]  # codes come as blocks
        # The models' organizations, where a model of the language finds them.
        asked = {
            language: [*in_text, MODEL_ORGANIZATION]
            if ORGANIZATION in entity_types
            and MODEL_ORGANIZATION in self.engine.get_supported_entities(language.value)
            else in_text
            for language in DETECTION_LANGUAGES
        }
        # Tables repeat values ("Алматы", "да", the same name): each distinct text is
        # analyzed once per language. Analysis is deterministic, so this changes nothing
        # but the time.
        runs_cache: dict[str, list[LanguageRun]] = {}
        results_cache: dict[tuple[str, Language], list[tuple[RecognizerResult, Language]]] = {}
        deadline = time.perf_counter() + self.settings.max_seconds
        self._read_ahead(
            [b for b in document.blocks if b.kind not in (BlockKind.CODE, BlockKind.UNREAD_CODE)],
            deadline,
        )
        for block in document.blocks:
            if block.kind is BlockKind.UNREAD_CODE or (
                block.kind is BlockKind.CODE and QR_CODE in self.settings.entities
            ):
                runs[block.id] = [LanguageRun(0, len(block.text), Language.UNKNOWN)]
                if QR_CODE in self.settings.entities:
                    entities.append(_code_entity(document, block))
                continue
            if block.text not in runs_cache:
                runs_cache[block.text] = language_runs(block.text, self.detector)
            runs[block.id] = runs_cache[block.text]
            for run in runs[block.id]:
                text = block.text[run.start : run.end]
                key = (text, run.language)
                if key not in results_cache:
                    if time.perf_counter() > deadline:
                        raise AnalysisTooLong(
                            f"detection took longer than {self.settings.max_seconds:g} s"
                        )
                    # No letters (amounts, phone numbers, dates): no name can be there, so
                    # the NER models are skipped; deterministic recognizers still run.
                    artifacts = (
                        None
                        if any(c.isalpha() for c in text)
                        else self.nlp_engine.tokenize_only(text, run.language.value)
                    )
                    wanted = asked.get(run.language, in_text)
                    if run.language is Language.KK and is_latin_script(text):
                        found = self._analyze_kazakh_latin(text, wanted)
                    else:
                        found = self.engine.analyze(
                            text=text,
                            language=run.language.value,
                            entities=wanted,
                            score_threshold=self.settings.score_threshold,
                            nlp_artifacts=artifacts,
                        )
                    results_cache[key] = self._with_other_script(text, run.language, found, asked)
                for result, language in results_cache[key]:
                    entity = to_entity(
                        result,
                        document=document,
                        block=block,
                        offset=run.start,
                        language=language,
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
            entities.extend(
                vehicle_hints(document, entity_types, lambda block: language_at(block.id, 0))
            )
            entities.extend(
                id_card_hints(document, entity_types, lambda block: language_at(block.id, 0))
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
            if QR_CODE not in self.settings.entities:
                warnings += _unreadable_codes(document)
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


# An unread code is shown as something to look at: it may be no code at all.
_UNREAD_SCORE = 0.5


def _code_entity(document: DocumentIR, block: TextBlock) -> DetectedEntity:
    """A QR code, whole: whatever it says, nobody can read it by eye."""
    unread = block.kind is BlockKind.UNREAD_CODE
    return DetectedEntity(
        entity_type=QR_CODE,
        original_text=block.text,
        block_id=block.id,
        start=0,
        end=len(block.text),
        score=_UNREAD_SCORE if unread else 1.0,
        language=Language.UNKNOWN,
        location=document.location(block.id, 0),
        detection_method=DetectionMethod.PATTERN if unread else DetectionMethod.PATTERN_VALIDATED,
        recognizer="qr_code_unread" if unread else "qr_code",
    )


def _unreadable_codes(document: DocumentIR) -> list[ProcessingWarning]:
    """QR codes are not a category to look for: what they say is read as text, but these
    say nothing."""
    unread = [b for b in document.blocks if b.kind is BlockKind.UNREAD_CODE]
    if not unread:
        return []
    # Pictures inside a document have no page.
    pages = {b.origin.page or 1 for b in unread if b.origin.part is None}
    return [
        ProcessingWarning(
            code="codes_unreadable",
            count=len(unread),
            pages=tuple(sorted(pages)) or None,
            message=f"{len(unread)} place(s) look like a QR code that cannot be read: what it "
            "says is not checked, and it stays. Look at it yourself.",
        )
    ]


def _language_at(runs: dict[str, list[LanguageRun]]) -> Callable[[str, int], Language]:
    def language_at(block_id: str, offset: int) -> Language:
        for run in runs[block_id]:
            if run.start <= offset < run.end:
                return run.language
        return runs[block_id][-1].language

    return language_at


# --- the other script inside a run (Phase 4, step 8) ---------------------------------

# Names and the models' organizations: what the other script's recognizers add.
_NAME_TYPES = frozenset({PERSON, MODEL_ORGANIZATION})
_CYRILLIC_STRETCH = regex.compile(
    r"\p{Cyrillic}[\p{Cyrillic}'’-]*\.?(?:[ \t]*\p{Cyrillic}[\p{Cyrillic}'’-]*\.?)*"
)
_LATIN_STRETCH = regex.compile(r"[A-Za-z][A-Za-z'’-]*\.?(?:[ \t]*[A-Za-z][A-Za-z'’-]*\.?)*")
# A word that can begin a name: a capital and a small letter ("Clark", "Ержан"), or an
# initial ("М.").
_NAME_START = regex.compile(r"(?<!\p{L})\p{Lu}(?:\p{Ll}|\.)")


@dataclass(frozen=True, slots=True)
class OtherScript:
    """Stretches of a run written in the other script, and the language to read them in."""

    language: Language
    stretches: tuple[tuple[int, int], ...]

    def covers(self, start: int, end: int) -> bool:
        return any(s <= start and end <= e for s, e in self.stretches)


def other_script(text: str, language: Language, detector: LanguageDetector) -> OtherScript | None:
    """Cyrillic words in an English run (read as Russian or Kazakh), Latin words in a
    Russian or Kazakh one (read as English), where they may hold a name. None if the run
    has none. Kazakh in Latin letters is read through Cyrillic already."""
    if language is Language.EN:
        pattern = _CYRILLIC_STRETCH
    elif language in (Language.RU, Language.KK) and not is_latin_script(text):
        pattern = _LATIN_STRETCH
    else:
        return None
    stretches = tuple(
        m.span() for m in pattern.finditer(text) if _NAME_START.search(m.group()) is not None
    )
    if not stretches:
        return None
    if language is not Language.EN:
        return OtherScript(Language.EN, stretches)
    words = " ".join(text[s:e] for s, e in stretches)
    read_as = detector.detect(words)
    return OtherScript(Language.KK if read_as is Language.KK else Language.RU, stretches)


def _is_ner(result: RecognizerResult) -> bool:
    metadata = result.recognition_metadata or {}
    return metadata.get(DETECTION_METHOD_KEY) == DetectionMethod.NER.value
