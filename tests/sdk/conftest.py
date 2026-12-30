"""A real engine for the SDK's tests: ``privacy-engine serve`` in a child process, with
its own data folder and a test key file, in the engine's sandbox on macOS (as the
desktop application starts it). Values in the documents are invented.

``PRIVACY_ENGINE_TEST_PYTHON`` names another interpreter for that engine: the packaged
engine of a built application (``…/Resources/engine/bin/python3``, ADR 0027), so the
SDKs are tested against what ships."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from engine.models.registry import MODELS_DIR_ENV, models_dir
from engine.ocr import OCR_DISABLED_ENV
from engine.sandbox import ENGINE_PROFILE, SANDBOX_EXEC
from engine.storage.keys import KEY_FILE_ENV
from engine.windows import SYSTEM_ENV

ENGINE_PYTHON = Path(os.environ.get("PRIVACY_ENGINE_TEST_PYTHON") or sys.executable)


@dataclass(frozen=True)
class Server:
    port: int
    home: Path
    documents: Path
    process: subprocess.Popen[bytes]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def start_engine(home: Path, documents: Path, port: int) -> subprocess.Popen[bytes]:
    command = [
        # As the desktop application starts the packaged engine.
        str(ENGINE_PYTHON),
        "-I",
        "-B",
        "-m",
        "engine.cli.main",
        "serve",
        "--port",
        str(port),
        "--allow-dir",
        str(documents),
        "--exit-with-stdin",
    ]
    if sys.platform == "darwin" and SANDBOX_EXEC.is_file():
        command = [str(SANDBOX_EXEC), "-p", ENGINE_PROFILE, *command]
    env = {
        **SYSTEM_ENV,
        "USERPROFILE": str(home),  # Windows' HOME
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "PRIVACY_ENGINE_HOME": str(home),
        MODELS_DIR_ENV: str(models_dir()),
        KEY_FILE_ENV: str(home / "storage-key"),
        OCR_DISABLED_ENV: "1",
    }
    return subprocess.Popen(  # noqa: S603 (the engine's interpreter, fixed arguments)
        command,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_engine(process: subprocess.Popen[bytes]) -> None:
    if process.stdin:
        process.stdin.close()  # the engine stops when its standard input closes
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:  # pragma: no cover
        process.kill()
        process.wait()


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    home = tmp_path_factory.mktemp("sdk-engine-home")
    home.chmod(0o700)
    documents = tmp_path_factory.mktemp("sdk-documents")
    port = free_port()
    process = start_engine(home, documents, port)
    deadline = time.monotonic() + 60
    while not (home / "api-token").exists():
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("the engine did not start")
        time.sleep(0.1)
    try:
        yield Server(port, home, documents, process)
    finally:
        stop_engine(process)
