"""Security of the local API (CLAUDE.md §9, ADR 0011): token, Host, Origin, paths, logs."""

import http.client
import logging
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from engine.api.app import create_app
from engine.api.security import (
    MAX_BODY_BYTES,
    PathPolicy,
    TokenFileError,
    check_origins,
    load_or_create_token,
    new_token,
    server_proof,
)
from engine.api.server import bind, serve, server_config
from engine.api.service import Engine
from tests.api.helpers import AUTH, TOKEN, VALUES, Api, deterministic, make_api
from tests.system import is_private, link_folder, needs_links, open_to_everyone

# What the system says of a port another program listens on, in any language.
PORT_TAKEN = "WinError 10048" if sys.platform == "win32" else "in use"
SYSTEM_FILE = "C:\\Windows\\win.ini" if sys.platform == "win32" else "/etc/passwd"


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Api]:
    made = make_api(tmp_path / "docs")
    yield made
    made.engine.shutdown()


ROUTES = [
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/analyze"),
    ("POST", "/api/v1/redact"),
    ("POST", "/api/v1/process"),
    ("GET", "/api/v1/jobs/00000000-0000-0000-0000-000000000000"),
    ("GET", "/api/v1/documents/00000000-0000-0000-0000-000000000000/entities"),
    ("DELETE", "/api/v1/documents/00000000-0000-0000-0000-000000000000"),
    ("GET", "/api/v1/mappings"),
    ("POST", "/api/v1/mappings/00000000-0000-0000-0000-000000000000/restore"),
    ("DELETE", "/api/v1/mappings/00000000-0000-0000-0000-000000000000"),
    ("DELETE", "/api/v1/mappings"),
    ("GET", "/api/v1/openapi.json"),
    ("GET", "/api/v1/no-such-route"),
    ("GET", "/docs"),
]


# --- token ------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": f"Bearer {TOKEN}x"},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": TOKEN},
        {"Authorization": "Bearer "},
    ],
)
def test_every_route_needs_the_token(
    api: Api, method: str, path: str, headers: dict[str, str]
) -> None:
    response = api.client.request(method, path, headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"] == "Bearer"


def test_the_token_is_not_taken_from_the_query(api: Api) -> None:
    assert api.client.get(f"/api/v1/health?token={TOKEN}").status_code == 401


def test_the_scheme_is_case_insensitive(api: Api) -> None:
    response = api.client.get("/api/v1/health", headers={"Authorization": f"bearer {TOKEN}"})
    assert response.status_code == 200


def test_no_interactive_docs(api: Api) -> None:
    assert api.client.get("/docs", headers=AUTH).status_code == 404
    assert api.client.get("/redoc", headers=AUTH).status_code == 404


# --- the server proves itself --------------------------------------------------------

NONCE = "n0nce-of-the-client_0123456789"


def test_the_handshake_proves_the_token_without_asking_for_it(api: Api) -> None:
    response = api.client.get(f"/api/v1/handshake?nonce={NONCE}")
    assert response.status_code == 200
    assert response.json() == {"proof": server_proof(TOKEN, NONCE)}
    assert response.headers["cache-control"] == "no-store"
    # The proof depends on the token and on the nonce.
    assert server_proof(TOKEN + "x", NONCE) != server_proof(TOKEN, NONCE)
    assert server_proof(TOKEN, NONCE + "x") != server_proof(TOKEN, NONCE)
    assert TOKEN not in response.text


@pytest.mark.parametrize(
    "query",
    [
        "",
        "nonce=",
        "nonce=short",
        f"nonce={'a' * 129}",
        "nonce=a%20b" + "c" * 30,
        f"nonce={NONCE}&nonce={NONCE}",
    ],
)
def test_the_handshake_needs_one_proper_nonce(api: Api, query: str) -> None:
    response = api.client.get(f"/api/v1/handshake?{query}")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_nonce"


def test_the_proof_is_the_one_the_application_checks() -> None:
    # The same value is pinned in apps/desktop/src-tauri/src/engine.rs.
    assert server_proof(TOKEN, NONCE) == (
        "b0297bbdd50f03f9d0ba4617c28f9234a7d9f27a30ade169043501789894265f"
    )


def test_the_handshake_is_get_only_and_checks_host_and_origin(api: Api) -> None:
    assert api.client.post(f"/api/v1/handshake?nonce={NONCE}").status_code == 405
    other_host = api.client.get(f"/api/v1/handshake?nonce={NONCE}", headers={"Host": "evil"})
    assert other_host.status_code == 400
    page = api.client.get(
        f"/api/v1/handshake?nonce={NONCE}", headers={"Origin": "https://evil.example"}
    )
    assert page.status_code == 403
    app = api.client.get(
        f"/api/v1/handshake?nonce={NONCE}", headers={"Origin": "tauri://localhost"}
    )
    assert app.headers["access-control-allow-origin"] == "tauri://localhost"


def test_only_the_handshake_is_served_without_the_token(api: Api) -> None:
    assert api.client.get(f"/api/v1/handshake/x?nonce={NONCE}").status_code == 401
    assert api.client.get(f"/api/v1/health?nonce={NONCE}").status_code == 401


# --- host and origin --------------------------------------------------------------------


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8765", "127.0.0.1:9999", "0.0.0.0:8765", ""]
)
def test_other_hosts_are_refused(api: Api, host: str) -> None:
    # A page that rebinds its own name to 127.0.0.1 still sends that name.
    response = api.client.get("/api/v1/health", headers={**AUTH, "Host": host})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_host"


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "LOCALHOST:8765"])
def test_local_hosts_are_served(api: Api, host: str) -> None:
    assert api.client.get("/api/v1/health", headers={**AUTH, "Host": host}).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost:9999"])
