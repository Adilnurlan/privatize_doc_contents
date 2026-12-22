import hashlib
import stat
from pathlib import Path

import pytest

from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.files import read_analysis, read_source, write_output, write_private
from engine.parsers.base import DocumentError, SourceFile, UnsupportedEncodingError
from engine.parsers.text import TextParser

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


def test_analysis_schema_v1_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "old.analysis.json"
    path.write_text(
        '{"schema_version": 1, "document_id": "00000000-0000-0000-0000-000000000001",'
        ' "content_sha256": "' + "0" * 64 + '", "engine_version": "0.1.0"}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="schema_version"):
        read_analysis(path)


def test_output_is_written_atomically(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    write_output(path, "Қазақ\r\n".encode())
    assert path.read_bytes() == "Қазақ\r\n".encode()
    with pytest.raises(FileExistsError):
        write_output(path, b"other")
    assert not list(tmp_path.glob(".privacy-engine-*"))
