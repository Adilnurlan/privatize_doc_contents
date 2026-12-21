from presidio_analyzer import RecognizerResult

from engine.recognizers.base import DeterministicRecognizer


def found(recognizer: DeterministicRecognizer, text: str) -> list[str]:
    return [text[r.start : r.end] for r in recognizer.analyze(text, None)]


def results(recognizer: DeterministicRecognizer, text: str) -> list[RecognizerResult]:
    return sorted(recognizer.analyze(text, None), key=lambda r: r.start)
