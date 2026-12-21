import io
import logging

import pytest

from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.text_builder import build_text_document
from engine.safe_logging import configure_logging

pytestmark = pytest.mark.models

SECRETS = ["Петров Сергей", "900101300126", "s.petrov@mail.kz", "+7 (701) 123-45-67"]
TEXT = "Исполнитель Петров Сергей, ИИН 900101300126, s.petrov@mail.kz, тел. +7 (701) 123-45-67."


def test_debug_logging_never_contains_document_values(analyzer: Analyzer) -> None:
    configure_logging(logging.DEBUG)
    stream = io.StringIO()
    handler = logging.getLogger().handlers[-1]
    handler.setStream(stream)  # type: ignore[attr-defined]
    try:
        result = analyzer.analyze(build_text_document(TEXT))
    finally:
        configure_logging(logging.WARNING)
    assert result.entities
    log = stream.getvalue()
    assert "analysis done" in log
    for secret in SECRETS:
        assert secret not in log


def test_repr_of_results_hides_values(analyzer: Analyzer) -> None:
    result = analyzer.analyze(build_text_document(TEXT))
    rendered = repr(result) + str(result)
    for secret in SECRETS:
        assert secret not in rendered
