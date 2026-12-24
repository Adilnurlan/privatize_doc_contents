"""The macOS sandbox for programs that read untrusted data: no network, no file writes.

Used for Tesseract (ADR 0018) and for the probe that reads a document first
(:mod:`engine.core.pipeline.probe`, ADR 0023). Results go through pipes, so a program
in the sandbox needs to write nothing. Other systems have no such sandbox: the programs
run without it, and :func:`sandbox_available` says so.
"""

from __future__ import annotations

import subprocess
import sys
from functools import cache
from pathlib import Path

__all__ = ["SANDBOX_EXEC", "SANDBOX_PROFILE", "sandbox_available", "sandboxed"]

SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
# No network, no writes except to /dev/null.
SANDBOX_PROFILE = (
    "(version 1)(allow default)(deny network*)"
    '(deny file-write* (require-not (literal "/dev/null")))'
)


@cache
def sandbox_available() -> bool:
    """Whether programs can be run in the sandbox here. A process that is itself
    sandboxed cannot start another sandbox."""
    if sys.platform != "darwin" or not SANDBOX_EXEC.is_file():
        return False
    try:
        probe = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            [str(SANDBOX_EXEC), "-p", SANDBOX_PROFILE, "/usr/bin/true"],
            capture_output=True,
            timeout=30,
            check=False,
            env={},
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def sandboxed(command: list[str]) -> list[str]:
    """The command, run in the sandbox (it replaces itself with the command: same pid)."""
    return [str(SANDBOX_EXEC), "-p", SANDBOX_PROFILE, *command]
