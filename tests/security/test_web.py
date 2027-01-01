"""The window in a browser (ADR 0043): the page, the code that works once, the processes."""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import engine.cli.web as command
from engine.api.app import create_app
from engine.api.server import WEB_PORT
from engine.api.service import Engine
from engine.api.web import CODE_SECONDS, Entry, PageNotBuilt, WebWindow, read_page
from engine.ocr import OCR_DISABLED_ENV
from engine.paths import HOME_ENV
from engine.sandbox import SANDBOX_EXEC
from tests.api.helpers import AUTH, BASE, PORT, TOKEN, deterministic
from tests.sdk.conftest import free_port
from tests.system import is_private, needs_links, open_to_everyone

CODE = "c" * 43
OWN = {"Origin": BASE}


def build(folder: Path) -> Path:
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>page</title>", encoding="utf-8")
    (folder / "assets" / "index-1.js").write_text("export {}", encoding="utf-8")
    (folder / "assets" / "index-1.js.map").write_text("{}", encoding="utf-8")
    (folder / "secret.txt").write_text("secret", encoding="utf-8")
    return folder


class Window:
    def __init__(self, folder: Path) -> None:
        self.now = 1000.0
        self.entry = Entry(lambda: self.now)
        self.engine = Engine(deterministic)
        api = create_app(self.engine, token=TOKEN, port=PORT, origins=(BASE,), browser=True)
        app = WebWindow(api, page=read_page(folder), entry=self.entry, token=TOKEN, port=PORT)
        self.client = TestClient(app, base_url=BASE)

    def enter(self, code: str = CODE, **headers: str) -> Any:
        return self.client.post("/enter", content=code, headers={**OWN, **headers})


@pytest.fixture
def window(tmp_path: Path) -> Iterator[Window]:
    made = Window(build(tmp_path / "page"))
    yield made
    made.engine.shutdown()


# --- the page ---------------------------------------------------------------------------


def test_the_page_is_served_with_a_policy_and_without_the_token(window: Window) -> None:
    for path, kind in (("/", "text/html"), ("/assets/index-1.js", "text/javascript")):
        response = window.client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(kind)
        policy = response.headers["content-security-policy"]
        assert "default-src 'none'" in policy
        assert "connect-src 'self'" in policy
        assert "script-src 'self';" in policy
        assert "frame-ancestors 'none'" in policy
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["cross-origin-resource-policy"] == "same-origin"
        assert "access-control-allow-origin" not in response.headers
        assert "set-cookie" not in response.headers
        assert TOKEN not in response.text
    head = window.client.head("/")
    assert (head.status_code, head.content) == (200, b"")


@pytest.mark.parametrize(
    "path",
    [
        "/secret.txt",
        "/index.html",
        "/assets/",
        "/assets/index-1.js.map",
        "/assets/../secret.txt",
        "/assets/%2e%2e/secret.txt",
        "/assets/..%2fsecret.txt",
        "//etc/passwd",
        "/docs",
    ],
)
def test_nothing_but_the_page_is_served(window: Window, path: str) -> None:
    response = window.client.get(path)
    assert response.status_code == 404
    assert "secret" not in response.text


@needs_links
def test_a_link_is_no_part_of_the_page(tmp_path: Path) -> None:
    folder = build(tmp_path / "page")
    (folder / "assets" / "out.js").symlink_to(folder / "secret.txt")
    assert set(read_page(folder)) == {"/", "/assets/index-1.js"}


def test_a_page_that_is_not_built(tmp_path: Path) -> None:
    with pytest.raises(PageNotBuilt):
        read_page(tmp_path)


@pytest.mark.parametrize("host", ["evil.example", "localhost:8765", "127.0.0.1", "127.0.0.1:1"])
def test_other_hosts_get_neither_the_page_nor_the_token(window: Window, host: str) -> None:
    window.entry.allow(CODE)
    assert window.client.get("/", headers={"Host": host}).status_code == 400
    assert window.enter(Host=host).status_code == 400
    assert window.enter().status_code == 200  # the code was not used up


def test_the_page_is_read_only(window: Window) -> None:
    for method in ("POST", "PUT", "DELETE", "OPTIONS"):
        assert window.client.request(method, "/").status_code == 405


