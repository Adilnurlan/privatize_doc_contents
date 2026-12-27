"""Pictures of a document's pages, for the review (ADR 0028).

Pages are drawn in a child process (:mod:`engine.render_worker`), as the probe reads
documents (ADR 0023): drawing runs more of MuPDF than reading does, on a file nobody
checked, and a crash there must not stop the engine. MuPDF is not thread safe either.

The page *after* is drawn from the document with the replacements and areas of the review
applied to that page by the export's own code, in the child. It shows what the export would
write; only the export checks it. A scanned page needs its OCR reading for that: the child
asks for it here, where the analysis left it (:func:`engine.ocr.default_ocr`).

There is one child, for the document asked for last. It holds the document in memory and
draws one page at a time; it is stopped when it goes past a limit, when another document
is asked for, when its document is closed, and after :data:`IDLE_SECONDS` without a
request. Pictures hold what the document says: they are never kept or logged here.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict
from typing import Any
from uuid import UUID

from engine.core.anonymization.plan import ReplacementPlan
from engine.core.document_ir.models import BlockKind, DocumentFormat, DocumentIR
from engine.core.pipeline.probe import DEFAULT_MEMORY_MB, memory_of, start_reader
from engine.ocr import OcrError, OcrSource, default_ocr
from engine.parsers.base import SourceFile

__all__ = ["MAX_WIDTH", "MIN_WIDTH", "PageNotDrawn", "PageRenderer"]

MIN_WIDTH, MAX_WIDTH = 100, 3000
PAGE_SECONDS = 30.0
IDLE_SECONDS = 120.0
_POLL_SECONDS = 0.05
_MAX_ANSWER = 200_000_000
_MAX_READINGS = 500  # images of one page read with OCR


class PageNotDrawn(RuntimeError):
    """The page could not be drawn, or drawing it went past a limit."""


class PageRenderer:
    def __init__(
        self,
        *,
        seconds: float = PAGE_SECONDS,
        memory_mb: int = DEFAULT_MEMORY_MB,
        idle_seconds: float = IDLE_SECONDS,
        ocr: OcrSource = default_ocr,
    ) -> None:
        self._seconds = seconds
        self._memory = memory_mb * 2**20
        self._idle_seconds = idle_seconds
        self._ocr = ocr
        self._lock = threading.Lock()  # one page at a time
        self._child: tuple[UUID, subprocess.Popen[bytes]] | None = None
        self._idle: threading.Timer | None = None

    def page(
        self,
        document_id: UUID,
        source: SourceFile,
        document: DocumentIR,
        number: int,
        width: int,
        after: ReplacementPlan | None = None,
    ) -> bytes:
        """A JPEG of page ``number`` (from 1) as shown, ``width`` pixels wide; with
        ``after``, as the export of that plan would leave it."""
        request: dict[str, Any] = {
            "page": number,
            "width": min(max(width, MIN_WIDTH), MAX_WIDTH),
        }
        if after is not None:
            engine = self._ocr()
            request["ocr"] = None if engine is None else engine.name
            request["after"] = _changes(document, number, after)
        with self._lock:
            if self._idle is not None:
                self._idle.cancel()
            child = self._child_for(document_id)
            new = child is None
            if child is None:
                child = self._start(document_id, document.format)
            try:
                with self._watched(child) as more_time:
                    if new:
                        _write(child, len(source.data).to_bytes(8, "big"), source.data)
                    _write(child, _line(request))
                    picture = self._picture(child, more_time)
            except OSError as error:
                self._stop()
                raise PageNotDrawn("drawing the page stopped") from error
            self._idle = threading.Timer(self._idle_seconds, self._rest)
            self._idle.daemon = True
            self._idle.start()
        if not picture:
            raise PageNotDrawn("the page cannot be drawn")
        return picture

    def _picture(self, child: subprocess.Popen[bytes], more_time: Callable[[], None]) -> bytes:
        for _ in range(_MAX_READINGS):
            kind, payload = _answer(child)
            if kind == b"P":
                return payload
            _write(child, _line(self._read(payload)))
            more_time()  # the reading's is not the child's
        raise OSError("the child asks for too much")

    def _read(self, image: bytes) -> dict[str, Any] | None:
        engine = self._ocr()
        try:
            page = engine.recognize(image) if engine is not None else None
        except OcrError:
            page = None
        if page is None:
            return None
        return {
            "width": page.width,
            "height": page.height,
            "words": [[w.text, w.box, w.confidence, w.block, w.line] for w in page.words],
        }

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
    def _watched(self, child: subprocess.Popen[bytes]) -> Iterator[Callable[[], None]]:
        """Kill the child when the block takes too long, or the child too much memory.
        Gives a function that starts the time anew."""
        done = threading.Event()
        started = time.monotonic()

        def again() -> None:
            nonlocal started
            started = time.monotonic()

        def watch() -> None:
            while not done.wait(_POLL_SECONDS):
                used = memory_of(child.pid)
                if time.monotonic() - started > self._seconds or (
                    used is not None and used > self._memory
                ):
                    child.kill()
                    return

        watcher = threading.Thread(target=watch, name="page-watch", daemon=True)
        watcher.start()
        try:
            yield again
        finally:
            done.set()
            watcher.join()


def _line(value: Any) -> bytes:
    return json.dumps(value).encode("ascii") + b"\n"


def _changes(document: DocumentIR, number: int, plan: ReplacementPlan) -> dict[str, Any]:
    """The part of a plan that concerns one page. Text of images goes whole: an image
    that several pages show has its blocks on the first of them."""
    here = {
        block.id
        for block in document.blocks
        if block.origin.page == number or block.kind is BlockKind.IMAGE_TEXT
    }
    return {
        "mode": plan.mode.value,
        "replacements": [asdict(r) for r in plan.replacements if r.block_id in here],
        "areas": [a.model_dump(mode="json") for a in plan.areas if a.on(number)],
    }


def _write(child: subprocess.Popen[bytes], *parts: bytes) -> None:
    if child.stdin is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    for part in parts:
        child.stdin.write(part)
    child.stdin.flush()


def _answer(child: subprocess.Popen[bytes]) -> tuple[bytes, bytes]:
    """A frame of the child: its kind and what it holds."""
    if child.stdout is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    header = child.stdout.read(9)
    kind, size = header[:1], int.from_bytes(header[1:], "big")
    if len(header) < 9 or kind not in (b"P", b"O") or size > _MAX_ANSWER:
        raise OSError("the child ended")
    payload = child.stdout.read(size)
    if len(payload) < size:
        raise OSError("the child ended")
    return kind, payload
