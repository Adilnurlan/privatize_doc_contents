"""The probe: a child process reads a document first, with limits on time and memory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pymupdf
import pytest

from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline import probe as probe_module
from engine.core.pipeline.documents import load_untrusted
from engine.core.pipeline.probe import DocumentTooComplex, ProbeLimits, probe
from engine.parsers.base import SourceFile
from engine.sandbox import SANDBOX_EXEC, sandbox_available
from tests.documents.docx_builder import build_docx
from tests.documents.pdf_builder import build_pdf
from tests.system import interpreter


def _child(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    """The probe runs ``code`` instead of the worker."""
    monkeypatch.setattr(probe_module, "_command", lambda *_: [interpreter(), "-c", code])


def _pdf_with_stream(megabytes: int) -> bytes:
    """A page whose content stream inflates about a thousandfold (spaces)."""
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "invented")
    document.update_stream(page.get_contents()[0], b"BT ET\n" + b" " * (megabytes * 2**20))
    data: bytes = document.tobytes(deflate=True)
    document.close()
    return data


@pytest.mark.parametrize(
    ("name", "data", "document_format"),
    [
        ("a.pdf", build_pdf(), DocumentFormat.PDF),
        ("a.pdf", build_pdf(scanned_page=True), DocumentFormat.PDF),
        ("a.docx", build_docx(), DocumentFormat.DOCX),
    ],
)
def test_a_normal_document_passes(name: str, data: bytes, document_format: DocumentFormat) -> None:
    probe(SourceFile(name, data), document_format, ProbeLimits(seconds=60, memory_mb=1024))


def test_a_csv_of_a_million_cells_is_stopped() -> None:
    data = b"1\n" * 1_000_000  # 2 MB: a million blocks, gigabytes of memory
    with pytest.raises(DocumentTooComplex) as raised:
        probe(SourceFile("a.csv", data), DocumentFormat.CSV, ProbeLimits(60, memory_mb=1024))
    assert raised.value.reason == "memory"


def test_a_stream_bomb_is_stopped_in_time() -> None:
    data = _pdf_with_stream(256)
    assert len(data) < 2**20  # a quarter of a megabyte for 256 MiB of stream
    with pytest.raises(DocumentTooComplex, match="longer than") as raised:
        probe(SourceFile("a.pdf", data), DocumentFormat.PDF, ProbeLimits(seconds=0.5))
    assert raised.value.reason == "time"


def test_too_much_memory_stops_the_child(monkeypatch: pytest.MonkeyPatch) -> None:
    if not (sys.platform in ("darwin", "win32") or sys.platform.startswith("linux")):
        pytest.skip("this system does not report a process's memory")
    _child(
        monkeypatch,
        "import sys, time; sys.stdin.buffer.read(); b = bytearray(400 * 2**20); "
        "b[::4096] = b'x' * len(b[::4096]); time.sleep(30)",
    )
    with pytest.raises(DocumentTooComplex, match="MiB of memory") as raised:
        probe(SourceFile("a.pdf", b"%PDF-"), DocumentFormat.PDF, ProbeLimits(30, memory_mb=150))
    assert raised.value.reason == "memory"


@pytest.mark.parametrize(
    "code",
    [
        "import os; os.abort()",  # a crash of the reader's native code
        "import sys; sys.stdin.buffer.read(); raise SystemExit(3)",
        "import sys; sys.stdin.buffer.read()",  # ended without saying so
    ],
)
def test_a_crash_refuses_the_document(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    _child(monkeypatch, code)
    with pytest.raises(DocumentTooComplex, match="stopped unexpectedly") as raised:
        probe(SourceFile("a.pdf", b"%PDF-"), DocumentFormat.PDF)
    assert raised.value.reason == "crash"


def test_what_mupdf_says_of_a_damaged_file_is_no_crash() -> None:
    """MuPDF prints its messages to standard output, where the reader answers: they were
    taken for a crash, and many of them filled the pipe and stopped the reader."""
    broken = b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Broken 1 ) >>"
    content = b"".join(b"(x) NotAnOperator%d " % n for n in range(4000))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 200 200] >>",
        broken,
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    data = b"%PDF-1.7\n" + b"".join(
        b"%d 0 obj\n%s\nendobj\n" % (n, body) for n, body in enumerate(objects, 1)
    )
    data += b"trailer\n<< /Root 1 0 R /Size 5 >>\n%%EOF\n"
    probe(SourceFile("a.pdf", data), DocumentFormat.PDF, ProbeLimits(seconds=30))


def test_a_reader_that_cannot_start_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(probe_module, "_command", lambda *_: ["/nonexistent/python"])
    with pytest.raises(DocumentTooComplex, match="could not be started"):
        probe(SourceFile("a.pdf", b"%PDF-"), DocumentFormat.PDF)


def test_a_refused_document_is_refused_by_the_engine_with_its_own_error() -> None:
    # The child reads to the end and says so; the engine's own reading gives the error.
    with pytest.raises(Exception, match="not a readable PDF") as raised:
        load_untrusted(SourceFile("a.pdf", b"%PDF-1.7 broken"))
    assert not isinstance(raised.value, DocumentTooComplex)


def test_the_child_gets_neither_the_name_nor_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class Stop(Exception):
        pass

    def popen(command: list[str], **options: object) -> None:
        seen["command"] = command
        seen.update(options)
        raise Stop

    monkeypatch.setenv("PRIVACY_ENGINE_HOME", "/somewhere/private")
    monkeypatch.setattr(probe_module.subprocess, "Popen", popen)
    with pytest.raises(Stop):
        probe(SourceFile("Договор Иванова.Петров", b"%PDF-"), DocumentFormat.PDF)
    command = seen["command"]
    assert isinstance(command, list)
    assert not any("Иванов" in part or "Петров" in part for part in command)
    assert command[-2:] == ["pdf", ""]  # the format, and no suffix that is not plain
    assert "-I" in command
    assert "-B" in command  # nothing written next to the engine's code
    if sys.platform == "win32":
        assert seen["env"] == {"SYSTEMROOT": os.environ["SYSTEMROOT"], "LC_ALL": "C.UTF-8"}
        assert seen["executable"] == interpreter()  # not the environment's launcher
    else:
        assert seen["env"] == {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
        assert seen["executable"] is None
    assert seen["stderr"] is probe_module.subprocess.DEVNULL
    if sandbox_available():
        assert command[0] == str(SANDBOX_EXEC)


def test_a_plain_suffix_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    command = probe_module._command(DocumentFormat.DOCX, ".docx")
    assert command[-2:] == ["docx", ".docx"]


@pytest.mark.skipif(not sandbox_available(), reason="no macOS sandbox here")
def test_the_child_cannot_write_files_or_reach_the_network(tmp_path: Path) -> None:
    import subprocess

    target = tmp_path / "written"
    code = (
        "import socket, sys\n"
        f"try:\n    open({str(target)!r}, 'w').write('x')\nexcept OSError:\n    print('no-write')\n"
        "try:\n    socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
        "except OSError as e:\n    print('no-net', e.errno)\n"
    )
    command = probe_module.sandboxed([sys.executable, "-I", "-c", code])
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
    assert "no-write" in done.stdout
    assert "no-net 1" in done.stdout  # EPERM: denied by the sandbox, not refused by a port
    assert not target.exists()


def test_limits_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(probe_module.SECONDS_ENV, "5")
    monkeypatch.setenv(probe_module.MEMORY_ENV, "512")
    assert ProbeLimits.from_environment() == ProbeLimits(5, 512)
    monkeypatch.setenv(probe_module.SECONDS_ENV, "-1")
    monkeypatch.setenv(probe_module.MEMORY_ENV, "lots")
    assert ProbeLimits.from_environment() == ProbeLimits()