# --- the way in --------------------------------------------------------------------------


def test_a_code_gives_the_token_once(window: Window) -> None:
    assert window.enter().status_code == 403  # none was given yet
    window.entry.allow(CODE)
    response = window.enter()
    assert response.json() == {"token": TOKEN}
    assert response.headers["cache-control"] == "no-store"
    again = window.enter()
    assert (again.status_code, again.json()["error"]["code"]) == (403, "bad_code")
    assert TOKEN not in again.text


def test_a_wrong_code_does_not_shut_the_right_one_out(window: Window) -> None:
    window.entry.allow(CODE)
    for wrong in ("", "x", CODE[:-1], CODE + "c", "ы"):
        assert window.enter(wrong).status_code == 403
    assert window.enter("c" * 1000).status_code == 413
    assert window.enter().status_code == 200


def test_a_code_grows_old_and_is_replaced(window: Window) -> None:
    window.entry.allow(CODE)
    window.now += CODE_SECONDS + 1
    assert window.enter().status_code == 403
    window.entry.allow(CODE)
    window.entry.allow("d" * 43)
    assert window.enter().status_code == 403
    assert window.enter("d" * 43).status_code == 200


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "null", "http://127.0.0.1:8764", "http://localhost:8765"]
)
def test_only_the_page_itself_may_send_a_code(window: Window, origin: str) -> None:
    window.entry.allow(CODE)
    assert window.enter(Origin=origin).status_code == 403
    assert window.client.post("/enter", content=CODE).status_code == 403  # and not no one
    assert window.client.get(f"/enter?code={CODE}", headers=OWN).status_code == 405
    assert window.enter().status_code == 200


# --- the API behind it ------------------------------------------------------------------


def test_the_api_is_guarded_as_always(window: Window) -> None:
    assert window.client.get("/api/v1/health").status_code == 401
    assert window.client.get("/api/v1/health", headers=AUTH).status_code == 200
    assert window.client.get("/api/v1/health", headers={**AUTH, **OWN}).status_code == 200
    for origin in ("tauri://localhost", "http://localhost:1420", "https://evil.example"):
        refused = window.client.get("/api/v1/health", headers={**AUTH, "Origin": origin})
        assert refused.status_code == 403
    evil = window.client.get("/api/v1/health", headers={**AUTH, "Host": "evil.example"})
    assert evil.status_code == 400


# --- the command ------------------------------------------------------------------------


def test_the_port_is_not_the_applications() -> None:
    assert WEB_PORT == 8766
    assert command.built_page().parts[-3:] == ("apps", "desktop", "dist-web")


def _hear_ctrl_c() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)


@contextmanager
def started(page: Path, home: Path, *options: str) -> Iterator[tuple[subprocess.Popen[str], int]]:
    """``privacy-engine web`` as a person starts it, without a browser."""
    port = free_port()
    command_line = [sys.executable, "-m", "engine.cli.main", "web", "--no-browser"]
    command_line += ["--port", str(port), "--page", str(page), *options]
    process = subprocess.Popen(  # noqa: S603 (our own interpreter and arguments)
        command_line,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env={**os.environ, HOME_ENV: str(home), OCR_DISABLED_ENV: "1"},
        # Tests started in the background ignore Ctrl+C, and so would what they start.
        preexec_fn=None if sys.platform == "win32" else _hear_ctrl_c,
    )
    try:
        yield process, port
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


def code_of(process: subprocess.Popen[str]) -> str:
    assert process.stderr is not None
    for line in process.stderr:
        if found := re.search(r"http://127\.0\.0\.1:\d+/#(\S+)", line):
            return found.group(1)
    raise AssertionError("no address was printed")


