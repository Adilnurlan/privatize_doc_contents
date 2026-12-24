import json
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.cli.main import (
    EXIT_ERROR,
    EXIT_MODEL_MISSING,
    EXIT_PENDING,
    EXIT_VERIFICATION_FAILED,
    app,
)
from engine.core.detection.models import AnalysisResult
from engine.core.pipeline.files import read_analysis, write_private
from engine.offline import is_network_blocked, unblock_network
from tests.conftest import FakeKazakhNer

pytestmark = pytest.mark.models

TEXT = (
    "Исполнитель: Ким А.В., ИИН 900101300126, тел. 8 777 555 12 34.\n\n"
    "Сервер 10.20.30.40. Келісімшартқа Нұрлан Әбдіқадыров қол қойды.\n"
)


def _load(path: Path) -> dict:  # type: ignore[type-arg]
    """The analysis file's content (it is encrypted on disk)."""
    return read_analysis(path).model_dump(mode="json")


def _store(path: Path, data: dict) -> None:  # type: ignore[type-arg]
    write_private(path, AnalysisResult.model_validate(data), overwrite=True)


@pytest.fixture(autouse=True)
def _fake_kazakh_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr("engine.core.detection.analyzer.default_kazakh_ner_factory", FakeKazakhNer)
    yield
    unblock_network()  # the CLI blocks the network for the process; undo for other tests


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def doc(tmp_path: Path) -> Path:
    path = tmp_path / "contract.txt"
    path.write_text(TEXT, encoding="utf-8")
    return path


def test_analyze_writes_private_file_without_printing_values(runner: CliRunner, doc: Path) -> None:
    result = runner.invoke(app, ["analyze", str(doc)])
    assert result.exit_code == 0, result.output
    analysis = doc.with_name("contract.txt.analysis")
    assert stat.S_IMODE(analysis.stat().st_mode) == 0o600
    data = read_analysis(analysis)
    assert {e.entity_type for e in data.entities} >= {"KZ_IIN", "PHONE_NUMBER", "PERSON"}
    sealed = analysis.read_bytes()
    for value in ("900101300126", "Ким", "777 555", "Нұрлан"):
        assert value not in result.output
        assert value.encode() not in sealed  # encrypted on disk
    assert is_network_blocked()


def test_analyze_refuses_to_overwrite(runner: CliRunner, doc: Path) -> None:
    assert runner.invoke(app, ["analyze", str(doc)]).exit_code == 0
    again = runner.invoke(app, ["analyze", str(doc)])
    assert again.exit_code == 1
    assert "--force" in again.output


def test_full_flow_with_batch_review(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "a.analysis"
    out = tmp_path / "out.txt"
    assert runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)]).exit_code == 0
    r = runner.invoke(app, ["review", str(analysis), "-i", str(doc), "--reject-type", "IP_ADDRESS"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(
        app, ["review", str(analysis), "-i", str(doc), "--add", "Исполнитель", "--type", "ROLE"]
    )
    assert "added 1" in r.output
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis), "-o", str(out)])
    assert r.exit_code == 0, r.output
    text = out.read_text(encoding="utf-8")
    assert text == (
        "[ROLE_001]: [PERSON_001], ИИН [KZ_IIN_001], тел. [PHONE_NUMBER_001].\n\n"
        "Сервер 10.20.30.40. Келісімшартқа [PERSON_002] қол қойды.\n"
    )
    assert "verification: passed" in r.output


def test_interactive_review(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    count = len(_load(analysis)["entities"])
    answers = "r\ne\n[ID]\n" + "a\n" * (count - 2)
    r = runner.invoke(app, ["review", str(analysis), "-i", str(doc)], input=answers)
    assert r.exit_code == 0, r.output
    assert "[Ким А.В.]" in r.output  # review shows originals: that is its purpose
    entities = _load(analysis)["entities"]
    assert [e["status"] for e in entities] == ["rejected"] + ["approved"] * (count - 1)
    assert entities[1]["replacement_override"] == "[ID]"
    r = runner.invoke(
        app,
        [
            "anonymize",
            str(doc),
            "-a",
            str(analysis),
            "--pending",
            "fail",
            "-o",
            str(tmp_path / "o.txt"),
        ],
    )
    assert r.exit_code == 0, r.output
    assert "Ким А.В." in (tmp_path / "o.txt").read_text(encoding="utf-8")


def test_pending_fail_policy_exit_code(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis), "--pending", "fail"])
    assert r.exit_code == EXIT_PENDING


