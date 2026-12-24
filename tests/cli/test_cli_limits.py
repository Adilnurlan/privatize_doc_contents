"""Documents past the engine's limits, through the CLI (ADR 0023)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.cli.main import EXIT_ERROR, app
from engine.core.pipeline import probe as probe_module
from engine.offline import unblock_network
from tests.conftest import FakeKazakhNer

pytestmark = pytest.mark.models

TEXT = "Договор с Иваном Петровым, ИИН 900101300126.\n"  # invented


@pytest.fixture(autouse=True)
def _fake_kazakh_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr("engine.core.detection.analyzer.default_kazakh_ner_factory", FakeKazakhNer)
    yield
    unblock_network()


@pytest.fixture
def doc(tmp_path: Path) -> Path:
    path = tmp_path / "contract.txt"
    path.write_text(TEXT, encoding="utf-8")
    return path


def test_a_document_past_the_probe_limits_writes_nothing(
    doc: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    monkeypatch.setattr(probe_module, "_command", lambda *_: sleeper)
    monkeypatch.setenv(probe_module.SECONDS_ENV, "0.5")
    r = CliRunner().invoke(app, ["process", str(doc), "-o", str(tmp_path / "out.txt")])
    assert r.exit_code == EXIT_ERROR
    assert "longer than 0.5 s" in r.output
    assert sorted(p.name for p in tmp_path.iterdir()) == ["contract.txt"]


def test_detection_past_its_time_limit_writes_nothing(
    doc: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRIVACY_ENGINE_DETECTION_SECONDS", "0.000001")
    r = CliRunner().invoke(app, ["analyze", str(doc)])
    assert r.exit_code == EXIT_ERROR
    assert "detection took longer" in r.output
    assert "900101300126" not in r.output
    assert sorted(p.name for p in tmp_path.iterdir()) == ["contract.txt"]
