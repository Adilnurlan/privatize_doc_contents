"""The download of the models (ADR 0041): a separate script that fetches the model pack and
installs it as any pack. The server here is a small one on this computer, the models are
small invented files."""

from __future__ import annotations

import functools
import hashlib
import importlib.util
import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from engine.models.pack import RELEASE_MODELS, PackError, make_pack, pinned_files, pinned_models
from engine.models.registry import MODELS_DIR_ENV

ROOT = Path(__file__).resolve().parents[2]
FILES = {
    "ner": {"model.onnx": bytes(range(256)) * 9000, "manifest.json": b'{"files": {}}\n'},
    "ocr": {"kaz.traineddata": b"kaz" * 500, "manifest.json": b"{}\n"},
}

pytestmark = pytest.mark.enable_socket


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    data = b""
    status = 200
    ranges = True  # whether it can send the rest of a file
    stop_after: int | None = None  # breaks the connection off after so many bytes
    seen: list[dict[str, str]]

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A download the script gave up is no error of the server's."""


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        server = self.server
        server.seen.append({k.lower(): v for k, v in self.headers.items()})
        if server.status != 200:
            self.send_error(server.status)
            return
        first = 0
        if server.ranges and (asked := self.headers.get("Range")):
            first = int(asked.removeprefix("bytes=").removesuffix("-"))
            if first >= len(server.data):
                self.send_error(416)
                return
            self.send_response(206)
            last = len(server.data) - 1
            self.send_header("Content-Range", f"bytes {first}-{last}/{len(server.data)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(server.data) - first))
        self.end_headers()
        self.wfile.write(server.data[first:][: server.stop_after])

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def server() -> Iterator[_Server]:
    with _Server(("127.0.0.1", 0), _Handler) as made:
        made.seen = []
        threading.Thread(target=made.serve_forever, daemon=True).start()
        yield made
        made.shutdown()


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "download_models", ROOT / "scripts" / "download_models.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    """The script, with the list of the invented models in place of the release's."""
    pinned = tmp_path / "release_models.json"
    directories = {
        d: {n: {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)} for n, b in f.items()}
        for d, f in FILES.items()
    }
    pinned.write_text(json.dumps({"format": 1, "directories": directories}), encoding="utf-8")
    module = _script()
    for name in ("install_pack", "store_matches", "pinned_files"):
        monkeypatch.setattr(module, name, functools.partial(getattr(module, name), path=pinned))
    monkeypatch.setenv(MODELS_DIR_ENV, str(tmp_path / "store"))
    yield module
    pinned_models.cache_clear()


@pytest.fixture
def pack(tmp_path: Path, script: ModuleType) -> bytes:
    source = tmp_path / "source"
    for directory, contents in FILES.items():
        (source / directory).mkdir(parents=True)
        for name, data in contents.items():
            (source / directory / name).write_bytes(data)
    made = tmp_path / "models.tar"
    make_pack(made, source, path=tmp_path / "release_models.json")
    return made.read_bytes()


def _address(server: _Server) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}/privacy-engine-models.tar"


def _installed(store: Path) -> dict[str, dict[str, bytes]]:
    return {
        d.name: {f.name: f.read_bytes() for f in d.iterdir()} for d in store.iterdir() if d.is_dir()
    }


