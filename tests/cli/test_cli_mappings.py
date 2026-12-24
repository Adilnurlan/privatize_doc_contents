"""The CLI's reversible mappings: --save-mapping, restore and mappings list / delete."""

import stat
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.cli.main import EXIT_ERROR, app
from engine.offline import unblock_network
from engine.storage.mappings import FILE_NAME
from tests.conftest import FakeKazakhNer

pytestmark = pytest.mark.models

# Invented values.
TEXT = "Договор с Иваном Петровым, ИИН 900101300126, тел. 8 777 555 12 34.\n"


@pytest.fixture(autouse=True)
def _fake_kazakh_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr("engine.core.detection.analyzer.default_kazakh_ner_factory", FakeKazakhNer)
    yield
    unblock_network()


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def doc(tmp_path: Path) -> Path:
    path = tmp_path / "contract.txt"
    path.write_text(TEXT, encoding="utf-8")
    return path


def _save(runner: CliRunner, doc: Path, *extra: str) -> tuple[str, str]:
    """Process with --save-mapping: the mapping id and the anonymized text."""
    out = doc.with_name("out.txt")
    r = runner.invoke(app, ["process", str(doc), "-o", str(out), "--save-mapping", *extra])
    assert r.exit_code == 0, r.output
    return r.stdout.strip(), out.read_text(encoding="utf-8")


