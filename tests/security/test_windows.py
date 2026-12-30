"""What the engine does its own way on Windows (ADR 0042)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from engine import windows
from engine.ocr import tesseract
from engine.paths import UnsafeFolderError, create_private, private_dir, replace_file
from tests.system import interpreter, is_private, open_to_everyone

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_a_private_file_is_closed_where_its_folder_is_open(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    open_to_everyone(folder, write=True)
    ordinary = folder / "ordinary.txt"
    ordinary.write_text("x", encoding="utf-8")
    assert windows.access(ordinary).readable_by_others
    assert windows.access(ordinary).writable_by_others
    os.close(create_private(folder / "private.txt"))
    assert is_private(folder / "private.txt")
    with pytest.raises(FileExistsError):
        create_private(folder / "private.txt")


def test_reading_and_writing_are_told_apart(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")
    assert is_private(path)  # the user's own temporary folder
    open_to_everyone(path)
    found = windows.access(path)
    assert found.owned
    assert (found.readable_by_others, found.writable_by_others) == (True, False)
    windows.make_private(path)
    assert is_private(path)
    assert path.read_text(encoding="utf-8") == "x"


def test_a_file_of_the_system_is_not_this_users() -> None:
    found = windows.access(Path(os.environ["SYSTEMROOT"], "System32", "kernel32.dll"))
    assert not found.owned
    assert found.readable_by_others


def test_a_data_folder_others_may_only_read_is_used_with_private_files(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    open_to_everyone(home)
    assert private_dir(home) == home
    os.close(create_private(home / "api-token"))
    assert is_private(home / "api-token")
    open_to_everyone(home, write=True)
    with pytest.raises(UnsafeFolderError, match="writable by others"):
        private_dir(home)


def test_a_file_that_is_not_there_has_no_access() -> None:
    with pytest.raises(OSError, match="WinError"):
        windows.access(Path("C:/no/such/file"))


def test_a_file_is_replaced_once_its_reader_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = tmp_path / "new", tmp_path / "token"
    source.write_text("new", encoding="utf-8")
    target.write_text("old", encoding="utf-8")
    reader = target.open("rb")  # Windows lets nobody replace the file while it is open
    waited: list[float] = []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        if len(waited) == 2:
            reader.close()

    monkeypatch.setattr("engine.paths.time.sleep", sleep)
    replace_file(source, target)
    assert target.read_text(encoding="utf-8") == "new"
    assert len(waited) == 2


def test_the_memory_of_a_child_is_its_own() -> None:
    code = "import sys; b = bytearray(300 * 2**20); print('held', flush=True); sys.stdin.read()"
    child = subprocess.Popen(  # noqa: S603 (this interpreter, fixed code)
        [interpreter(), "-I", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == b"held"
        used = windows.memory_of(child.pid)
        assert used is not None
        assert 300 * 2**20 < used < 400 * 2**20
    finally:
        child.communicate(timeout=30)
    assert windows.memory_of(0) is None


def test_tesseract_is_not_taken_from_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    documents, installed = tmp_path / "documents", tmp_path / "programs"
    for folder in (documents, installed / "Tesseract-OCR"):
        folder.mkdir(parents=True)
        (folder / "tesseract.exe").write_bytes(b"MZ")
    monkeypatch.chdir(documents)
    monkeypatch.setenv("PATH", f".{os.pathsep}{os.pathsep}relative")
    for variable in ("PROGRAMFILES", "LOCALAPPDATA"):
        monkeypatch.setenv(variable, str(tmp_path / "nothing"))
    assert tesseract.find_tesseract() is None
    monkeypatch.setenv("PROGRAMFILES", str(installed))
    assert tesseract.find_tesseract() == installed / "Tesseract-OCR" / "tesseract.exe"


def test_the_ocr_benchmark_has_fonts_with_kazakh_letters() -> None:
    """Its paths were those of macOS, and Georgia has no Kazakh letters on Windows: the
    pages had gaps, which were counted as errors of OCR."""
    path = Path(__file__).resolve().parents[2] / "scripts" / "benchmark_ocr.py"
    spec = importlib.util.spec_from_file_location("benchmark_ocr", path)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = script  # its dataclass looks itself up there
    try:
        spec.loader.exec_module(script)
    finally:
        del sys.modules[spec.name]
    for name in script.FONTS:
        font = pymupdf.Font(fontfile=str(script.font_for(name, "Нұрлан Әбдіқадыров")))
        assert all(font.has_glyph(ord(letter)) for letter in script.KAZAKH), name
        assert script.font_for(name, "Сапаров, John") == script.font_file(name)


def test_kazakh_letters_reach_a_file_or_another_program() -> None:
    """The old code page of a Russian Windows has no "ұ": printing it stopped the command."""
    code = (
        "import sys; sys.argv = ['privacy-engine']\n"
        "from engine.cli.main import _utf8_output\n"
        "_utf8_output(); print('Нұрлан Әбдіқадыров'); print('ғ', file=sys.stderr)"
    )
    done = subprocess.run(  # noqa: S603 (this interpreter, fixed code)
        [sys.executable, "-I", "-c", code], capture_output=True, timeout=60, check=False
    )
    assert done.returncode == 0
    assert done.stdout.decode("utf-8").strip() == "Нұрлан Әбдіқадыров"
    assert done.stderr.decode("utf-8").strip() == "ғ"