def test_other_origins_are_refused(api: Api, origin: str) -> None:
    response = api.client.get("/api/v1/health", headers={**AUTH, "Origin": origin})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers
    preflight = api.client.options(
        "/api/v1/analyze",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 403


def test_the_application_origin_gets_cors(api: Api) -> None:
    preflight = api.client.options(
        "/api/v1/analyze",
        headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == "tauri://localhost"
    assert "authorization" in preflight.headers["access-control-allow-headers"]
    response = api.client.get("/api/v1/health", headers={**AUTH, "Origin": "tauri://localhost"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "tauri://localhost"
    # The token is still required from the application.
    unauthorized = api.client.get("/api/v1/health", headers={"Origin": "tauri://localhost"})
    assert unauthorized.status_code == 401


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "*", "http://localhost.evil.example", "file://"]
)
def test_only_local_origins_can_be_allowed(origin: str) -> None:
    with pytest.raises(ValueError, match="only tauri"):
        check_origins([origin])
    assert check_origins(["http://localhost:1420", "tauri://localhost"])


def test_large_bodies_are_refused(api: Api) -> None:
    body = b'{"path": "' + b"a" * (MAX_BODY_BYTES + 10) + b'"}'
    response = api.client.post(
        "/api/v1/analyze", content=body, headers={**AUTH, "content-type": "application/json"}
    )
    assert response.status_code == 413


# --- paths ------------------------------------------------------------------------------


def analyze(api: Api, path: str) -> tuple[int, str]:
    response = api.post("/analyze", {"path": path})
    body = response.json()
    return response.status_code, body.get("error", {}).get("code", "")


def test_paths_outside_the_allowed_folders(api: Api, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("ИИН 900101300126", encoding="utf-8")
    assert analyze(api, str(outside)) == (403, "path_not_allowed")
    assert analyze(api, str(api.root / ".." / "outside.txt")) == (403, "path_not_allowed")
    assert analyze(api, SYSTEM_FILE) == (403, "path_not_allowed")
    assert analyze(api, "docs/a.txt") == (400, "bad_path")
    assert analyze(api, str(api.root / "a\x00.txt")) == (400, "bad_path")
    assert analyze(api, str(api.root / "missing.txt")) == (404, "file_not_found")
    assert analyze(api, str(api.root)) == (400, "not_a_file")


def test_hidden_and_denied_folders(api: Api) -> None:
    for folder in (".ssh", "appdata"):
        (api.root / folder).mkdir()
        (api.root / folder / "key.txt").write_text("secret", encoding="utf-8")
        assert analyze(api, str(api.root / folder / "key.txt")) == (403, "path_not_allowed")
    (api.root / ".hidden.txt").write_text("secret", encoding="utf-8")
    assert analyze(api, str(api.root / ".hidden.txt")) == (403, "path_not_allowed")


def test_a_linked_folder_is_followed_before_the_check(api: Api, tmp_path: Path) -> None:
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    link_folder(api.root / "escape-dir", tmp_path)
    assert analyze(api, str(api.root / "escape-dir" / "outside.txt")) == (403, "path_not_allowed")


@needs_links
def test_symbolic_links_are_followed_before_the_check(api: Api, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (api.root / "escape.txt").symlink_to(outside)
    assert analyze(api, str(api.root / "escape.txt")) == (403, "path_not_allowed")
    (api.root / "inside.txt").write_text("ИИН 900101300126", encoding="utf-8")
    (api.root / "link.txt").symlink_to(api.root / "inside.txt")
    assert analyze(api, str(api.root / "link.txt"))[0] == 202


def test_output_paths(api: Api, tmp_path: Path) -> None:
    document_id = api.analyzed()

    def redact(path: str, **extra: object) -> tuple[int, str]:
        response = api.post("/redact", {"document_id": document_id, "output_path": path, **extra})
        return response.status_code, response.json().get("error", {}).get("code", "")

    assert redact(str(tmp_path / "out.txt")) == (403, "path_not_allowed")
    assert redact(str(api.root / ".out.txt")) == (400, "bad_output_name")
    assert redact(str(api.root / "missing" / "out.txt")) == (404, "file_not_found")
    assert redact(str(api.root / "a.txt"), overwrite=True) == (409, "output_is_source")


@needs_links
def test_an_output_is_never_written_through_a_link(api: Api, tmp_path: Path) -> None:
    (api.root / "link-out.txt").symlink_to(tmp_path / "target.txt")
    response = api.post(
        "/redact",
        {
            "document_id": api.analyzed(),
            "output_path": str(api.root / "link-out.txt"),
            "overwrite": True,
        },
    )
    assert (response.status_code, response.json()["error"]["code"]) == (403, "path_not_allowed")
    assert not (tmp_path / "target.txt").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
def test_another_computer_is_never_asked_for_a_file(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Looking at ``\\\\server\\share`` connects to the server and signs in there."""
    looked: list[str] = []
    real = Path.resolve

    def resolve(self: Path, strict: bool = False) -> Path:
        looked.append(str(self))
        return real(self, strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    remote = [
        r"\\192.0.2.1\share\a.txt",
        "//192.0.2.1/share/a.txt",
        r"\\?\UNC\192.0.2.1\share\a.txt",
    ]
    for path in (*remote, "\\\\.\\pipe\\x", f"{api.root}\\a.txt:hidden"):
        assert analyze(api, path) == (403, "path_not_allowed"), path
        response = api.post("/process", {"path": str(api.root / "a.txt"), "output_path": path})
        assert response.status_code in (400, 403, 404, 422), path
    assert not any("192.0.2.1" in path or "pipe" in path for path in looked)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
def test_a_device_is_no_output_file(api: Api) -> None:
    document_id = api.analyzed()
    for name in ("NUL", "con.txt", "COM1"):
        response = api.post(
            "/redact", {"document_id": document_id, "output_path": str(api.root / name)}
        )
        assert response.json()["error"]["code"] == "bad_output_name", name


def test_errors_name_no_path_and_no_value(api: Api, tmp_path: Path) -> None:
    name = "Иванов_Иван_договор.txt"
    probes = [
        api.post("/analyze", {"path": str(tmp_path / name)}),
        api.post("/analyze", {"path": str(api.root / name)}),
        api.post("/analyze", {"path": str(api.root / ".x" / name)}),
    ]
    for response in probes:
        assert response.status_code >= 400
        assert "Иванов" not in response.text
        assert str(tmp_path) not in response.text


def test_default_policy_keeps_the_application_folder_out(tmp_path: Path) -> None:
    policy = PathPolicy()
    assert Path.home().resolve() in policy.roots
    assert any(Path(d).name in ("privacy-engine", "Library", "AppData") for d in policy.denied)


# --- logs -------------------------------------------------------------------------------


def test_a_whole_workflow_logs_no_value_and_no_file_name(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    document_id = api.analyzed("Ким_договор.txt")
    entities = api.get(f"/documents/{document_id}/entities").json()["entities"]
    api.post(
        f"/documents/{document_id}/decisions",
        {"decisions": [{"entity_id": entities[0]["id"], "status": "approved"}]},
    )
    accepted = api.post(
        "/redact", {"document_id": document_id, "output_path": str(api.root / "out.txt")}
    ).json()
    api.wait(accepted["job_id"])
    api.post("/analyze", {"path": "/etc/passwd"})
    text = caplog.text
    for value in (*VALUES, "Ким_договор", str(api.root)):
        assert value not in text


# --- token file -------------------------------------------------------------------------


def test_the_token_file_is_private(tmp_path: Path) -> None:
    token, path = load_or_create_token(tmp_path / "home")
    assert len(token) >= 40
    assert is_private(path)
    assert is_private(path.parent)
    again, _ = load_or_create_token(tmp_path / "home")
    assert again == token


def test_an_unsafe_token_file_is_refused(tmp_path: Path) -> None:
    _, path = load_or_create_token(tmp_path / "home")
    open_to_everyone(path)
    with pytest.raises(TokenFileError, match="readable by others"):
        load_or_create_token(tmp_path / "home")
    path.unlink()
    path.write_text("short")
    os.chmod(path, 0o600)
    with pytest.raises(TokenFileError, match="damaged"):
        load_or_create_token(tmp_path / "home")


@needs_links
def test_a_link_in_place_of_the_token_file_is_not_followed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _, path = load_or_create_token(home)
    # Another file: replaced by a new token, never written through.
    target = tmp_path / "elsewhere"
    target.write_text("kept")
    path.unlink()
    path.symlink_to(target)
    new_token(home)
    assert target.read_text() == "kept"
    assert not path.is_symlink()
    if sys.platform != "win32":  # there, only the folder's own user could put a link in it
        path.unlink()
        path.symlink_to(target)
        target.write_text("x" * 50)
        with pytest.raises(TokenFileError):
            load_or_create_token(home)


def test_a_new_token_replaces_the_old_one(tmp_path: Path) -> None:
    home = tmp_path / "home"
    first, path = load_or_create_token(home)
    second, again = new_token(home)
    assert again == path
    assert second != first
    assert load_or_create_token(home)[0] == second
    assert is_private(path)
    assert [p.name for p in home.iterdir()] == ["api-token"]  # no temporary file left


def test_a_data_folder_others_can_write_to_is_refused(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    open_to_everyone(home, write=True)
    with pytest.raises(TokenFileError, match="writable by others"):
        new_token(home)
    with pytest.raises(TokenFileError, match="writable by others"):
        load_or_create_token(home)


@pytest.mark.enable_socket
def test_the_token_is_kept_when_the_port_is_taken(tmp_path: Path) -> None:
    """An engine already on the port keeps working: its token is not replaced."""
    home = tmp_path / "home"
    token, _ = new_token(home)
    held = bind(0)
    try:
        with pytest.raises(OSError, match=PORT_TAKEN):
            serve(port=held.getsockname()[1], token_dir=home, analyzer_factory=deterministic)
    finally:
        held.close()
    assert load_or_create_token(home)[0] == token


# --- telemetry and the real server -------------------------------------------------------


def test_fastapi_telemetry_is_off(api: Api) -> None:
    app = api.client.app
    config = app._telemetry  # type: ignore[attr-defined]
    assert not any(config[k] for k in ("tracing", "metrics", "logs", "operation_spans"))
    assert config["auto_configure"] is False
    assert config["exclude"]({}) is True
    assert not app._native_telemetry.enabled()  # type: ignore[attr-defined]


@pytest.mark.enable_socket
def test_the_server_listens_on_loopback_only(tmp_path: Path) -> None:
    sock = bind(0)
    host, port = sock.getsockname()
    assert host == "127.0.0.1"
    engine = Engine(deterministic)
    app = create_app(engine, token=TOKEN, port=port, paths=PathPolicy((tmp_path,)))
    server = uvicorn.Server(server_config(app))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/api/v1/health", headers=AUTH)
        response = connection.getresponse()
        assert response.status == 200
        assert response.getheader("server") is None
        connection.close()
    finally:
        server.should_exit = True
        thread.join(5)
        engine.shutdown()
        sock.close()


@pytest.mark.enable_socket
def test_a_restarted_server_gets_its_port_back() -> None:
    """Connections the server closed linger in TIME_WAIT; they must not keep a restarted
    engine (the application opened again) from its port."""
    import socket

    first = bind(0)
    port = first.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port), timeout=5)
    accepted, _ = first.accept()
    accepted.close()  # the server side closes first: its end goes to TIME_WAIT
    client.recv(1)
    client.close()
    first.close()
    again = bind(port)
    assert again.getsockname() == ("127.0.0.1", port)
    again.close()


@pytest.mark.enable_socket
def test_a_second_server_on_the_port_is_refused() -> None:
    import errno

    first = bind(0)
    try:
        with pytest.raises(OSError, match=PORT_TAKEN) as refused:
            bind(first.getsockname()[1]).close()
        assert refused.value.errno == errno.EADDRINUSE
    finally:
        first.close()


@pytest.mark.enable_socket
def test_the_server_stops_when_its_parent_closes_stdin(tmp_path: Path) -> None:
    import socket
    import subprocess
    import sys

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(  # noqa: S603 - our own interpreter and arguments
        [
            sys.executable,
            "-m",
            "engine.cli.main",
            "serve",
            "--port",
            str(port),
            "--exit-with-stdin",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "PRIVACY_ENGINE_HOME": str(tmp_path / "home")},
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError("the server did not start")
        assert process.poll() is None
        assert process.stdin is not None
        process.stdin.close()  # the application quit or crashed
        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.kill()