def test_saved_mapping_restores_an_answer(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    mapping_id, anonymized = _save(runner, doc)
    assert "900101300126" not in anonymized
    assert "[KZ_IIN_001]" in anonymized
    answer = tmp_path / "answer.txt"
    answer.write_text("ИИН клиента: [KZ_IIN_001]. Неизвестный: [EMAIL_009].", encoding="utf-8")
    r = runner.invoke(app, ["restore", mapping_id, str(answer)])
    assert r.exit_code == 0, r.output
    assert r.stdout == "ИИН клиента: 900101300126. Неизвестный: [EMAIL_009]."
    assert "restored: 1" in r.stderr
    assert "[EMAIL_009]" in r.stderr  # placeholders reveal nothing


def test_restore_reads_stdin_and_writes_a_private_file(
    runner: CliRunner, doc: Path, tmp_path: Path
) -> None:
    mapping_id, _ = _save(runner, doc)
    target = tmp_path / "restored.txt"
    r = runner.invoke(app, ["restore", mapping_id, "-o", str(target)], input="[KZ_IIN_001]")
    assert r.exit_code == 0, r.output
    assert target.read_text(encoding="utf-8") == "900101300126"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert "900101300126" not in r.output
    again = runner.invoke(app, ["restore", mapping_id, "-o", str(target)], input="x")
    assert again.exit_code == EXIT_ERROR
    assert "--force" in again.output


def test_mapping_is_not_saved_unless_asked(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    r = runner.invoke(app, ["process", str(doc), "-o", str(tmp_path / "out.txt")])
    assert r.exit_code == 0, r.output
    listed = runner.invoke(app, ["mappings", "list"])
    assert listed.exit_code == 0
    assert listed.stdout == ""
    assert "no saved mappings" in listed.stderr


def test_blackout_cannot_save_a_mapping(runner: CliRunner, doc: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    r = runner.invoke(
        app, ["process", str(doc), "-o", str(out), "--mode", "blackout", "--save-mapping"]
    )
    assert r.exit_code == 2  # a usage error
    assert "blackout" in r.output
    assert not out.exists()


@pytest.mark.parametrize("days", ["0", "366"])
def test_keep_days_is_limited(runner: CliRunner, doc: Path, days: str) -> None:
    r = runner.invoke(app, ["process", str(doc), "--save-mapping", "--keep-days", days])
    assert r.exit_code == 2


def test_without_a_key_store_nothing_is_written(
    runner: CliRunner, doc: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engine.storage.keys import KeyStoreUnavailable

    def unavailable(*_: object) -> bytes:
        raise KeyStoreUnavailable("no secure key store")

    monkeypatch.setattr("engine.storage.mappings.load_or_create_key", unavailable)
    out = tmp_path / "out.txt"
    r = runner.invoke(app, ["process", str(doc), "-o", str(out), "--save-mapping"])
    assert r.exit_code == EXIT_ERROR
    assert "Nothing was written" in r.output
    assert not out.exists()


def test_failed_write_deletes_the_mapping(
    runner: CliRunner, doc: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("engine.core.pipeline.files.write_output", fail)
    r = runner.invoke(app, ["process", str(doc), "-o", str(tmp_path / "o.txt"), "--save-mapping"])
    assert r.exit_code == EXIT_ERROR
    assert runner.invoke(app, ["mappings", "list"]).stdout == ""


def test_existing_output_is_refused_before_saving(
    runner: CliRunner, doc: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.txt"
    out.write_text("keep", encoding="utf-8")
    r = runner.invoke(app, ["process", str(doc), "-o", str(out), "--save-mapping"])
    assert r.exit_code == EXIT_ERROR
    assert out.read_text(encoding="utf-8") == "keep"
    assert runner.invoke(app, ["mappings", "list"]).stdout == ""


def test_anonymize_after_review_saves_a_mapping(
    runner: CliRunner, doc: Path, tmp_path: Path
) -> None:
    analysis = tmp_path / "a.analysis"
    assert runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)]).exit_code == 0
    r = runner.invoke(
        app,
        ["anonymize", str(doc), "-a", str(analysis), "-o", str(tmp_path / "o"), "--save-mapping"],
    )
    assert r.exit_code == 0, r.output
    restored = runner.invoke(app, ["restore", r.stdout.strip()], input="[KZ_IIN_001]")
    assert restored.stdout == "900101300126"


def test_list_and_delete(runner: CliRunner, doc: Path) -> None:
    first, _ = _save(runner, doc, "--keep-days", "7")
    second, _ = _save(runner, doc, "--force")
    listed = runner.invoke(app, ["mappings", "list"]).stdout
    assert first in listed
    assert second in listed
    assert "contract.txt" in listed  # the name is shown to its owner
    assert "900101300126" not in listed
    assert runner.invoke(app, ["mappings", "delete", first]).exit_code == 0
    assert first not in runner.invoke(app, ["mappings", "list"]).stdout
    missing = runner.invoke(app, ["mappings", "delete", first])
    assert missing.exit_code == EXIT_ERROR
    bad = runner.invoke(app, ["restore", "not-an-id"], input="x")
    assert bad.exit_code == EXIT_ERROR
    assert "no such mapping" in bad.output


def test_delete_all_needs_confirmation_and_deletes_the_key(
    runner: CliRunner, doc: Path, tmp_path: Path
) -> None:
    mapping_id, _ = _save(runner, doc)
    analysis = tmp_path / "a.analysis"
    assert runner.invoke(app, ["analyze", str(doc), "-o", str(analysis)]).exit_code == 0
    refused = runner.invoke(app, ["mappings", "delete-all"])
    assert refused.exit_code == EXIT_ERROR
    assert mapping_id in runner.invoke(app, ["mappings", "list"]).stdout
    r = runner.invoke(app, ["mappings", "delete-all", "--yes"])
    assert r.exit_code == 0, r.output
    assert "deleted 1 mapping(s) and the key" in r.output
    assert runner.invoke(app, ["mappings", "list"]).stdout == ""
    # The analysis file was sealed with the deleted key: it cannot be opened any more.
    old = runner.invoke(app, ["anonymize", str(doc), "-a", str(analysis)])
    assert old.exit_code == EXIT_ERROR
    assert "Run analyze again" in old.output


def test_store_holds_no_values_in_the_clear(
    runner: CliRunner, doc: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from engine.paths import private_dir

    caplog.set_level("DEBUG")
    _save(runner, doc)
    store = (private_dir() / FILE_NAME).read_bytes()
    for value in ("900101300126", "Петров", "777 555", "contract.txt", "KZ_IIN_001"):
        assert value.encode() not in store
        assert value not in caplog.text