def test_changed_input_is_refused(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    doc.write_text(TEXT + "x", encoding="utf-8")
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis)])
    assert r.exit_code == 1
    assert "different file" in r.output


def test_failed_verification_writes_nothing(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    doc.write_text("ИИН 900101300126, повтор 900101300126.", encoding="utf-8")
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    data = _load(analysis)
    data["entities"] = data["entities"][:1]  # simulate a missed occurrence
    _store(analysis, data)
    out = tmp_path / "out.txt"
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis), "-o", str(out)])
    assert r.exit_code == EXIT_VERIFICATION_FAILED
    assert "NOT written" in r.output
    assert not out.exists()


def test_process_blackout(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    r = runner.invoke(app, ["process", str(doc), "-o", str(out), "--mode", "blackout"])
    assert r.exit_code == 0, r.output
    assert "WITHOUT" in r.output or "No human review" in r.output
    text = out.read_text(encoding="utf-8")
    assert "900101300126" not in text
    assert "█████" in text


def test_missing_kazakh_model(
    runner: CliRunner, doc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.models.registry import ModelNotInstalledError

    def missing() -> None:
        raise ModelNotInstalledError("not installed")

    monkeypatch.setattr("engine.core.detection.analyzer.default_kazakh_ner_factory", missing)
    r = runner.invoke(app, ["analyze", str(doc)])
    assert r.exit_code == EXIT_MODEL_MISSING
    assert "--allow-degraded" in r.output
    r = runner.invoke(app, ["analyze", str(doc), "--allow-degraded"])
    assert r.exit_code == 0
    assert "kk_ner_unavailable" in r.output


def test_unknown_entity_type(runner: CliRunner, doc: Path) -> None:
    r = runner.invoke(app, ["analyze", str(doc), "--entities", "KZ_IIN,PASSPORT"])
    assert r.exit_code != 0
    assert "PASSPORT" in r.output


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("broken.pdf", b"%PDF-1.7\n", "not a readable PDF"),
        ("report.docx", "просто текст".encode(), "not a DOCX file"),
        ("photo.txt", b"\x89PNG\r\n\x1a\n\x00\x00", "image cannot be decoded"),
        ("notes.txt", b"\x00\x01\x02\x03binary\x00\xff\xfe", "binary"),
    ],
)
def test_unsupported_files_are_refused_without_output(
    runner: CliRunner, tmp_path: Path, name: str, data: bytes, message: str
) -> None:
    path = tmp_path / name
    path.write_bytes(data)
    r = runner.invoke(app, ["process", str(path)])
    assert r.exit_code == EXIT_ERROR
    assert message in r.output
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]


def test_old_analysis_file_is_refused(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "old.analysis"
    analysis.write_text('{"schema_version": 1}', encoding="utf-8")
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis)])
    assert r.exit_code == EXIT_ERROR
    assert "Run analyze again" in r.output


def test_csv_flow(runner: CliRunner, tmp_path: Path) -> None:
    path = tmp_path / "clients.csv"
    path.write_bytes("ФИО;ИИН\r\nКим Алексей;900101300126\r\n".encode("cp1251"))
    analysis = tmp_path / "clients.csv.analysis"
    assert runner.invoke(app, ["analyze", str(path)]).exit_code == 0
    r = runner.invoke(app, ["review", str(analysis), "-i", str(path)], input="a\na\n")
    assert "cell B2" in r.output  # the reviewer sees where the value is
    r = runner.invoke(app, ["anonymize", str(path), "-a", str(analysis)])
    assert r.exit_code == 0, r.output
    output = (tmp_path / "clients.anonymized.csv").read_bytes()
    assert output == "ФИО;ИИН\r\n[PERSON_001];[KZ_IIN_001]\r\n".encode("cp1251")