def ask(port: int, method: str, path: str, body: str = "", **headers: str) -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request(method, path, body or None, headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def listening(port: int) -> bool:
    try:
        ask(port, "GET", "/")
    except OSError:
        return False
    return True


def gone(port: int) -> bool:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not listening(port):
            return True
        time.sleep(0.1)
    return False


@pytest.mark.enable_socket
def test_the_command_opens_an_engine_of_its_own(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "api-token").write_text("the application's\n", encoding="ascii")
    with started(build(tmp_path / "page"), home) as (process, port):
        code = code_of(process)
        own = {"Origin": f"http://127.0.0.1:{port}"}
        assert ask(port, "GET", "/")[0] == 200
        status, body = ask(port, "POST", "/enter", code, **own)
        assert status == 200
        token = json.loads(body)["token"]
        status, body = ask(port, "GET", "/api/v1/health", Authorization=f"Bearer {token}", **own)
        health = json.loads(body)
        assert (status, health["offline"]) == (200, True)
        if sys.platform == "darwin" and SANDBOX_EXEC.is_file():
            assert health["sandboxed"] is True
        # The open application keeps its token; this one is in no file.
        assert (home / "api-token").read_text(encoding="ascii") == "the application's\n"
        assert [p.name for p in home.iterdir()] == ["api-token"]
        process.kill()  # also a crash stops the engine
        process.wait()
        assert gone(port)


@pytest.mark.enable_socket
@pytest.mark.skipif(sys.platform == "win32", reason="Ctrl+C is no signal there")
def test_ctrl_c_stops_both_processes(tmp_path: Path) -> None:
    with started(build(tmp_path / "page"), tmp_path / "home") as (process, port):
        code_of(process)
        process.send_signal(signal.SIGINT)
        assert process.wait(timeout=20) == 0
        assert not listening(port)


@pytest.mark.enable_socket
def test_a_taken_port_is_said(tmp_path: Path) -> None:
    from engine.api.server import bind

    page = build(tmp_path / "page")
    held = bind(0)
    try:
        taken = str(held.getsockname()[1])
        with started(page, tmp_path / "home", "--port", taken) as (process, _):
            _, errors = process.communicate(timeout=60)
            assert process.returncode == 1
            assert "cannot listen" in errors
            assert "/#" not in errors
    finally:
        held.close()


@pytest.mark.enable_socket
def test_a_page_that_is_not_built_is_said(tmp_path: Path) -> None:
    with started(tmp_path, tmp_path / "home") as (process, _):
        _, errors = process.communicate(timeout=60)
        assert process.returncode == 1
        assert "not built" in errors


class _Child:
    """An engine that says it is ready, hears codes and stops."""

    def __init__(self, folder: Path) -> None:
        ends = os.pipe()
        os.write(ends[1], b"ready\n")
        os.close(ends[1])
        self.stdout = os.fdopen(ends[0], "rb")
        self.heard = folder / "heard"
        self.stdin = self.heard.open("wb")

    def wait(self, timeout: float | None = None) -> int:
        return 0


def test_the_browser_gets_a_private_file_and_no_code_in_its_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv(HOME_ENV, str(home))
    child = _Child(tmp_path)
    monkeypatch.setattr(command, "sandbox_available", lambda: False)
    monkeypatch.setattr(command.subprocess, "Popen", lambda *_a, **_k: child)
    opened: list[tuple[str, str]] = []

    def browser(address: str) -> bool:
        entry = home / command.ENTRY_FILE
        assert address == entry.as_uri()
        assert is_private(entry)
        opened.append((address, entry.read_text(encoding="utf-8")))
        return True

    monkeypatch.setattr(command.webbrowser, "open", browser)
    said: list[str] = []
    assert command.run_web(page=tmp_path, port=8766, open_browser=True, say=said.append) == 0
    code = child.heard.read_text(encoding="ascii").strip()
    assert len(code) == 43
    ((address, text),) = opened
    assert code not in address
    assert f'location.replace("http://127.0.0.1:8766/#{code}")' in text
    assert any(code in line for line in said)
    assert any("no sandbox" in line for line in said)  # a weaker wall is not kept quiet
    assert list(home.iterdir()) == []  # the file is gone with the engine


@pytest.mark.enable_socket
def test_a_data_folder_others_can_write_to_is_refused(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    open_to_everyone(home, write=True)
    with started(build(tmp_path / "page"), home) as (process, _):
        _, errors = process.communicate(timeout=60)
        assert process.returncode == 1
        assert "writable by others" in errors
