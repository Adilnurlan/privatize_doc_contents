"""spaCy NLP engine that only ever loads locally installed pipelines.

Presidio's ``SpacyNlpEngine.load()`` downloads a missing model with ``spacy.cli.download``.
This subclass replaces ``load()``: a missing model raises
:class:`~engine.models.registry.ModelNotInstalledError` instead.

Only the components NER needs are loaded (``tok2vec`` and ``ner``). Parser, tagger,
morphologizer and lemmatizer are excluded: the engine does not use lemmas (context is
handled by the recognizers) and they would triple processing time.

Kazakh has no spaCy pipeline (and spaCy 3.8 has no Kazakh language class); Kazakh text
gets the multi-language blank tokenizer ``xx``. Kazakh names come from the XLM-R
recognizer, which does not use spaCy artifacts.

spaCy's tokenizer takes time growing with the square of a word's length when the word
holds colons (a 40,000-character "1:1:1:…" takes seconds). In a word longer than
:data:`LONG_WORD` the pipeline sees spaces instead of colons; the text keeps its length,
so every offset stays the same, and the recognizers read the original text.
"""

from __future__ import annotations

from collections.abc import Mapping

import regex
import spacy
from presidio_analyzer.nlp_engine import NerModelConfiguration, NlpArtifacts, SpacyNlpEngine

from engine.core.document_ir.models import Language
from engine.models.registry import SPACY_MODELS, ModelNotInstalledError, spacy_model_version

__all__ = ["LONG_WORD", "LocalSpacyNlpEngine", "calm"]

LONG_WORD = 1000
_LONG_WORD = regex.compile(rf"\S{{{LONG_WORD + 1},}}")


def calm(text: str) -> str:
    """The text as spaCy's pipeline gets it: colons of very long words become spaces."""
    if len(text) <= LONG_WORD or ":" not in text:
        return text
    return _LONG_WORD.sub(lambda m: m.group().replace(":", " "), text)


# Components NER does not need. Names absent from a pipeline are ignored by spaCy.
_EXCLUDE = ("parser", "tagger", "morphologizer", "lemmatizer", "attribute_ruler", "senter")


class LocalSpacyNlpEngine(SpacyNlpEngine):
    def __init__(self, languages: Mapping[Language, str | None]) -> None:
        """``languages`` maps a language to a spaCy package name, or ``None`` for blank."""
        self.languages = dict(languages)
        labels: dict[str, str] = {}
        for language, package in self.languages.items():
            if package is None:
                continue
            # A package of the registry has its labels; another pipeline of the language
            # ("ru_core_news_lg" for "ru_core_news_md") is taken to share its scheme. Without
            # this, every label of an unlisted package was ignored and it found nothing.
            spec = next((s for s in SPACY_MODELS.values() if s.package == package), None)
            spec = spec or SPACY_MODELS.get(language)
            if spec is not None:
                labels.update(dict(spec.labels))
        super().__init__(
            models=[
                {"lang_code": lang.value, "model_name": package or f"blank:{lang.value}"}
                for lang, package in self.languages.items()
            ],
            ner_model_configuration=NerModelConfiguration(
                model_to_presidio_entity_mapping=labels,
                # Filled in load() with every label of the pipelines that is not mapped.
                labels_to_ignore=[],
            ),
        )

    def load(self) -> None:
        nlp = {}
        for language, package in self.languages.items():
            if package is None:
                nlp[language.value] = spacy.blank(_blank_code(language.value))
                continue
            if spacy_model_version(package) is None or not spacy.util.is_package(package):
                raise ModelNotInstalledError(
                    f"spaCy pipeline {package!r} is not installed. Install the project "
                    f"dependencies (uv sync); the engine never downloads models itself."
                )
            pipeline = spacy.load(package, exclude=list(_EXCLUDE))
            nlp[language.value] = pipeline
            self._ignore_unmapped_labels(pipeline)
        self.nlp = nlp  # type: ignore[assignment]  # Presidio annotates it as None

    def _ignore_unmapped_labels(self, pipeline: spacy.language.Language) -> None:
        """Drop NER labels the engine does not map yet (ORG, LOC, DATE, ...) silently."""
        if "ner" not in pipeline.pipe_names:
            return
        config = self.ner_model_configuration
        mapped = set(config.model_to_presidio_entity_mapping or {})
        ignored = set(config.labels_to_ignore or [])
        labels = set(pipeline.get_pipe("ner").labels)  # type: ignore[attr-defined]
        config.labels_to_ignore = sorted(ignored | (labels - mapped))

    def process_text(self, text: str, language: str) -> NlpArtifacts:
        return self._doc_to_nlp_artifact(self.nlp[language](calm(text)), language)  # type: ignore[index]

    def tokenize_only(self, text: str, language: str) -> NlpArtifacts:
        """Tokens, no model. For text in which no model can find anything (no letters)."""
        return self._doc_to_nlp_artifact(self.nlp[language].make_doc(calm(text)), language)  # type: ignore[index]

    def versions(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for language, package in self.languages.items():
            if package is None:
                result[language.value] = "spacy-blank"
            else:
                result[language.value] = f"{package}=={spacy_model_version(package)}"
        return result


def _blank_code(code: str) -> str:
    """spaCy language class for a blank tokenizer, falling back to multi-language."""
    try:
        spacy.util.get_lang_class(code)
    except ImportError:
        return "xx"
    return code
