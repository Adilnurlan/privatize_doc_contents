"""The operating system's wall: the engine's sandbox profile (ADR 0024)."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from engine.sandbox import ENGINE_PROFILE, SANDBOX_EXEC, process_sandboxed, sandbox_available

ROOT = Path(__file__).resolve().parents[2]
ENGINE_RS = ROOT / "apps" / "desktop" / "src-tauri" / "src" / "engine.rs"

macos = pytest.mark.skipif(
    sys.platform != "darwin" or not SANDBOX_EXEC.is_file(), reason="macOS sandbox-exec"
)

_WALLS = (
    "import json\n"
    "from engine.evaluation.network_walls import check_walls\n"
    "from engine.sandbox import process_sandboxed\n"
    "print(json.dumps({'sandboxed': process_sandboxed(),"
    " 'walls': {c.name: c.passed for c in check_walls()}}))\n"
)


def _rust_profile() -> str:
    source = ENGINE_RS.read_text(encoding="utf-8")
    match = re.search(r"pub const ENGINE_PROFILE: &str = concat!\((.*?)\);", source, re.S)
    assert match, "ENGINE_PROFILE not found in engine.rs"
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"', match.group(1))
    return "".join(part.replace('\\"', '"') for part in parts)


def _in_sandbox(profile: str) -> dict[str, object]:
    done = subprocess.run(  # noqa: S603 (fixed arguments)
        [str(SANDBOX_EXEC), "-p", profile, sys.executable, "-I", "-c", _WALLS],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    result: dict[str, object] = json.loads(done.stdout)
    return result


def test_the_desktop_application_starts_the_engine_in_the_same_profile() -> None:
    assert _rust_profile() == ENGINE_PROFILE


def test_the_profile_denies_the_network_but_loopback_listening() -> None:
    assert "(deny network*)" in ENGINE_PROFILE
    allowed = re.findall(r"\(allow (network-[a-z]+)", ENGINE_PROFILE)
    assert allowed == ["network-bind", "network-inbound"]
    assert ENGINE_PROFILE.count('(local ip "localhost:*")') == 2
    assert '(deny mach-lookup (global-name "com.apple.dnssd.service"))' in ENGINE_PROFILE


def test_tests_do_not_run_in_a_sandbox() -> None:
    # The suite itself is not sandboxed: checks below start one.
    assert not process_sandboxed()


@macos
def test_every_wall_holds_inside_the_engine_profile() -> None:
    result = _in_sandbox(ENGINE_PROFILE)
    assert result["sandboxed"] is True
    walls = result["walls"]
    assert isinstance(walls, dict)
    assert len(walls) == 8
    assert all(walls.values()), walls


@macos
def test_the_checks_find_a_resolver_left_open() -> None:
    # The hole found while writing the profile: the system's resolver is reached over a
    # Unix socket and a Mach service, and would send DNS queries for the engine.
    leaky = (
        ENGINE_PROFILE.replace('(deny mach-lookup (global-name "com.apple.dnssd.service"))', "")
        + "(allow network-outbound (remote unix-socket))"
    )
    walls = _in_sandbox(leaky)["walls"]
    assert isinstance(walls, dict)
    assert walls["name resolver, Unix socket"] is False
    assert walls["name resolver, Mach service"] is False
    assert walls["TCP over IPv4"] is True


@macos
def test_tools_started_by_a_sandboxed_engine_say_so() -> None:
    # A sandboxed process cannot start another sandbox: Tesseract and the probe then run
    # in the engine's own.
    code = (
        "from engine.sandbox import sandbox_available, process_sandboxed\n"
        "print(sandbox_available(), process_sandboxed())\n"
    )
    done = subprocess.run(  # noqa: S603 (fixed arguments)
        [str(SANDBOX_EXEC), "-p", ENGINE_PROFILE, sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert done.stdout.split() == ["False", "True"]
    assert sandbox_available()


def _get(port: int, token: str, path: str, body: dict[str, object] | None = None) -> Any:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=30) as answer:
        return json.loads(answer.read())


@macos
@pytest.mark.models
@pytest.mark.enable_socket
@pytest.mark.usefixtures("names_model")
def test_the_engine_serves_from_its_sandbox_as_the_application_starts_it(
    tmp_path: Path,
) -> None:
    """The desktop application's launch (engine.rs): ``sandbox-exec -p ENGINE_PROFILE
    privacy-engine serve``. The window, outside, reaches it over loopback; the engine
    does its work and the guard refuses nothing. scripts/verify_offline.sh is the long
    version."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    documents = tmp_path / "documents"
    documents.mkdir()
    source = documents / "note.txt"
    source.write_text("ИИН 900101300123, почта test.person@example.kz\n", encoding="utf-8")
    engine = Path(sys.executable).with_name("privacy-engine")
    server = subprocess.Popen(  # noqa: S603 (fixed arguments)
        [
            str(SANDBOX_EXEC),
            "-p",
            ENGINE_PROFILE,
            str(engine),
            "serve",
            "--port",
            str(port),
            "--allow-dir",
            str(documents),
            "--exit-with-stdin",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        token_file = Path(os.environ["PRIVACY_ENGINE_HOME"]) / "api-token"
        deadline = time.monotonic() + 60
        health = None
        while health is None and time.monotonic() < deadline:
            try:
                health = _get(port, token_file.read_text(encoding="utf-8").strip(), "/health")
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        assert health is not None, "the sandboxed engine did not start"
        assert health["sandboxed"] is True
        assert health["offline"] is True
        token = token_file.read_text(encoding="utf-8").strip()
        accepted = _get(
            port,
            token,
            "/process",
            {
                "path": str(source),
                "output_path": str(documents / "out.txt"),
                "entities": ["KZ_IIN", "EMAIL_ADDRESS"],
            },
        )
        while (job := _get(port, token, f"/jobs/{accepted['job_id']}"))["status"] not in (
            "succeeded",
            "failed",
        ):
            assert time.monotonic() < deadline + 120
            time.sleep(0.2)
        assert job["status"] == "succeeded", job
        assert job["verified"] is True
        assert "900101300123" not in (documents / "out.txt").read_text(encoding="utf-8")
        assert _get(port, token, "/health")["network_attempts"] == {}
    finally:
        assert server.stdin is not None
        server.stdin.close()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:  # pragma: no cover
            server.kill()
            server.wait()


def test_the_offline_check_never_asks_for_the_sockets_of_no_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lsof`` given no process lists the sockets of the whole computer."""
    from scripts import verify_offline

    asked: list[str] = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if command[0] == verify_offline.LSOF:
            asked.append(command[-1])
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(verify_offline.subprocess, "run", run)
    sampler = verify_offline.Sampler()
    sampler.sample()  # as when a run has just ended
    assert (sampler.samples, asked) == (0, [])
    sampler.roots = {123}
    sampler.sample()
    assert (sampler.samples, asked) == (1, ["123"])
