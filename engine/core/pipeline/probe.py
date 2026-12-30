"""Reading a document first in a child process with hard limits (ADR 0023).

A small file can be built to exhaust the computer when read: a PDF stream that
inflates a thousandfold, an image that declares billions of pixels, a structure that
makes a parser loop. Limits inside the engine (sizes, counts, ratios) catch the known
shapes; this probe catches the rest. Before the engine reads a file of any format, a
child process (:mod:`engine.probe_worker`) reads it the same way, without OCR or
models. The child is killed when it runs longer than :data:`DEFAULT_SECONDS` or uses
more memory than :data:`DEFAULT_MEMORY_MB`, and when it crashes the document is refused
too: the same crash inside the engine would stop it.

Plain text and CSV are probed too: their readers are linear, but a CSV of a million
one-character cells (2 MB) becomes a million blocks, gigabytes of memory.

Limits can be changed with ``PRIVACY_ENGINE_PROBE_SECONDS`` and
``PRIVACY_ENGINE_PROBE_MEMORY_MB``. Memory is watched on macOS (the process's physical
footprint), Linux (resident size) and Windows (its private memory); elsewhere only time is
limited.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache

from engine import windows
from engine.core.document_ir.models import DocumentFormat
from engine.parsers.base import DocumentError, SourceFile
from engine.sandbox import sandbox_available, sandboxed

__all__ = [
    "DEFAULT_MEMORY_MB",
    "DEFAULT_SECONDS",
    "PROBED_FORMATS",
    "DocumentTooComplex",
    "ProbeLimits",
    "memory_of",
    "probe",
    "start_reader",
    "watched",
]

DEFAULT_SECONDS = 60
DEFAULT_MEMORY_MB = 2048
SECONDS_ENV = "PRIVACY_ENGINE_PROBE_SECONDS"
MEMORY_ENV = "PRIVACY_ENGINE_PROBE_MEMORY_MB"
PROBED_FORMATS = frozenset(DocumentFormat)
_POLL_SECONDS = 0.02
_WATCH_SECONDS = 0.05
_SUFFIX = re.compile(r"\.[a-z0-9]{1,5}")


class DocumentTooComplex(DocumentError):
    """Reading the document went past a limit, or its reader crashed: not processed."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason  # "time", "memory" or "crash"


@dataclass(frozen=True, slots=True)
class ProbeLimits:
    seconds: float = DEFAULT_SECONDS
    memory_mb: int = DEFAULT_MEMORY_MB

    @classmethod
    def from_environment(cls) -> ProbeLimits:
        return cls(
            seconds=_positive(SECONDS_ENV, DEFAULT_SECONDS),
            memory_mb=int(_positive(MEMORY_ENV, DEFAULT_MEMORY_MB)),
        )