def test_the_models_are_fetched_and_installed(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data = pack
    store = tmp_path / "store"
    assert script.download(_address(server), store) == ["ner", "ocr"]
    assert _installed(store) == FILES
    assert sorted(p.name for p in store.iterdir()) == ["ner", "ocr"]  # nothing left over
    # What is installed is not fetched again.
    assert script.download(_address(server), store) == []
    assert len(server.seen) == 1


def test_the_request_says_nothing_about_this_computer(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data = pack
    script.download(_address(server), tmp_path / "store")
    (headers,) = server.seen
    assert set(headers) == {"accept-encoding", "host", "user-agent", "connection"}
    assert headers["user-agent"] == "privacy-engine-models"


def test_a_download_that_broke_off_goes_on(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data, server.stop_after = pack, 1_500_000
    store = tmp_path / "store"
    with pytest.raises(script.DownloadError, match="run the script again"):
        script.download(_address(server), store)
    assert (store / script.PARTIAL).read_bytes() == pack[:1_500_000]
    server.stop_after = None
    assert script.download(_address(server), store) == ["ner", "ocr"]
    assert server.seen[1]["range"] == "bytes=1500000-"
    assert _installed(store) == FILES


def test_a_server_that_only_sends_whole_files_starts_anew(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data, server.ranges = pack, False
    store = tmp_path / "store"
    store.mkdir()
    (store / script.PARTIAL).write_bytes(pack[:70_000])
    assert script.download(_address(server), store) == ["ner", "ocr"]
    assert _installed(store) == FILES


def test_a_whole_download_is_only_installed(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data = pack
    store = tmp_path / "store"
    store.mkdir()
    (store / script.PARTIAL).write_bytes(pack)
    assert script.download(_address(server), store) == ["ner", "ocr"]


def test_other_models_are_not_installed_and_not_kept(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    store = tmp_path / "store"
    (store / "ner").mkdir(parents=True)
    (store / "ner" / "model.onnx").write_bytes(b"the models of before")
    at = pack.index(FILES["ner"]["model.onnx"][:512]) + 5000
    server.data = pack[:at] + b"\xff\xfe" + pack[at + 2 :]
    with pytest.raises(PackError, match="hash"):
        script.download(_address(server), store)
    assert _installed(store) == {"ner": {"model.onnx": b"the models of before"}}
    assert [p.name for p in store.iterdir()] == ["ner"]


def test_a_larger_file_is_not_fetched(
    server: _Server, script: ModuleType, pack: bytes, tmp_path: Path
) -> None:
    server.data = pack + bytes(script._TAR_OVERHEAD)
    store = tmp_path / "store"
    with pytest.raises(script.DownloadError, match="larger"):
        script.download(_address(server), store)
    assert not (store / script.PARTIAL).exists()


def test_a_full_disk_is_said_before_the_download(
    server: _Server,
    script: ModuleType,
    pack: bytes,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    free = type("Usage", (), {"free": 1000})()
    monkeypatch.setattr(script.shutil, "disk_usage", lambda _path: free)
    with pytest.raises(script.DownloadError, match="disk space"):
        script.download(_address(server), tmp_path / "store")
    assert server.seen == []


def test_what_went_wrong_is_said(
    server: _Server,
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def run() -> str:
        # The address is a default of the function: the script itself takes no other.
        monkeypatch.setattr(script.download, "__defaults__", (_address(server), None))
        assert script.main() == 1
        return capsys.readouterr().err

    server.status = 404
    assert "README" in run()
    server.status = 503
    assert "answered 503" in run()
    server.shutdown()
    server.server_close()
    assert "no connection" in run()


def test_a_download_stays_on_https(script: ModuleType) -> None:
    assert script.PACK_URL.startswith("https://github.com/")
    handler = script._StayOnHttps()
    request = urllib.request.Request(  # noqa: S310 (not opened)
        script.PACK_URL, headers={"Range": "bytes=5-"}
    )
    with pytest.raises(script.DownloadError, match="unencrypted"):
        handler.redirect_request(request, None, 302, "Found", {}, "http://example.kz/models.tar")
    followed = handler.redirect_request(
        request, None, 302, "Found", {}, "https://example.kz/models.tar"
    )
    assert followed.get_header("Range") == "bytes=5-"


def test_other_models_need_another_release() -> None:
    """The tag names the pack of exactly this list. When the list changes: a new tag in
    scripts/download_models.py, a new release with the new pack, and the new sum here."""
    files = sorted((f.member, f.sha256, f.size) for f in pinned_files(RELEASE_MODELS).values())
    assert (_script().MODELS_TAG, hashlib.sha256(repr(files).encode()).hexdigest()) == (
        "models-1",
        "93d67ec783523d55a12c5aac1f0d57724e9d0634576e7b829d426d8371e272af",
    )
