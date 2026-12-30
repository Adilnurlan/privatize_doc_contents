"""Shared test configuration.

Networking is disabled for the whole suite through pytest-socket (see pyproject.toml):
any test, or library code it calls, that tries to open an internet socket fails.
"""

import socket
import sys
from typing import Any

import pytest
from presidio_analyzer import LocalRecognizer, RecognizerResult

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import DetectionMethod
from engine.models.registry import (
    KAZAKH_NER,
    MODELS_DIR_ENV,
    ModelNotInstalledError,
    models_dir,
    verify_model_dir,
)
from engine.ocr import OCR_DISABLED_ENV
from engine.paths import HOME_ENV
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.storage.keys import KEY_FILE_ENV

if sys.platform == "win32":
    # Every asyncio event loop makes a pair of connected sockets to wake itself. On Windows
    # they are two TCP sockets on loopback, which pytest-socket would refuse.
    _REAL_SOCKET, _real_pair = socket.socket, socket.socketpair

    def _socketpair(*args: Any, **kwargs: Any) -> Any:
        guarded = socket.socket
        socket.socket = _REAL_SOCKET  # type: ignore[misc]
        try:
            return _real_pair(*args, **kwargs)
        finally:
            socket.socket = guarded  # type: ignore[misc]

    socket.socketpair = _socketpair


class FakeKazakhNer(LocalRecognizer):
    """Stands in for XLM-R in tests that must not depend on the 600 MB model."""

    NAMES = ("Нұрлан Әбдіқадыров", "Айгүл Серікқызы")

    def __init__(self) -> None:
        super().__init__(supported_entities=["PERSON"], supported_language="kk", name="xlmr:fake")

    def load(self) -> None:
        pass

    def versions(self) -> dict[str, str]:
        return {"kk": "fake"}

    def analyze(self, text: str, entities: Any, nlp_artifacts: Any = None) -> list[Any]:
        results = []
        for name in self.NAMES:
            start = text.find(name)
            if start >= 0:
                results.append(
                    RecognizerResult(
                        "PERSON",
                        start,
                        start + len(name),
                        0.9,
                        recognition_metadata={
                            RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                            RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY: True,
                            DETECTION_METHOD_KEY: DetectionMethod.NER.value,
                        },
                    )
                )
        return results


@pytest.fixture(autouse=True)
def _no_ocr_unless_asked(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests behave the same whether or not Tesseract is installed on this machine: the
    real OCR engine is used only by tests marked ``ocr``."""
    if request.node.get_closest_marker("ocr") is None:
        monkeypatch.setenv(OCR_DISABLED_ENV, "1")


# The installed models, found before any test moves the data folder.
_MODELS = models_dir()


@pytest.fixture(autouse=True)
def _private_data_of_the_test(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests never touch the user's data folder or Keychain: the data folder (token,
    mapping store) is the test's own, and the storage key is kept in a file there. A
    test that reaches the system's keychain fails."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setenv(MODELS_DIR_ENV, str(_MODELS))
    monkeypatch.setenv(KEY_FILE_ENV, str(home / "storage-key"))

    import keyring

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a test reached the system keychain")

    monkeypatch.setattr(keyring, "get_keyring", refuse)


@pytest.fixture(scope="session")
def analyzer() -> Analyzer:
    """Analyzer with the real spaCy pipelines and a fake Kazakh NER."""
    return Analyzer(EngineSettings(), kazakh_ner_factory=FakeKazakhNer)


@pytest.fixture(scope="session")
def names_model() -> None:
    """Skips a test that starts the whole engine where the XLM-R model is not installed: on
    a new computer, and in the automatic tests. A damaged model is still a failure."""
    try:
        verify_model_dir(_MODELS / KAZAKH_NER.directory)
    except ModelNotInstalledError:
        pytest.skip("XLM-R NER model not installed (scripts/export_kazakh_ner.py)")
