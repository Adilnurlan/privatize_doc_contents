"""The Python SDK on its own: the server's proof, the token file, proxies, the models
against the API's schemas, and no dependency beyond the standard library."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import sysconfig
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlparse

import privacy_engine_sdk
import pytest
from privacy_engine_sdk import (
    Client,
    EngineUnavailable,
    Entity,
    HandshakeFailed,
    Health,
    JobTimeout,
    TokenError,
    models,
)
from privacy_engine_sdk._token import data_dir, read_token
from privacy_engine_sdk.client import server_proof

from engine.api import schemas
from engine.api.security import server_proof as engine_proof
from engine.core.detection.models import DetectedEntity, ProcessingWarning
from engine.core.document_ir import formatting
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import BlockOrigin, SourceLocation
from engine.core.pipeline.report import DocumentReport
from engine.paths import app_data_dir
from tests.sdk.conftest import free_port

SDK_SOURCE = Path(privacy_engine_sdk.__file__).resolve().parents[1]
TOKEN = "t" * 43
HEALTH = {
    "status": "ok",
    "version": "9.9.9",
    "offline": True,
    "formats": ["text"],
    "entity_types": ["KZ_IIN"],
    "default_entity_types": ["KZ_IIN"],
    "key_store": "file",
    "network_attempts": {},
    "sandboxed": False,
}


class _Fake(BaseHTTPRequestHandler):
    """An engine (or an impostor, when ``token`` is wrong) on loopback that records
    what it was sent."""

    token: ClassVar[str] = TOKEN
    seen: ClassVar[list[tuple[str, str | None]]] = []

    def do_GET(self) -> None:
        url = urlparse(self.path)
        type(self).seen.append((url.path, self.headers.get("Authorization")))
        if url.path == "/api/v1/handshake":
            nonce = parse_qs(url.query)["nonce"][0]
            self._answer({"proof": engine_proof(type(self).token, nonce)})
        elif url.path == "/api/v1/health":
            self._answer({**HEALTH, "added_by_a_newer_engine": 1})
        elif url.path.startswith("/api/v1/jobs/"):
            job = {"id": "j", "kind": "analyze", "status": "running", "stage": "detecting"}
            self._answer({**job, "document_id": "d"})
        else:
            self.send_error(404)

    def _answer(self, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args: Any) -> None:
        pass


@pytest.fixture
def fake() -> Iterator[tuple[int, type[_Fake]]]:
    handler = type("Handler", (_Fake,), {"seen": [], "token": TOKEN})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], handler
    finally:
        server.shutdown()
        server.server_close()


# --- the server proves itself ------------------------------------------------------------


@pytest.mark.enable_socket
def test_the_token_is_sent_only_after_the_proof(fake: tuple[int, type[_Fake]]) -> None:
    port, handler = fake
    health = Client(port, token=TOKEN).health()
    assert health == Health.from_json(HEALTH)
    assert handler.seen[0] == ("/api/v1/handshake", None)
    assert handler.seen[1] == ("/api/v1/health", f"Bearer {TOKEN}")


@pytest.mark.enable_socket
def test_an_impostor_on_the_port_never_gets_the_token(fake: tuple[int, type[_Fake]]) -> None:
    port, handler = fake
    handler.token = "another program's guess, not the token"
    with pytest.raises(HandshakeFailed):
        Client(port, token=TOKEN).health()
    assert handler.seen == [("/api/v1/handshake", None)]


def test_the_proof_is_the_engines() -> None:
    assert server_proof(TOKEN, "n" * 22) == engine_proof(TOKEN, "n" * 22)


@pytest.mark.enable_socket
def test_proxy_settings_are_never_used(
    fake: tuple[int, type[_Fake]], monkeypatch: pytest.MonkeyPatch
) -> None:
    port, handler = fake
    recorder: type[_Fake] = type("Proxy", (_Fake,), {"seen": []})
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), recorder)
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        address = f"http://127.0.0.1:{proxy.server_address[1]}"
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, address)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        assert Client(port, token=TOKEN).health().status == "ok"
    finally:
        proxy.shutdown()
        proxy.server_close()
    assert recorder.seen == []  # the "proxy" heard nothing
    assert len(handler.seen) == 2


@pytest.mark.enable_socket
def test_waiting_for_a_job_has_a_limit(fake: tuple[int, type[_Fake]]) -> None:
    port, _ = fake
    with pytest.raises(JobTimeout):
        Client(port, token=TOKEN).wait("j", timeout=0.3)


@pytest.mark.enable_socket
def test_no_engine_on_the_port() -> None:
    with pytest.raises(EngineUnavailable) as error:
        Client(free_port(), token=TOKEN).health()
    assert error.value.code == "engine_unreachable"


def test_only_loopback_and_real_ports() -> None:
    from privacy_engine_sdk import _http

    assert _http.HOST == "127.0.0.1"
    for port in (0, 65536, "8765"):
        with pytest.raises(ValueError, match="port"):
            Client(port)  # type: ignore[arg-type]


# --- the token file ----------------------------------------------------------------------


def _token_file(home: Path, text: str = TOKEN + "\n", mode: int = 0o600) -> Path:
    path = home / "api-token"
    path.write_text(text, encoding="ascii")
    path.chmod(mode)
    return path


def test_the_token_is_read_from_the_engines_folder(tmp_path: Path) -> None:
    _token_file(tmp_path)
    assert read_token(tmp_path) == TOKEN


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (lambda home: None, "token_missing"),
        (lambda home: _token_file(home, mode=0o644), "token_unsafe"),
        (lambda home: _token_file(home, text="short"), "token_damaged"),
        (lambda home: _token_file(home).write_bytes(b"\xc3\xa9" * 40), "token_damaged"),
        (lambda home: (home / "api-token").mkdir(), "token_unsafe"),
    ],
)
def test_an_unsafe_or_damaged_token_file_is_refused(tmp_path: Path, setup: Any, code: str) -> None:
    setup(tmp_path)
    with pytest.raises(TokenError) as error:
        read_token(tmp_path)
    assert error.value.code == code


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX links")
def test_a_link_in_place_of_the_token_file_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    target = _token_file(elsewhere)
    (tmp_path / "api-token").symlink_to(target)
    with pytest.raises(TokenError) as error:
        read_token(tmp_path)
    assert error.value.code == "token_unreadable"


def test_the_data_folder_is_found_by_the_engines_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRIVACY_ENGINE_HOME", str(tmp_path))
    assert data_dir() == app_data_dir() == tmp_path
    monkeypatch.delenv("PRIVACY_ENGINE_HOME")
    assert data_dir() == app_data_dir()


# --- the models --------------------------------------------------------------------------


def _fields(model: type[Any]) -> set[str]:
    return {f.name for f in dataclasses.fields(model)}


@pytest.mark.parametrize(
    ("sdk", "api"),
    [
        (models.Health, schemas.HealthView),
        (models.Job, schemas.JobView),
        (models.ErrorInfo, schemas.ErrorView),
        (models.DocumentInfo, schemas.DocumentView),
        (models.ProcessingWarning, ProcessingWarning),
        (models.Entity, DetectedEntity),
        (models.Location, SourceLocation),
        (models.Block, schemas.BlockView),
        (models.BlockOrigin, BlockOrigin),
        (models.SavedMapping, schemas.MappingView),
        (models.Restored, schemas.RestoreView),
        (models.Decision, schemas.Decision),
        (models.PageSize, schemas.PageSizeView),
        (models.Place, schemas.PlaceView),
        (models.PageArea, PageArea),
        (models.Formatting, formatting.Formatting),
        (models.BlockFormat, formatting.BlockFormat),
        (models.TextSpan, formatting.TextSpan),
        (models.TextPicture, formatting.Picture),
    ],
)
def test_the_models_have_every_field_of_the_api(sdk: type[Any], api: Any) -> None:
    assert _fields(sdk) == set(api.model_fields)


def test_the_report_has_every_field_and_the_whole_report() -> None:
    assert _fields(models.Report) - {"data"} == set(DocumentReport.model_fields)


def test_unknown_fields_are_ignored_and_values_stay_out_of_repr() -> None:
    entity = Entity.from_json(
        {
            "id": "e1",
            "entity_type": "KZ_IIN",
            "original_text": "900101300123",
            "block_id": "b1",
            "start": 0,
            "end": 12,
            "score": 1.0,
            "language": "ru",
            "location": {"block_id": "b1", "sheet": "Зарплаты", "new_field": 1},
            "detection_method": "pattern_validated",
            "recognizer": "kz_iin",
            "suggested_replacement": "[KZ_IIN_001]",
            "field_of_a_newer_engine": True,
        }
    )
    assert entity.replacement == "[KZ_IIN_001]"
    assert "900101300123" not in repr(entity)
    assert "Зарплаты" not in repr(entity)


# --- no dependency -----------------------------------------------------------------------


def test_the_sdk_needs_the_standard_library_only() -> None:
    code = (
        "import sys, json\n"
        f"sys.path.insert(0, {str(SDK_SOURCE)!r})\n"
        "before = set(sys.modules)\n"
        "import privacy_engine_sdk\n"
        "print(json.dumps(sorted({m.split('.')[0] for m in set(sys.modules) - before})))\n"
    )
    done = subprocess.run(  # noqa: S603 (this interpreter, fixed code)
        [sys.executable, "-I", "-S", "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ.get("PATH", "")},
    )
    loaded = set(json.loads(done.stdout)) - {"privacy_engine_sdk"}
    standard = sys.stdlib_module_names
    assert loaded <= standard, loaded - standard
    # -S: no site-packages at all, so nothing outside the standard library was there.
    assert "site" not in loaded
    assert sysconfig.get_paths()["purelib"] not in done.stdout
