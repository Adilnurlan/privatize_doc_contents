"""Kazakh and Russian person names (and organizations, as suggestions) with XLM-RoBERTa
large fine-tuned on KazNERD, run with ONNX Runtime.

Trained on Kazakh, the model also finds Russian names better than the Russian spaCy
pipelines and Slovnet (``docs/adr/0014-russian-names-xlmr.md``); one loaded model serves
both languages.

Model: ``yeshpanovrustem/xlm-roberta-large-kaznerd`` (CC BY 4.0), exported to ONNX and
int8-quantized by ``scripts/export_kazakh_ner.py``. The model directory is verified against
its manifest (SHA-256 of every file) before it is loaded. Inference is CPU only and local.

How text is fed to the model:

1. Text is split into words the way KazNERD is tokenized (punctuation separate), so the
   model sees input shaped like its training data.
2. Words are encoded as pre-tokenized input; the label of a word is the label predicted
   for its first sub-token (the usual token-classification training setup).
3. Inputs longer than the model limit are processed in overlapping windows of whole words;
   a word in an overlap takes the prediction from the window where it is most central.
4. IOB2 labels are decoded into entity spans; the score is the mean probability of the
   words in the span.

Most texts are short, and several processor cores help little with one short text; so
:meth:`KazakhNerRecognizer.prepare` reads the texts of a document ahead, several at once
(ADR 0035). A text gets the same numbers either way: texts are not put in one batch, which
would change them, as the int8 model scales its input to what is in it.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import regex
from presidio_analyzer import AnalysisExplanation, LocalRecognizer, RecognizerResult

from engine.core.detection.entity_types import MODEL_ORGANIZATION, PERSON
from engine.core.detection.models import DetectionMethod
from engine.models.registry import KAZAKH_NER, models_dir, verify_model_dir
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.ner.spacy_ner import refine_span

__all__ = ["KazakhNerRecognizer", "decode_iob", "split_words"]

MAX_TOKENS = 512
OVERLAP_WORDS = 32
_WORD = regex.compile(r"\w+(?:[-'’]\w+)*|[^\w\s]")
# Texts read at once: more gain little, and each takes memory of its own.
MAX_WORKERS = 8


def split_words(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _WORD.finditer(text)]


@dataclass(frozen=True, slots=True)
class WordPrediction:
    label: str
    probability: float


def decode_iob(predictions: list[WordPrediction]) -> list[tuple[int, int, str, float]]:
    """IOB2 word labels -> ``(first_word, last_word, type, mean_probability)``.

    An ``I-`` label that does not continue an entity of the same type starts a new one
    (lenient decoding: recall matters more than strict IOB validity here).
    """
    entities: list[tuple[int, int, str, float]] = []
    current: tuple[int, str, list[float]] | None = None
    for index, prediction in enumerate(predictions):
        prefix, _, kind = prediction.label.partition("-")
        continues = current is not None and prefix == "I" and kind == current[1]
        if current is not None and not continues:
            first, label, probs = current
            entities.append((first, index - 1, label, sum(probs) / len(probs)))
            current = None
        if prefix in ("B", "I") and kind:
            if current is None:
                current = (index, kind, [prediction.probability])
            else:
                current[2].append(prediction.probability)
    if current is not None:
        first, label, probs = current
        entities.append((first, len(predictions) - 1, label, sum(probs) / len(probs)))
    return entities


class _Model:
    """The ONNX session and tokenizer, loaded once and shared by the languages' recognizers."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.session: Any = None
        self.tokenizer: Any = None
        self.id2label: dict[int, str] = {}
        self.bos = self.eos = self.unk = 0
        self.lock = threading.Lock()
        # What :meth:`KazakhNerRecognizer.prepare` read ahead, by text: values of a
        # document, let go when its analysis ends.
        self.ahead: dict[str, list[WordPrediction]] = {}

    def ensure_loaded(self) -> None:
        with self.lock:
            if self.session is not None:
                return
            import onnxruntime as ort
            from tokenizers import Tokenizer

            verify_model_dir(self.path)
            config = json.loads((self.path / "labels.json").read_text(encoding="utf-8"))
            self.id2label = {int(k): v for k, v in config["id2label"].items()}
            options = ort.SessionOptions()
            options.log_severity_level = 3
            self.session = ort.InferenceSession(
                str(self.path / "model.onnx"),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self.tokenizer = Tokenizer.from_file(str(self.path / "tokenizer.json"))
            self.bos = self.tokenizer.token_to_id("<s>")
            self.eos = self.tokenizer.token_to_id("</s>")
            self.unk = self.tokenizer.token_to_id("<unk>")


class KazakhNerRecognizer(LocalRecognizer):
    """XLM-R KazNERD for one language: Kazakh, and Russian through :meth:`for_language`."""

    name: str
    # Organizations are only suggestions for review (see the analyzer).
    ENTITIES: ClassVar[tuple[str, ...]] = (PERSON, MODEL_ORGANIZATION)

    def __init__(
        self,
        supported_language: str = "kk",
        model_path: Path | None = None,
        min_score: float = 0.5,
        *,
        _model: _Model | None = None,
    ) -> None:
        self.model_path = model_path or models_dir() / KAZAKH_NER.directory
        self.min_score = min_score
        self._labels = dict(KAZAKH_NER.labels)
        self._model = _model or _Model(self.model_path)
        super().__init__(
            supported_entities=list(self.ENTITIES),
            supported_language=supported_language,
            name="xlmr:kaznerd",
        )

    def for_language(self, supported_language: str) -> KazakhNerRecognizer:
        """The same model, loaded once, for text classified as another language."""
        return KazakhNerRecognizer(
            supported_language, self.model_path, self.min_score, _model=self._model
        )

    def load(self) -> None:
        # Loading the model takes seconds and ~1 GB of memory: done on first use.
        pass

    def versions(self) -> dict[str, str]:
        manifest = verify_model_dir(self.model_path)
        revision = manifest.get("revision", "unknown")
        return {self.supported_language: f"{KAZAKH_NER.source_repo}@{revision}"}

    def prepare(self, texts: Iterable[str], stop: Callable[[], bool] = lambda: False) -> None:
        """Read ``texts`` ahead, several at a time, until ``stop`` says to: what is left is
        read when it is asked for. :meth:`forget` lets go of what was read."""
        wanted = [t for t in dict.fromkeys(texts) if t not in self._model.ahead and _has_letters(t)]
        workers = min(MAX_WORKERS, os.cpu_count() or 1, len(wanted))
        if workers < 2:
            return
        self._model.ensure_loaded()

        def read(text: str) -> None:
            if not stop():
                self._model.ahead[text] = self.predict_words(text, split_words(text))

        # The longest first, so that no core is left alone with a long one at the end.
        with ThreadPoolExecutor(workers, thread_name_prefix="names") as pool:
            for _ in pool.map(read, sorted(wanted, key=len, reverse=True)):
                pass

    def forget(self) -> None:
        self._model.ahead.clear()

    def predict_words(self, text: str, words: list[tuple[int, int]]) -> list[WordPrediction]:
        model = self._model
        model.ensure_loaded()
        encoding = model.tokenizer.encode(
            [text[s:e] for s, e in words], is_pretokenized=True, add_special_tokens=False
        )
        word_tokens: list[list[int]] = [[] for _ in words]
        for token_id, word_id in zip(encoding.ids, encoding.word_ids, strict=True):
            if word_id is not None:
                word_tokens[word_id].append(token_id)

        best: list[tuple[int, WordPrediction] | None] = [None] * len(words)
        for first, last in _windows([len(t) for t in word_tokens], MAX_TOKENS - 2):
            ids = [model.bos]
            first_token: list[int] = []
            for index in range(first, last):
                first_token.append(len(ids))
                tokens = word_tokens[index] or [model.unk]
                ids.extend(tokens[: MAX_TOKENS - 2])
            ids.append(model.eos)
            input_ids = np.array([ids], dtype=np.int64)
            logits = model.session.run(
                ["logits"],
                {"input_ids": input_ids, "attention_mask": np.ones_like(input_ids)},
            )[0][0]
            probs = _softmax(logits)
            for offset, index in enumerate(range(first, last)):
                row = probs[first_token[offset]]
                label_id = int(row.argmax())
                centrality = min(index - first, last - 1 - index)
                current = best[index]
                if current is None or centrality > current[0]:
                    best[index] = (
                        centrality,
                        WordPrediction(model.id2label[label_id], float(row[label_id])),
                    )
        return [b[1] if b else WordPrediction("O", 1.0) for b in best]

    def analyze(
        self, text: str, entities: list[str] | None, nlp_artifacts: Any = None
    ) -> list[RecognizerResult]:
        words = split_words(text)
        if not words or not _has_letters(text):
            return []
        results: list[RecognizerResult] = []
        predictions = self._model.ahead.get(text) or self.predict_words(text, words)
        for first, last, kind, score in decode_iob(predictions):
            entity_type = self._labels.get(kind)
            if entity_type is None or (entities and entity_type not in entities):
                continue
            if score < self.min_score:
                continue
            span = (words[first][0], words[last][1])
            for start, end in refine_span(entity_type, text, *span):
                results.append(self._result(entity_type, start, end, kind, score))
        return results

    def _result(
        self, entity_type: str, start: int, end: int, kind: str, score: float
    ) -> RecognizerResult:
        return RecognizerResult(
            entity_type=entity_type,
            start=start,
            end=end,
            score=round(score, 4),
            analysis_explanation=AnalysisExplanation(
                recognizer=self.name,
                original_score=score,
                textual_explanation=f"ner: {kind} from XLM-R KazNERD",
            ),
            recognition_metadata={
                RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY: True,
                DETECTION_METHOD_KEY: DetectionMethod.NER.value,
            },
        )


def _has_letters(text: str) -> bool:
    return any(c.isalpha() for c in text)


def _windows(token_counts: list[int], limit: int) -> list[tuple[int, int]]:
    """Split words into ``[first, last)`` windows of at most ``limit`` tokens, overlapping."""
    windows: list[tuple[int, int]] = []
    first = 0
    total = len(token_counts)
    while first < total:
        size = 0
        last = first
        while last < total and size + max(1, token_counts[last]) <= limit:
            size += max(1, token_counts[last])
            last += 1
        last = max(last, first + 1)  # a single over-long word still gets a window
        windows.append((first, last))
        if last >= total:
            break
        first = max(first + 1, last - OVERLAP_WORDS)
    return windows


def _softmax(logits: Any) -> Any:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)
