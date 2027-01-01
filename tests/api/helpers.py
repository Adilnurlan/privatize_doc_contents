"""A local API over a temporary folder, with deterministic recognizers only."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi.testclient import TestClient

from engine.api.app import create_app
from engine.api.security import PathPolicy
from engine.api.service import Engine
from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer

TOKEN = "t" * 43
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TEXT = (
    "Клиент: Ким А.В., ИИН 900101300126, тел. 8 701 123 45 67.\n"
    "ТОО «Альфа Плюс» оплатит. Сервер 10.0.0.5.\n"
)
VALUES = ("Ким А.В.", "900101300126", "8 701 123 45 67", "Альфа Плюс", "10.0.0.5")


def deterministic(settings: EngineSettings) -> Analyzer:
    return Analyzer(
        settings.model_copy(update={"ner_languages": frozenset()}), kazakh_ner_factory=None
    )


@dataclass
class Api:
    client: TestClient
    root: Path
    engine: Engine

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self.client.post(f"/api/v1{path}", json=body, headers=AUTH)

    def get(self, path: str) -> Any:
        return self.client.get(f"/api/v1{path}", headers=AUTH)

    def upload(self, name: str, data: bytes, **options: Any) -> Any:
        """As a browser sends a file (ADR 0043)."""
        document = quote(json.dumps({"name": name, **options}, ensure_ascii=False))
        return self.client.post(
            "/api/v1/upload",
            content=data,
            headers={**AUTH, "X-Document": document, "Content-Type": "application/octet-stream"},
        )

    def uploaded(self, name: str = "a.txt", text: str = TEXT) -> str:
        accepted = self.upload(name, text.encode()).json()
        assert self.wait(accepted["job_id"])["status"] == "succeeded"
        return accepted["document_id"]

    def wait(self, job_id: str, timeout: float = 30.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.get(f"/jobs/{job_id}").json()
            if job["status"] in ("succeeded", "failed"):
                return job
            time.sleep(0.02)
        raise AssertionError("job did not finish")

    def analyzed(self, name: str = "a.txt", text: str = TEXT) -> str:
        (self.root / name).write_text(text, encoding="utf-8")
        accepted = self.post("/analyze", {"path": str(self.root / name)}).json()
        assert self.wait(accepted["job_id"])["status"] == "succeeded"
        return accepted["document_id"]


def make_api(root: Path) -> Api:
    root.mkdir(parents=True, exist_ok=True)
    engine = Engine(deterministic)
    app = create_app(
        engine,
        token=TOKEN,
        port=PORT,
        paths=PathPolicy((root,), denied=(root / "appdata",)),
        origins=("tauri://localhost", "http://localhost:1420"),
    )
    return Api(TestClient(app, base_url=BASE), root.resolve(), engine)


def make_browser_api(root: Path) -> Api:
    """The API of ``privacy-engine web``: documents are sent, no paths are taken."""
    root.mkdir(parents=True, exist_ok=True)
    engine = Engine(deterministic)
    app = create_app(engine, token=TOKEN, port=PORT, origins=(BASE,), browser=True)
    return Api(TestClient(app, base_url=BASE), root.resolve(), engine)
