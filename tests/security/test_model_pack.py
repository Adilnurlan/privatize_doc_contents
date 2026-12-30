"""The model pack (ADR 0027): only this release's files are installed, and a hostile
or damaged pack changes nothing in the model store. The models here are small invented
files with a test list of what is pinned."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.cli.main import app
from engine.models import pack as model_pack
from engine.models.pack import (
    RELEASE_MODELS,
    PackError,
    install_pack,
    make_pack,
    pinned_models,
    store_matches,
)
from engine.models.registry import KAZAKH_NER, MODELS_DIR_ENV
from engine.ocr.tesseract import MODEL_DIRECTORY
from engine.offline import unblock_network
from tests.system import is_private

FILES = {
    "ner": {"model.onnx": b"\x00onnx" * 1000, "manifest.json": b'{"files": {}}\n'},
    "ocr": {"kaz.traineddata": b"kaz" * 500, "manifest.json": b"{}\n"},
}


def _pin(path: Path, files: dict[str, dict[str, bytes]] = FILES) -> Path:
    data = {
        "format": 1,
        "directories": {
            d: {n: {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)} for n, b in f.items()}
            for d, f in files.items()
        },
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _store(root: Path, files: dict[str, dict[str, bytes]] = FILES) -> Path:
    for directory, contents in files.items():
        (root / directory).mkdir(parents=True)
        for name, data in contents.items():
            (root / directory / name).write_bytes(data)
    return root


@pytest.fixture
def pinned(tmp_path: Path) -> Iterator[Path]:
    path = _pin(tmp_path / "release_models.json")
    yield path
    pinned_models.cache_clear()


def _tar(path: Path, members: list[tuple[tarfile.TarInfo, bytes | None]]) -> Path:
    with tarfile.open(path, "w") as tar:
        for info, data in members:
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return path


def _file(name: str, data: bytes) -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def _good_members() -> list[tuple[tarfile.TarInfo, bytes | None]]:
    return [_file(f"{d}/{n}", b) for d, f in FILES.items() for n, b in f.items()]


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_pack_made_from_the_store_installs_into_another(pinned: Path, tmp_path: Path) -> None:
    source = _store(tmp_path / "source")
    pack = tmp_path / "models.tar"
    make_pack(pack, source, path=pinned)
    target = tmp_path / "target"
    assert install_pack(pack, target, path=pinned) == ["ner", "ocr"]
    assert store_matches(target, pinned) == {"ner": True, "ocr": True}
    # Nothing is left of the installation's staging folder.
    assert sorted(p.name for p in target.iterdir()) == ["ner", "ocr"]


def test_the_pack_carries_nothing_of_this_computer(pinned: Path, tmp_path: Path) -> None:
    pack = tmp_path / "models.tar"
    make_pack(pack, _store(tmp_path / "source"), path=pinned)
    with tarfile.open(pack) as tar:
        for member in tar.getmembers():
            assert (member.uid, member.gid, member.uname, member.gname) == (0, 0, "", "")
            assert member.mtime == 0
            assert member.mode == 0o644
    assert str(tmp_path) not in pack.read_bytes().decode("latin-1")


def test_a_store_with_other_models_is_not_packed(pinned: Path, tmp_path: Path) -> None:
    source = _store(tmp_path / "source")
    (source / "ner" / "model.onnx").write_bytes(b"another export")
    with pytest.raises(PackError, match="ner"):
        make_pack(tmp_path / "models.tar", source, path=pinned)
    assert not (tmp_path / "models.tar").exists()
    assert not (tmp_path / "models.tar.partial").exists()


def test_an_extra_file_in_the_store_is_not_this_release(pinned: Path, tmp_path: Path) -> None:
    source = _store(tmp_path / "source")
    (source / "ocr" / "notes.txt").write_text("x", encoding="utf-8")
    assert store_matches(source, pinned) == {"ner": True, "ocr": False}


def test_an_installation_replaces_older_models(pinned: Path, tmp_path: Path) -> None:
    pack = tmp_path / "models.tar"
    make_pack(pack, _store(tmp_path / "source"), path=pinned)
    target = tmp_path / "target"
    (target / "ner").mkdir(parents=True)
    (target / "ner" / "old-model.onnx").write_bytes(b"old")
    (target / "unrelated").mkdir()
    install_pack(pack, target, path=pinned)
    assert sorted(p.name for p in (target / "ner").iterdir()) == ["manifest.json", "model.onnx"]
    assert (target / "unrelated").is_dir()


@pytest.mark.parametrize(
    "members",
    [
        pytest.param([*_good_members()[:-1], _file("ocr/manifest.json", b"[]\n")], id="changed"),
        pytest.param(_good_members()[:-1], id="incomplete"),
        pytest.param([*_good_members(), _file("ocr/extra.bin", b"x")], id="unlisted name"),
        pytest.param([*_good_members(), _file("../outside.bin", b"x")], id="parent path"),
        pytest.param([*_good_members(), _file("/absolute/outside.bin", b"x")], id="absolute path"),
        pytest.param([_file("ner/model.onnx", b"\x00onnx" * 1001), *_good_members()], id="longer"),
        pytest.param([*_good_members(), _good_members()[0]], id="twice"),
    ],
)
def test_a_wrong_pack_changes_nothing(
    pinned: Path, tmp_path: Path, members: list[tuple[tarfile.TarInfo, bytes | None]]
) -> None:
    target = _store(tmp_path / "target", {"ner": {"model.onnx": b"kept"}})
    before = _snapshot(target)
    pack = _tar(tmp_path / "bad.tar", members)
    with pytest.raises(PackError):
        install_pack(pack, target, path=pinned)
    assert _snapshot(target) == before
    assert sorted(p.name for p in target.iterdir()) == ["ner"]
    assert not (tmp_path / "outside.bin").exists()


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE])
def test_links_and_folders_are_refused(pinned: Path, tmp_path: Path, kind: bytes) -> None:
    link = tarfile.TarInfo("ner/model.onnx")
    link.type = kind
    link.linkname = "/etc/passwd"
    pack = _tar(tmp_path / "link.tar", [(link, None), *_good_members()[1:]])
    target = tmp_path / "target"
    with pytest.raises(PackError):
        install_pack(pack, target, path=pinned)
    assert sorted(p.name for p in target.iterdir()) == []


def test_a_member_with_a_listed_name_but_a_wrong_hash_is_refused(
    pinned: Path, tmp_path: Path
) -> None:
    same_size = b"\x01onnx" * 1000
    members = [_file("ner/model.onnx", same_size), *_good_members()[1:]]
    with pytest.raises(PackError, match="hash"):
        install_pack(_tar(tmp_path / "bad.tar", members), tmp_path / "target", path=pinned)


@pytest.mark.parametrize(
    "data", [b"", b"not a tar file at all" * 100, b"\x1f\x8b" + b"\x00" * 600], ids=str
)
def test_other_files_are_not_packs(pinned: Path, tmp_path: Path, data: bytes) -> None:
    pack = tmp_path / "file.tar"
    pack.write_bytes(data)
    with pytest.raises(PackError):
        install_pack(pack, tmp_path / "target", path=pinned)


def test_a_compressed_tar_is_not_read(pinned: Path, tmp_path: Path) -> None:
    pack = tmp_path / "models.tar.gz"
    with tarfile.open(pack, "w:gz") as tar:
        for info, data in _good_members():
            tar.addfile(info, io.BytesIO(data or b""))
    with pytest.raises(PackError):
        install_pack(pack, tmp_path / "target", path=pinned)


def test_a_truncated_pack_changes_nothing(pinned: Path, tmp_path: Path) -> None:
    pack = tmp_path / "models.tar"
    make_pack(pack, _store(tmp_path / "source"), path=pinned)
    pack.write_bytes(pack.read_bytes()[:3000])
    target = tmp_path / "target"
    with pytest.raises(PackError):
        install_pack(pack, target, path=pinned)
    assert list(target.iterdir()) == []


@pytest.mark.parametrize(
    "entry",
    [
        {"format": 2, "directories": {}},
        {"format": 1, "directories": {"../up": {"a": {"sha256": "0" * 64, "size": 1}}}},
        {"format": 1, "directories": {"d": {"a/b": {"sha256": "0" * 64, "size": 1}}}},
        {"format": 1, "directories": {"d": {"a": {"sha256": "short", "size": 1}}}},
        {"format": 1, "directories": {"d": {}}},
    ],
)
def test_a_bad_release_list_is_refused(tmp_path: Path, entry: dict[str, object]) -> None:
    path = tmp_path / "release_models.json"
    path.write_text(json.dumps(entry), encoding="utf-8")
    try:
        with pytest.raises(PackError):
            pinned_models(path)
    finally:
        pinned_models.cache_clear()


def test_the_release_pins_the_engines_model_directories() -> None:
    pinned = pinned_models(RELEASE_MODELS)
    assert set(pinned) == {KAZAKH_NER.directory, MODEL_DIRECTORY}
    names = {d: {f.name for f in files} for d, files in pinned.items()}
    assert {"model.onnx", "tokenizer.json", "labels.json", "manifest.json"} <= names[
        KAZAKH_NER.directory
    ]
    assert {"kaz.traineddata", "rus.traineddata", "eng.traineddata", "manifest.json"} <= names[
        MODEL_DIRECTORY
    ]


@pytest.fixture
def _network_unblocked_after() -> Iterator[None]:
    yield
    unblock_network()  # the CLI blocks the network for the process; undo for other tests


@pytest.mark.usefixtures("_network_unblocked_after")
def test_the_cli_installs_and_refuses(
    pinned: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The CLI uses the release's list: here, the test list.
    for function in (model_pack.make_pack, model_pack.install_pack):
        defaults = function.__kwdefaults__
        assert defaults is not None
        monkeypatch.setitem(defaults, "path", pinned)
    monkeypatch.setenv(MODELS_DIR_ENV, str(_store(tmp_path / "source")))
    runner = CliRunner()
    pack = tmp_path / "models.tar"
    assert runner.invoke(app, ["models", "pack", str(pack)]).exit_code == 0
    assert runner.invoke(app, ["models", "pack", str(pack)]).exit_code == 1  # exists
    monkeypatch.setenv(MODELS_DIR_ENV, str(tmp_path / "target"))
    done = runner.invoke(app, ["models", "install", str(pack)])
    assert done.exit_code == 0, done.output
    assert store_matches(tmp_path / "target", pinned) == {"ner": True, "ocr": True}
    (tmp_path / "bad.tar").write_bytes(b"x" * 1024)
    refused = runner.invoke(app, ["models", "install", str(tmp_path / "bad.tar")])
    assert refused.exit_code == 1
    assert "were not installed" in refused.output


def test_the_state_of_a_model_directory(tmp_path: Path) -> None:
    from engine.models.registry import model_state, verify_model_dir

    folder = tmp_path / "model"
    assert model_state(folder) == "missing"
    folder.mkdir()
    (folder / "weights.bin").write_bytes(b"weights")
    digest = hashlib.sha256(b"weights").hexdigest()
    (folder / "manifest.json").write_text(json.dumps({"files": {"weights.bin": digest}}))
    assert model_state(folder) == "verified"
    verify_model_dir.cache_clear()
    (folder / "weights.bin").write_bytes(b"changed")
    assert model_state(folder) == "damaged"
    (folder / "manifest.json").write_text("{not json")
    assert model_state(folder) == "damaged"
    verify_model_dir.cache_clear()


def test_a_huge_extended_header_is_refused_before_it_is_read(pinned: Path, tmp_path: Path) -> None:
    header = tarfile.TarInfo("././@PaxHeader")
    header.type = tarfile.XHDTYPE
    header.size = 1 << 30  # tarfile would read it into memory whole
    pack = tmp_path / "pax.tar"
    pack.write_bytes(header.tobuf(format=tarfile.USTAR_FORMAT) + bytes(4096))
    with pytest.raises(PackError, match="extended header"):
        install_pack(pack, tmp_path / "target", path=pinned)
    assert not (tmp_path / "target").exists()


def test_a_pack_with_too_many_entries_is_refused(pinned: Path, tmp_path: Path) -> None:
    members = [_file(f"ner/extra-{i}", b"") for i in range(100)]
    with pytest.raises(PackError):
        install_pack(_tar(tmp_path / "many.tar", members), tmp_path / "target", path=pinned)


@pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs there")
def test_a_fifo_is_not_waited_for(pinned: Path, tmp_path: Path) -> None:
    import os
    import threading

    fifo = tmp_path / "pack.tar"
    os.mkfifo(fifo)
    # Opening a FIFO for reading waits for a writer: one is there, and keeps it open.
    writer = threading.Thread(target=lambda: open(fifo, "wb").close(), daemon=True)
    writer.start()
    with pytest.raises(PackError, match="not a regular file"):
        install_pack(fifo, tmp_path / "target", path=pinned)
    writer.join(timeout=5)


def test_the_installer_makes_a_new_data_folder_private(
    pinned: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "new-home"
    monkeypatch.setenv("PRIVACY_ENGINE_HOME", str(home))
    monkeypatch.delenv(MODELS_DIR_ENV, raising=False)
    pack = tmp_path / "models.tar"
    make_pack(pack, _store(tmp_path / "source"), path=pinned)
    install_pack(pack, path=pinned)
    assert is_private(home)
    assert store_matches(home / "models", pinned) == {"ner": True, "ocr": True}
