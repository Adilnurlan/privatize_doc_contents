"""``privacy-engine web``: the window in a browser on this computer (ADR 0043).

This process starts the engine as a child, in the operating system's sandbox on macOS as
the desktop application does, and opens the browser; the engine itself starts nothing. It
holds the child's standard input open. A line on it is a code that opens the window once,
and when this process ends, however it ends, the engine stops.

The browser is led to the page by a private file in the data folder. The code is in that
file and not in the address given to the browser's command, which other users can see.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.paths import private_dir, replace_private
from engine.sandbox import ENGINE_PROFILE, process_sandboxed, sandbox_available, sandboxed

__all__ = ["READY", "built_page", "run_web"]

READY = b"ready"
ENTRY_FILE = "web-entry.html"
_STOP_SECONDS = 10


def built_page() -> Path:
    """Where the window is built for a browser: in the project, next to the application."""
    return Path(__file__).resolve().parents[2] / "apps" / "desktop" / "dist-web"


def run_web(*, page: Path, port: int, open_browser: bool, say: Callable[[str], None]) -> int:
    """Serve the window until Ctrl+C; the exit code."""
    folder = private_dir()
    process = subprocess.Popen(  # noqa: S603 (this interpreter, fixed arguments)
        _command(page, port), stdin=subprocess.PIPE, stdout=subprocess.PIPE, **_apart()
    )
    entry = folder / ENTRY_FILE

    def show() -> None:
        code = secrets.token_urlsafe(32)
        address = f"http://127.0.0.1:{port}/#{code}"
        assert process.stdin is not None  # noqa: S101 (a pipe, above)
        process.stdin.write(code.encode() + b"\n")
        process.stdin.flush()
        if open_browser:
            replace_private(entry, _leading_to(address))
            webbrowser.open(entry.as_uri())
        say(f"Open this address if the browser did not (once, within 5 minutes): {address}")

    try:
        assert process.stdout is not None  # noqa: S101 (a pipe, above)
        if process.stdout.readline().strip() != READY:
            return process.wait() or 1  # the engine has said why
        say(f"Privacy Engine: http://127.0.0.1:{port}, on this computer only.")
        if not (process_sandboxed() or sandbox_available()):
            say("This system has no sandbox for the engine: only its own network guard holds.")
        show()
        if sys.stdin is not None and sys.stdin.isatty():
            say("Enter opens the page again, Ctrl+C stops the engine.")
            threading.Thread(target=_on_enter, args=(show,), daemon=True).start()
        while True:  # in turns: Windows does not interrupt an endless wait
            try:
                return process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                continue
    except KeyboardInterrupt:
        return 0
    finally:
        _stop(process)
        entry.unlink(missing_ok=True)


def _command(page: Path, port: int) -> list[str]:
    # -I: nothing from the current folder or the user's own Python settings is imported.
    command = [sys.executable, "-I", "-m", "engine.cli.main", "web-engine"]
    command += ["--port", str(port), "--page", str(page)]
    return sandboxed(command, ENGINE_PROFILE) if sandbox_available() else command


def _apart() -> dict[str, Any]:
    """Ctrl+C in the terminal reaches this process only, which then stops the engine."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _leading_to(address: str) -> str:
    return (
        '<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
        f'<title>Privacy Engine</title><script>location.replace("{address}")</script>'
        f'<noscript><a href="{address}">Privacy Engine</a></noscript>\n'
    )


def _on_enter(show: Callable[[], None]) -> None:
    # Not through sys.stdin: a thread waiting in its buffer would block the exit.
    while os.read(sys.stdin.fileno(), 1024):
        try:
            show()
        except OSError:  # the engine has stopped
            return


def _stop(process: subprocess.Popen[bytes]) -> None:
    for stream in (process.stdin, process.stdout):
        if stream is not None:
            with contextlib.suppress(OSError):  # an engine that is gone reads no more
                stream.close()
    try:
        process.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:  # a document is being read: it is not waited for
        process.kill()
        process.wait()
