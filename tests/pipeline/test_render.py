"""Pictures of pages are drawn in a child process, which is stopped when it should be."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Iterator
from uuid import uuid4

import numpy as np
import pymupdf
import pytest

from engine.core.document_ir.models import DocumentFormat, DocumentIR
from engine.core.pipeline import render
from engine.core.pipeline.render import PageNotDrawn, PageRenderer
from engine.parsers.base import SourceFile
from tests.system import interpreter


def _empty(document_format: DocumentFormat) -> DocumentIR:
    return DocumentIR(format=document_format, source_name="a", source_sha256="0" * 64, blocks=())


PDF, IMAGE = _empty(DocumentFormat.PDF), _empty(DocumentFormat.IMAGE)


def _source(text: str = "Invented text", rotation: int = 0) -> SourceFile:
    document = pymupdf.open()
    page = document.new_page(width=200, height=400)
    page.insert_text((20, 50), text)
    page.set_rotation(rotation)
    return SourceFile("a.pdf", document.tobytes())


@pytest.fixture
def renderer() -> Iterator[PageRenderer]:
    made = PageRenderer()
    yield made
    made.close()


def _size(picture: bytes) -> tuple[int, int]:
    pixmap = pymupdf.Pixmap(picture)
    return pixmap.width, pixmap.height


def _process(renderer: PageRenderer) -> subprocess.Popen[bytes]:
    assert renderer._child is not None
    return renderer._child[1]


def test_a_page_as_shown(renderer: PageRenderer) -> None:
    assert _size(renderer.page(uuid4(), _source(), PDF, 1, 300)) == (300, 600)
    assert _size(renderer.page(uuid4(), _source(rotation=90), PDF, 1, 300)) == (300, 150)
    assert _size(renderer.page(uuid4(), _source(), PDF, 1, 1)) == (100, 200)  # the least


def test_an_image_file_is_never_enlarged(renderer: PageRenderer) -> None:
    pixels = np.zeros((100, 400, 4), dtype=np.uint8)  # black, all transparent
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, 400, 100, pixels.tobytes(), True)
    source, key = SourceFile("a.png", pixmap.tobytes("png")), uuid4()
    assert _size(renderer.page(key, source, IMAGE, 1, 200)) == (200, 50)
    picture = renderer.page(key, source, IMAGE, 1, 3000)
    assert _size(picture) == (400, 100)
    assert min(pymupdf.Pixmap(picture).samples) > 250  # on white, as OCR reads it


def test_one_child_for_the_document_asked_for_last(renderer: PageRenderer) -> None:
    first, second = uuid4(), uuid4()
    renderer.page(first, _source(), PDF, 1, 100)
    child = _process(renderer)
    renderer.page(first, _source(), PDF, 1, 200)
    assert _process(renderer) is child
    renderer.page(second, _source(), PDF, 1, 100)
    assert child.poll() is not None
    renderer.forget(first)  # another document: nothing happens
    assert _process(renderer).poll() is None
    renderer.forget(second)
    _process(renderer).wait(timeout=10)
    assert renderer.page(second, _source(), PDF, 1, 100)  # asked again, it starts again


def test_what_cannot_be_drawn_is_said_and_the_next_page_still_works(
    renderer: PageRenderer,
) -> None:
    key = uuid4()
    with pytest.raises(PageNotDrawn):
        renderer.page(key, _source(), PDF, 9, 100)
    assert renderer.page(key, _source(), PDF, 1, 100)
    with pytest.raises(PageNotDrawn):
        renderer.page(uuid4(), SourceFile("a.pdf", b"%PDF-1.7 broken"), PDF, 1, 100)


def _instead(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    def start(*_: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 (this interpreter, fixed code)
            [interpreter(), "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    monkeypatch.setattr(render, "start_reader", start)


@pytest.mark.parametrize(
    "code",
    [
        "import os; os.abort()",
        "import time; time.sleep(60)",
        "import sys; sys.stdout.buffer.write(b'P' + bytes(7) + b'x' + b'\\xff'); "
        "sys.stdout.flush()",
        "import sys; sys.stdout.buffer.write(b'X' + bytes(8)); sys.stdout.flush()",
        "import time; b = bytearray(400 * 2**20); b[::4096] = b'x' * len(b[::4096]); "
        "time.sleep(60)",
    ],
    ids=["crash", "endless", "half an answer", "another protocol", "memory"],
)
def test_a_child_that_goes_wrong_is_stopped(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    _instead(monkeypatch, code)
    renderer = PageRenderer(seconds=1.5, memory_mb=150)
    started = time.monotonic()
    with pytest.raises(PageNotDrawn, match="stopped"):
        renderer.page(uuid4(), _source(), PDF, 1, 100)
    assert time.monotonic() - started < 10
    assert renderer._child is None


def test_a_child_nobody_asks_ends(renderer: PageRenderer) -> None:
    renderer._idle_seconds = 0.1
    renderer.page(uuid4(), _source(), PDF, 1, 100)
    child = _process(renderer)
    child.wait(timeout=10)


def test_the_child_gets_no_name_and_no_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []

    def start(*arguments: str) -> None:
        seen.append(arguments)
        raise OSError

    monkeypatch.setattr(render, "start_reader", start)
    with pytest.raises(PageNotDrawn, match="could not be started"):
        PageRenderer().page(uuid4(), SourceFile("Договор Иванова.pdf", b"%PDF-"), PDF, 1, 100)
    assert seen == [("engine.render_worker", "pdf")]  # start_reader is the probe's (tested there)