def test_docx_with_embedded_object_needs_explicit_permission(
    runner: CliRunner, tmp_path: Path
) -> None:
    from tests.documents.docx_builder import build_docx

    path = tmp_path / "contract.docx"
    path.write_bytes(build_docx(embedded_object=True))
    r = runner.invoke(app, ["process", str(path)])
    assert r.exit_code == EXIT_ERROR
    assert "--allow-unsupported" in r.output
    assert not (tmp_path / "contract.anonymized.docx").exists()
    r = runner.invoke(app, ["process", str(path), "--allow-unsupported"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "contract.anonymized.docx").exists()


def test_report_file(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    out, report = tmp_path / "out.txt", tmp_path / "report.json"
    r = runner.invoke(app, ["process", str(doc), "-o", str(out), "--report", str(report)])
    assert r.exit_code == 0, r.output
    assert "inspected:" in r.output
    assert "human review: none" in r.output
    text = report.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["verification"]["passed"] is True
    assert data["human_review"] == "none"
    assert data["output_size"] == out.stat().st_size
    for value in ("Ким", "900101300126", "contract"):
        assert value not in text
    again = runner.invoke(app, ["process", str(doc), "-o", str(out), "--report", str(report)])
    assert again.exit_code == EXIT_ERROR  # neither file is overwritten without --force


def test_report_is_written_when_nothing_is_exported(
    runner: CliRunner, doc: Path, tmp_path: Path
) -> None:
    from tests.documents.docx_builder import build_docx

    doc.write_text("ИИН 900101300126, повтор 900101300126.", encoding="utf-8")
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    data = _load(analysis)
    data["entities"] = data["entities"][:1]
    _store(analysis, data)
    report = tmp_path / "failed.json"
    r = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis), "--report", str(report)])
    assert r.exit_code == EXIT_VERIFICATION_FAILED
    failed = json.loads(report.read_text(encoding="utf-8"))
    assert failed["verification"]["passed"] is False
    assert failed["output_sha256"] is None

    path = tmp_path / "contract.docx"
    path.write_bytes(build_docx(embedded_object=True))
    report = tmp_path / "refused.json"
    r = runner.invoke(app, ["process", str(path), "--report", str(report)])
    assert r.exit_code == EXIT_ERROR
    refused = json.loads(report.read_text(encoding="utf-8"))
    assert refused["refused"]
    assert refused["verification"] is None
    kinds = {w["code"]: w["kind"] for w in refused["warnings"]}
    assert kinds["embedded_content"] == "not_inspected"


def test_review_decides_a_value_once(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    doc.write_text("Сервер 10.20.30.40, резерв 10.20.30.40, ещё 10.20.30.40.", encoding="utf-8")
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    # r1: only the first occurrence; then r: the two others at once, not asked again.
    r = runner.invoke(app, ["review", str(analysis), "-i", str(doc)], input="r1\nr\n")
    assert r.exit_code == 0, r.output
    assert "2 pending occurrences" in r.output
    assert r.output.count("[10.20.30.40]") == 2
    statuses = [e["status"] for e in _load(analysis)["entities"]]
    assert statuses == ["rejected"] * 3


def test_review_by_text(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    analysis = tmp_path / "a.analysis"
    runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)])
    r = runner.invoke(
        app, ["review", str(analysis), "-i", str(doc), "--reject-text", "10.20.30.40"]
    )
    assert "rejected 1 occurrence(s)" in r.output
    assert "10.20.30.40" not in r.output  # counts only


def test_serve_refuses_a_non_local_origin(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRIVACY_ENGINE_HOME", str(tmp_path / "home"))
    result = runner.invoke(app, ["serve", "--allow-origin", "https://evil.example"])
    assert result.exit_code == 2
    assert not (tmp_path / "home").exists()  # refused before anything was created
