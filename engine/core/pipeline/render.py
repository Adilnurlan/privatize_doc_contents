"""Pictures of a document's pages, for the review (ADR 0028).

Pages are drawn in a child process (:mod:`engine.render_worker`), as the probe reads
documents (ADR 0023): drawing runs more of MuPDF than reading does, on a file nobody
checked, and a crash there must not stop the engine. MuPDF is not thread safe either.

There is one child, for the document asked for last. It holds the document in memory and
draws one page at a time; it is stopped when it goes past a limit, when another document
is asked for, when its document is closed, and after :data:`IDLE_SECONDS` without a
request. Pictures hold what the document says: they are never kept or logged here.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from uuid import UUID

from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.probe import DEFAULT_MEMORY_MB, memory_of, start_reader
from engine.parsers.base import SourceFile

__all__ = ["MAX_WIDTH", "MIN_WIDTH", "PageNotDrawn", "PageRenderer"]

MIN_WIDTH, MAX_WIDTH = 100, 3000
PAGE_SECONDS = 30.0
IDLE_SECONDS = 120.0
_POLL_SECONDS = 0.05
_MAX_ANSWER = 200_000_000


class PageNotDrawn(RuntimeError):
    """The page could not be drawn, or drawing it went past a limit."""


class PageRenderer:
    def __init__(
        self,
        *,
        seconds: float = PAGE_SECONDS,
        memory_mb: int = DEFAULT_MEMORY_MB,
        idle_seconds: float = IDLE_SECONDS,
    ) -> None:
        self._seconds = seconds
        self._memory = memory_mb * 2**20
        self._idle_seconds = idle_seconds
        self._lock = threading.Lock()  # one page at a time
        self._child: tuple[UUID, subprocess.Popen[bytes]] | None = None
        self._idle: threading.Timer | None = None

    def page(
        self,
        document_id: UUID,
        source: SourceFile,
        document_format: DocumentFormat,
        number: int,
        width: int,
    ) -> bytes:
        """A JPEG of page ``number`` (from 1) as shown, ``width`` pixels wide."""
        width = min(max(width, MIN_WIDTH), MAX_WIDTH)
        with self._lock:
            if self._idle is not None:
                self._idle.cancel()
            child = self._child_for(document_id)
            new = child is None
            if child is None:
                child = self._start(document_id, document_format)
            try:
                with self._watched(child):
                    if new:
                        _write(child, len(source.data).to_bytes(8, "big"), source.data)
                    _write(child, f"{number} {width}\n".encode("ascii"))
                    picture = _answer(child)
            except OSError as error:
                self._stop()
                raise PageNotDrawn("drawing the page stopped") from error
            self._idle = threading.Timer(self._idle_seconds, self._rest)
            self._idle.daemon = True
            self._idle.start()
        if not picture:
            raise PageNotDrawn("the page cannot be drawn")
        return picture

    def forget(self, document_id: UUID) -> None:
        """The document is closed: its child ends, even in the middle of a page."""
        current = self._child
        if current is not None and current[0] == document_id:
            current[1].kill()

    def close(self) -> None:
        current, idle = self._child, self._idle
        if idle is not None:
            idle.cancel()
        if current is not None:
            current[1].kill()

    def _child_for(self, document_id: UUID) -> subprocess.Popen[bytes] | None:
        if self._child is None:
            return None
        key, child = self._child
        if key == document_id and child.poll() is None:
            return child
        self._stop()
        return None

    def _start(self, document_id: UUID, document_format: DocumentFormat) -> subprocess.Popen[bytes]:
        try:
            child = start_reader("engine.render_worker", document_format.value)
        except OSError as error:
            raise PageNotDrawn("the program that draws pages could not be started") from error
        self._child = (document_id, child)
        return child

    def _rest(self) -> None:
        with self._lock:
            self._stop()

    def _stop(self) -> None:
        current, self._child = self._child, None
        if current is None:
            return
        child = current[1]
        child.kill()
        child.wait()
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                with suppress(OSError):  # what was left to write goes nowhere
                    stream.close()

    @contextmanager
    def _watched(self, child: subprocess.Popen[bytes]) -> Iterator[None]:
        """Kill the child when the block takes too long, or the child too much memory."""
        done = threading.Event()

        def watch() -> None:
            deadline = time.monotonic() + self._seconds
            while not done.wait(_POLL_SECONDS):
                used = memory_of(child.pid)
                if time.monotonic() > deadline or (used is not None and used > self._memory):
                    child.kill()
                    return

        watcher = threading.Thread(target=watch, name="page-watch", daemon=True)
        watcher.start()
        try:
            yield
        finally:
            done.set()
            watcher.join()


def _write(child: subprocess.Popen[bytes], *parts: bytes) -> None:
    if child.stdin is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    for part in parts:
        child.stdin.write(part)
    child.stdin.flush()


def _answer(child: subprocess.Popen[bytes]) -> bytes:
    if child.stdout is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    header = child.stdout.read(8)
    size = int.from_bytes(header, "big")
    if len(header) < 8 or size > _MAX_ANSWER:
        raise OSError("the child ended")
    picture = child.stdout.read(size)
    if len(picture) < size:
        raise OSError("the child ended")
    return picture
