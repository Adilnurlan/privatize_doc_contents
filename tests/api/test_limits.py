"""Documents past the engine's limits, through the local API (ADR 0023)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from engine.core.pipeline import probe as probe_module
from tests.api.helpers import Api, make_api


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Api]:
    made = make_api(tmp_path / "docs")
    yield made
    made.engine.shutdown()


def _analyze(api: Api, name: str, data: bytes) -> dict:  # type: ignore[type-arg]
    (api.root / name).write_bytes(data)
    accepted = api.post("/analyze", {"path": str(api.root / name)})
    assert accepted.status_code == 202
    return api.wait(accepted.json()["job_id"])


def test_a_document_past_the_probe_limits_is_refused(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    monkeypatch.setattr(probe_module, "_command", lambda *_: sleeper)
    monkeypatch.setenv(probe_module.SECONDS_ENV, "0.5")
    job = _analyze(api, "bomb.txt", "Ким А.В., ИИН 900101300126".encode())
    assert job["status"] == "failed"
    assert job["error"]["code"] == "document_too_complex"
    assert "900101300126" not in str(job)


def test_detection_past_its_time_limit_is_refused(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRIVACY_ENGINE_DETECTION_SECONDS", "0.000001")
    job = _analyze(api, "slow.txt", "Ким А.В., ИИН 900101300126".encode())
    assert job["status"] == "failed"
    assert job["error"]["code"] == "analysis_too_long"


def test_a_normal_document_is_probed_and_read(api: Api) -> None:
    job = _analyze(api, "a.txt", "Ким А.В., ИИН 900101300126".encode())
    assert job["status"] == "succeeded"
