"""The macOS sandbox (``sandbox-exec``): network access denied by the kernel.

Two profiles:

* :data:`SANDBOX_PROFILE` is for programs that read untrusted data: no network and no
  file writes. It is used for Tesseract (ADR 0018) and for the probe that reads a
  document first (ADR 0023). Their results go through pipes.
* :data:`ENGINE_PROFILE` is for the whole engine (ADR 0024): the desktop application
  starts it in this one, and ``scripts/verify_offline.sh`` runs the checks in it.
  - It may listen and answer on loopback, and write files.
  - Every other network operation is denied, connecting to loopback too: a proxy on
    this computer cannot relay for it.
  - So is the system's name resolver: it is reached over a Unix socket and a Mach
    service, and it would send a DNS query on the engine's behalf.

A sandboxed process cannot start another sandbox. Inside the engine's sandbox, Tesseract
and the probe run in the engine's own, which already denies the network
(:func:`process_sandboxed`). Other systems have no such sandbox:
:func:`sandbox_available` says so.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from functools import cache
from pathlib import Path

__all__ = [
    "ENGINE_PROFILE",
    "SANDBOX_EXEC",
    "SANDBOX_PROFILE",
    "process_sandboxed",
    "sandbox_available",
    "sandboxed",
]

SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
# No network, no writes except to /dev/null.
SANDBOX_PROFILE = (
    "(version 1)(allow default)(deny network*)"
    '(deny file-write* (require-not (literal "/dev/null")))'
)
# Loopback only. Kept the same as ENGINE_PROFILE in apps/desktop/src-tauri/src/engine.rs
# (a test compares them).
ENGINE_PROFILE = (
    "(version 1)(allow default)(deny network*)"
    '(allow network-bind (local ip "localhost:*"))'
    '(allow network-inbound (local ip "localhost:*"))'
    '(deny mach-lookup (global-name "com.apple.dnssd.service"))'
)


@cache
def process_sandboxed() -> bool:
    """Whether the kernel denies this process outbound network: it runs in a macOS
    sandbox whose profile denies ``network-outbound``, as both profiles here do."""
    if sys.platform != "darwin":
        return False
    try:
        library = ctypes.CDLL("/usr/lib/libSystem.dylib")
        check = library.sandbox_check
    except (OSError, AttributeError):
        return False
    check.restype = ctypes.c_int
    check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    # 1: the operation is denied. 0 (SANDBOX_FILTER_NONE): no filter, so the answer
    # is for outbound network to anywhere.
    return bool(check(os.getpid(), b"network-outbound", 0) == 1)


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


def sandboxed(command: list[str], profile: str = SANDBOX_PROFILE) -> list[str]:
    """The command, run in the sandbox (it replaces itself with the command: same pid)."""
    return [str(SANDBOX_EXEC), "-p", profile, *command]
