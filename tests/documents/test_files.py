import hashlib
import stat
from pathlib import Path

import pytest

from engine.core.detection.models import AnalysisResult, ProcessingWarning
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.files import read_analysis, read_source, write_output, write_private
from engine.parsers.base import DocumentError, SourceFile, UnsupportedEncodingError
from engine.parsers.text import TextParser
from engine.storage.keys import KeyStoreUnavailable, MemoryKeyStore
from engine.storage.sealed import SealedError

parse = TextParser().parse


def test_reads_utf8_with_bom_and_keeps_crlf() -> None:
    result = parse(SourceFile("a.txt", "\ufeffПривет\r\nмир".encode()))
    assert result.document.text == "Привет\r\nмир"
    assert result.document.format is DocumentFormat.TEXT
    assert result.warnings == []


def test_falls_back_to_cp1251_with_warning() -> None:
    result = parse(SourceFile("a.txt", "Договор с Ивановым".encode("cp1251")))
    assert result.document.text == "Договор с Ивановым"
    assert [w.code for w in result.warnings] == ["encoding_cp1251"]


def test_rejects_binary() -> None:
    with pytest.raises(UnsupportedEncodingError):
        parse(SourceFile("a.bin", b"abc\x00def"))


def test_document_is_bound_to_the_source_bytes() -> None:
    data = "Договор".encode("cp1251")
    document = parse(SourceFile("dir/a.txt", data)).document
    # The hash is of the bytes as read, not of the decoded text.
    assert document.source_sha256 == hashlib.sha256(data).hexdigest()
    assert document.source_name == "a.txt"


def test_source_keeps_only_the_file_name(tmp_path: Path) -> None:
    path = tmp_path / "secret-client-name" / "a.txt"
    path.parent.mkdir()
    path.write_bytes(b"x")
    source = read_source(path)
    assert source.name == "a.txt"
    assert "secret-client-name" not in repr(source)
    assert "data" not in repr(source)


def test_source_size_limit(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_bytes(b"x" * 11)
    assert read_source(path, max_bytes=11).data == b"x" * 11
    with pytest.raises(DocumentError):
        read_source(path, max_bytes=10)


def test_analysis_file_is_private_and_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "x.analysis.json"
    analysis = AnalysisResult(
        document_id="00000000-0000-0000-0000-000000000001",  # type: ignore[arg-type]
        source_sha256="0" * 64,
        engine_version="test",
    )
    write_private(path, analysis)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_private(path, analysis)
    write_private(path, analysis, overwrite=True)
    assert read_analysis(path) == analysis
    assert not list(tmp_path.glob(".privacy-engine-*"))  # no temp files left


def test_unencrypted_analysis_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "old.analysis.json"
    path.write_text(
        '{"schema_version": 1, "document_id": "00000000-0000-0000-0000-000000000001",'
        ' "content_sha256": "' + "0" * 64 + '", "engine_version": "0.1.0"}',
        encoding="utf-8",
    )
    with pytest.raises(SealedError, match="encrypted"):
        read_analysis(path)


def _analysis_with_a_value() -> AnalysisResult:
    # Any text of the analysis stands for the original values it holds.
    return AnalysisResult(
        document_id="00000000-0000-0000-0000-000000000001",  # type: ignore[arg-type]
        source_sha256="0" * 64,
        engine_version="test",
        warnings=[ProcessingWarning(code="x", message="zarina.test@example.kz")],
    )


def test_analysis_file_holds_no_values_in_the_clear(tmp_path: Path) -> None:
    path = tmp_path / "x.analysis.json"
    keys = MemoryKeyStore()
    analysis = _analysis_with_a_value()
    write_private(path, analysis, keys=keys)
    assert b"zarina.test" not in path.read_bytes()
    assert read_analysis(path, keys=keys) == analysis


def test_analysis_file_does_not_open_with_another_key_or_without_one(tmp_path: Path) -> None:
    path = tmp_path / "x.analysis.json"
    write_private(path, _analysis_with_a_value(), keys=MemoryKeyStore())
    other = MemoryKeyStore()
    other.save(b"\x01" * 32)
    with pytest.raises(SealedError):
        read_analysis(path, keys=other)
    with pytest.raises(SealedError, match="gone"):
        read_analysis(path, keys=MemoryKeyStore())


def test_analysis_file_is_not_written_without_a_key_store(tmp_path: Path) -> None:
    class Broken(MemoryKeyStore):
        def load(self) -> bytes | None:
            raise KeyStoreUnavailable("no keychain")

    path = tmp_path / "x.analysis.json"
    with pytest.raises(KeyStoreUnavailable):
        write_private(path, _analysis_with_a_value(), keys=Broken())
    assert not path.exists()


def test_output_is_written_atomically(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    write_output(path, "Қазақ\r\n".encode())
    assert path.read_bytes() == "Қазақ\r\n".encode()
    with pytest.raises(FileExistsError):
        write_output(path, b"other")
    assert not list(tmp_path.glob(".privacy-engine-*"))


@pytest.mark.parametrize("failing", ["write", "replace"])
def test_a_failed_write_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    import os

    from engine.core.pipeline import files

    modes: list[int] = []
    real_fdopen = os.fdopen

    def fdopen(fd: int, *args: object, **kwargs: object) -> object:
        modes.append(stat.S_IMODE(os.fstat(fd).st_mode))  # before any byte is written
        handle = real_fdopen(fd, *args, **kwargs)  # type: ignore[call-overload]
        if failing == "write":
            handle.close()
            raise OSError(28, "No space left on device")
        return handle

    def replace(*_: object) -> None:
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(files.os, "fdopen", fdopen)
    if failing == "replace":
        monkeypatch.setattr(files.os, "replace", replace)
    with pytest.raises(OSError, match=r"No space|not permitted"):
        write_output(tmp_path / "out.txt", b"anonymized")
    assert modes == [0o644]
    assert list(tmp_path.iterdir()) == []


def test_a_private_file_is_private_before_it_holds_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from engine.core.pipeline import files

    modes: list[int] = []
    real_fdopen = os.fdopen

    def fdopen(fd: int, *args: object, **kwargs: object) -> object:
        modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
        return real_fdopen(fd, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(files.os, "fdopen", fdopen)
    write_private(tmp_path / "x.analysis", _analysis_with_a_value(), keys=MemoryKeyStore())
    assert modes == [0o600]
