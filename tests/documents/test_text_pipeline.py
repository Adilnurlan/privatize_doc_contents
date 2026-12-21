import stat
from pathlib import Path

import pytest

from engine.core.detection.models import AnalysisResult
from engine.core.pipeline.text_pipeline import (
    UnsupportedEncodingError,
    read_analysis,
    read_text_document,
    write_private,
    write_text,
)


def test_reads_utf8_with_bom_and_keeps_crlf(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes("\ufeffПривет\r\nмир".encode())
    document, warnings = read_text_document(path)
    assert document.text == "Привет\r\nмир"
    assert warnings == []


def test_falls_back_to_cp1251_with_warning(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes("Договор с Ивановым".encode("cp1251"))
    document, warnings = read_text_document(path)
    assert document.text == "Договор с Ивановым"
    assert [w.code for w in warnings] == ["encoding_cp1251"]


def test_rejects_binary(tmp_path: Path) -> None:
    path = tmp_path / "a.bin"
    path.write_bytes(b"abc\x00def")
    with pytest.raises(UnsupportedEncodingError):
        read_text_document(path)


def test_analysis_file_is_private_and_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "x.analysis.json"
    analysis = AnalysisResult(
        document_id="00000000-0000-0000-0000-000000000001",  # type: ignore[arg-type]
        content_sha256="0" * 64,
        engine_version="test",
    )
    write_private(path, analysis)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_private(path, analysis)
    write_private(path, analysis, overwrite=True)
    assert read_analysis(path) == analysis
    assert not list(tmp_path.glob(".privacy-engine-*"))  # no temp files left


def test_write_text_is_utf8(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    write_text(path, "Қазақ\r\n")
    assert path.read_bytes() == "Қазақ\r\n".encode()