def _positive(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        number = float(value)
    except ValueError:
        return default
    return number if number > 0 else default


def probe(
    source: SourceFile, document_format: DocumentFormat, limits: ProbeLimits | None = None
) -> None:
    """Raises :class:`DocumentTooComplex` when reading ``source`` goes past a limit."""
    if document_format not in PROBED_FORMATS:
        return
    limits = limits or ProbeLimits.from_environment()
    try:
        child = _start(_command(document_format, source.suffix))
    except OSError as error:
        raise DocumentTooComplex(
            "crash", "the document cannot be checked: its reader could not be started"
        ) from error
    try:
        _watch(child, source.data, limits)
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                stream.close()


def _command(document_format: DocumentFormat, suffix: str) -> list[str]:
    # The file name is not passed on (it may name a person): only a plain suffix.
    plain = suffix if _SUFFIX.fullmatch(suffix) else ""
    return _module("engine.probe_worker", document_format.value, plain)


def _module(module: str, *arguments: str) -> list[str]:
    # -B: nothing is written next to the engine's code (in the application it is signed).
    command = [sys.executable, "-I", "-B", "-m", module, *arguments]
    return sandboxed(command) if sandbox_available() else command


def _start(command: list[str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 (fixed arguments, no shell)
        command,
        executable=_real_interpreter(command[0]),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_child_environment(),
        creationflags=windows.NO_WINDOW,
    )


def _real_interpreter(program: str) -> str | None:
    """On Windows, the ``python.exe`` of a virtual environment only starts the real one as
    a process of its own, and the limits would watch the wrong one. The real one is started
    under the other's name, by which it finds the environment."""
    if sys.platform == "win32" and program == sys.executable:
        real: str = getattr(sys, "_base_executable", program)
        return real
    return None


def _child_environment() -> dict[str, str]:
    if sys.platform == "win32":
        return {**windows.SYSTEM_ENV, "LC_ALL": "C.UTF-8"}
    return {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}


def start_reader(module: str, *arguments: str) -> subprocess.Popen[bytes]:
    """Start an engine module as a child that reads a document given on its stdin:
    sandboxed where that is possible, without the environment."""
    return _start(_module(module, *arguments))


@contextlib.contextmanager
def watched(
    child: subprocess.Popen[bytes], seconds: float, memory: int
) -> Iterator[Callable[[], None]]:
    """Kill the child when the block takes too long, or the child too many bytes of memory.
    Gives a function that starts the time anew."""
    done = threading.Event()
    started = time.monotonic()

    def again() -> None:
        nonlocal started
        started = time.monotonic()

    def watch() -> None:
        while not done.wait(_WATCH_SECONDS):
            used = memory_of(child.pid)
            if time.monotonic() - started > seconds or (used is not None and used > memory):
                child.kill()
                return

    watcher = threading.Thread(target=watch, name="child-watch", daemon=True)
    watcher.start()
    try:
        yield again
    finally:
        done.set()
        watcher.join()


def _watch(child: subprocess.Popen[bytes], data: bytes, limits: ProbeLimits) -> None:
    stdin, stdout = child.stdin, child.stdout
    if stdin is None or stdout is None:  # pragma: no cover (both are pipes)
        raise DocumentTooComplex("crash", "the document's reader has no pipes")

    def feed() -> None:
        # The child may end early: its exit says how.
        with contextlib.suppress(OSError):
            stdin.write(data)
            stdin.close()

    writer = threading.Thread(target=feed, name="probe-feed", daemon=True)
    writer.start()
    started = time.monotonic()
    limit_bytes = limits.memory_mb * 2**20
    while child.poll() is None:
        if time.monotonic() - started > limits.seconds:
            child.kill()
            raise DocumentTooComplex(
                "time",
                f"reading the document took longer than {limits.seconds:g} s; it may be "
                "built to exhaust the computer, and was not processed",
            )
        used = memory_of(child.pid)
        if used is not None and used > limit_bytes:
            child.kill()
            raise DocumentTooComplex(
                "memory",
                f"reading the document needed more than {limits.memory_mb} MiB of memory; "
                "it may be built to exhaust the computer, and was not processed",
            )
        time.sleep(_POLL_SECONDS)
    writer.join(timeout=5)
    answer = stdout.read(64)
    if child.returncode != 0 or answer != b"done\n":
        raise DocumentTooComplex(
            "crash", "the document's reader stopped unexpectedly on it; it was not processed"
        )


def memory_of(pid: int) -> int | None:
    """The process's memory in bytes, where this system can tell."""
    if sys.platform == "darwin":
        return _darwin_footprint(pid)
    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/statm", encoding="ascii") as handle:
                return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            return None
    if sys.platform == "win32":
        return windows.memory_of(pid)
    return None


class _RusageInfoV0(ctypes.Structure):
    _fields_ = [
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
    ]


@cache
def _libproc() -> ctypes.CDLL | None:
    path = ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"
    try:
        library = ctypes.CDLL(path, use_errno=True)
    except OSError:
        return None
    library.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    library.proc_pid_rusage.restype = ctypes.c_int
    return library


def _darwin_footprint(pid: int) -> int | None:
    """Physical footprint: resident plus compressed memory, as Activity Monitor shows."""
    library = _libproc()
    if library is None:
        return None
    info = _RusageInfoV0()
    if library.proc_pid_rusage(pid, 0, ctypes.byref(info)) != 0:  # RUSAGE_INFO_V0
        return None
    return int(info.ri_phys_footprint)
