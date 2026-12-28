import itertools
from pathlib import Path

from engine.recognizers.kazakh.xlmr_ner import (
    KazakhNerRecognizer,
    WordPrediction,
    _windows,
    decode_iob,
    split_words,
)


def preds(*labels: str) -> list[WordPrediction]:
    return [WordPrediction(label, 0.9) for label in labels]


def test_split_words_separates_punctuation() -> None:
    text = "Қасым-Жомарт Тоқаев, (Астана)."
    assert [text[s:e] for s, e in split_words(text)] == [
        "Қасым-Жомарт",
        "Тоқаев",
        ",",
        "(",
        "Астана",
        ")",
        ".",
    ]


def test_decode_iob() -> None:
    labels = preds("B-PERSON", "I-PERSON", "O", "B-GPE", "B-PERSON", "I-PERSON", "I-GPE")
    assert [(a, b, t) for a, b, t, _ in decode_iob(labels)] == [
        (0, 1, "PERSON"),
        (3, 3, "GPE"),
        (4, 5, "PERSON"),
        (6, 6, "GPE"),  # stray I- starts a new entity (lenient)
    ]


def test_decode_iob_scores_are_means() -> None:
    labels = [WordPrediction("B-PERSON", 0.9), WordPrediction("I-PERSON", 0.7)]
    ((_, _, _, score),) = decode_iob(labels)
    assert abs(score - 0.8) < 1e-9


def test_windows_cover_all_words_with_overlap() -> None:
    counts = [3] * 400  # 1200 tokens
    windows = _windows(counts, 510)
    assert windows[0][0] == 0
    assert windows[-1][1] == 400
    for (a_first, a_last), (b_first, _) in itertools.pairwise(windows):
        assert b_first < a_last  # overlap
        assert b_first > a_first  # progress
    assert all(sum(counts[f:last]) <= 510 for f, last in windows)


def test_windows_handle_single_huge_word() -> None:
    assert _windows([1000], 510) == [(0, 1)]


def recognizer_predicting(*labels: str) -> KazakhNerRecognizer:
    """A recognizer whose model output is fixed; no model files are needed."""
    recognizer = KazakhNerRecognizer(model_path=Path("/nonexistent"))
    recognizer.predict_words = lambda text, words: preds(*labels)  # type: ignore[method-assign]
    return recognizer


def test_person_spans_without_letters_are_dropped() -> None:
    # The model tags an IIN as a name: a PERSON with no letters is not a name.
    text = "Ерлан Сәрсенбаев, ЖСН 951212387791"
    found = recognizer_predicting("B-PERSON", "I-PERSON", "O", "O", "B-PERSON").analyze(
        text, ["PERSON"]
    )
    assert [text[r.start : r.end] for r in found] == ["Ерлан Сәрсенбаев"]


def test_person_spans_do_not_cross_lines() -> None:
    text = "Ерлан Сәрсенбаев\nКелісілді"
    found = recognizer_predicting("B-PERSON", "I-PERSON", "I-PERSON").analyze(text, ["PERSON"])
    assert [text[r.start : r.end] for r in found] == ["Ерлан Сәрсенбаев"]


class _CountingModel(KazakhNerRecognizer):
    """Reads without model files, and remembers what it was asked to read."""

    def __init__(self) -> None:
        super().__init__(model_path=Path("/nonexistent"))
        self._model.ensure_loaded = lambda: None  # type: ignore[method-assign]
        self.read: list[str] = []

    def predict_words(self, text: str, words: list[tuple[int, int]]) -> list[WordPrediction]:
        self.read.append(text)
        return preds(*["B-PERSON", *["I-PERSON"] * (len(words) - 1)])


def test_texts_read_ahead_are_not_read_again() -> None:
    recognizer = _CountingModel()
    texts = ["Ерлан Сәрсенбаев", "Асель Нурланова", "Ерлан Сәрсенбаев", "12 345"]
    recognizer.prepare(texts)
    assert sorted(recognizer.read) == ["Асель Нурланова", "Ерлан Сәрсенбаев"]
    # The other language's recognizer shares what was read.
    found = recognizer.for_language("ru").analyze("Асель Нурланова", ["PERSON"])
    assert [(r.start, r.end) for r in found] == [(0, 15)]
    assert len(recognizer.read) == 2


def test_nothing_of_a_document_is_kept() -> None:
    recognizer = _CountingModel()
    recognizer.prepare(["Ерлан Сәрсенбаев", "Асель Нурланова"])
    assert recognizer._model.ahead
    recognizer.forget()
    assert not recognizer._model.ahead


def test_reading_ahead_stops_when_told() -> None:
    recognizer = _CountingModel()
    recognizer.prepare(["Ерлан Сәрсенбаев", "Асель Нурланова"], stop=lambda: True)
    assert recognizer.read == []
    recognizer.analyze("Асель Нурланова", ["PERSON"])  # read when asked for
    assert recognizer.read == ["Асель Нурланова"]
