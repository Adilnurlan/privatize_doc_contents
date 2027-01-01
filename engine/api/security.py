"""Security of the local API: the token, the request guard, and the file path policy.

* **Token.** A random token in ``api-token`` in the application data directory, mode
  0600 in a 0700 directory, made anew each time the server starts (once it holds its
  port). A token file that others can read, or that another user owns, is refused, and
  so is a data directory others can write to. Every request carries the token as
  ``Authorization: Bearer <token>``; it is compared in constant time.
* **The server proves itself.** Another user of the computer can listen on the port
  while the engine is not running. A client that sent the token there would give it
  away. So before it sends anything, a client asks ``GET /api/v1/handshake?nonce=…``.
  This needs no token, and the answer is an HMAC of its nonce with the token
  (:func:`server_proof`), which only a holder of the token can compute.
* **Guard.** Only ``Host: 127.0.0.1:<port>`` or ``localhost:<port>`` is served (a web
  page that rebinds its own domain to 127.0.0.1 sends its own host name), only listed
  ``Origin`` values are accepted (a page in a browser always sends one), and request
  bodies are small JSON: documents are read from disk. Only an engine made for a browser
  (ADR 0043) takes one as the body of a request, on one route, up to the size a file on
  disk may have.
* **Paths.** A client names files by absolute path. A path is allowed only inside the
  allowed roots (by default the user's home directory), after resolving symbolic links,
  and never inside a hidden directory (``~/.ssh``), the application data directory
  (token, models) or ``~/Library``. An input must be a regular file; an output goes into
  an existing allowed directory, never over the input, and over an existing file only
  when asked. On Windows only paths on a drive are looked at, never another computer's.

Error messages never contain a path or a value: a path may hold a person's name.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import stat
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from engine.api.errors import ApiError
from engine.core.pipeline.files import MAX_SOURCE_BYTES
from engine.paths import (
    UnsafeFolderError,
    app_data_dir,
    create_private,
    open_to_others,
    private_dir,
    replace_private,
)

__all__ = [
    "DEFAULT_ORIGINS",
    "HANDSHAKE_PATH",
    "MAX_BODY_BYTES",
    "TOKEN_FILE",
    "UPLOAD_PATH",
    "PathPolicy",
    "RequestGuard",
    "TokenFileError",
    "check_origins",
    "load_or_create_token",
    "new_token",
    "server_proof",
    "token_path",
]

TOKEN_FILE = "api-token"  # noqa: S105 - a file name, not a secret
MAX_BODY_BYTES = 1 * 2**20
UPLOAD_PATH = "/api/v1/upload"
_DRIVE = re.compile(r"[A-Za-z]:")
# The origins of a Tauri 2 window on macOS / Linux and on Windows.
DEFAULT_ORIGINS = ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost")


_LOCAL_ORIGIN = re.compile(
    r"(?:tauri://localhost|https?://(?:tauri\.localhost|localhost|127\.0\.0\.1)(?::\d{1,5})?)"
)


def check_origins(origins: Iterable[str]) -> tuple[str, ...]:
    """The origins, if every one is the desktop application's or a local one."""
    checked = tuple(origins)
    for origin in checked:
        if not _LOCAL_ORIGIN.fullmatch(origin):
            raise ValueError(
                "only tauri://localhost and http(s)://localhost or 127.0.0.1 origins are allowed"
            )
    return checked


# --- token ------------------------------------------------------------------------------


class TokenFileError(RuntimeError):
    """The token file exists but is unsafe or unreadable."""


def token_path(directory: Path | None = None) -> Path:
    return (directory or app_data_dir()) / TOKEN_FILE


def load_or_create_token(directory: Path | None = None) -> tuple[str, Path]:
    """The install's token and its file, created on first use."""
    directory = _private_directory(directory or app_data_dir())
    path = directory / TOKEN_FILE
    try:
        fd = create_private(path)
    except FileExistsError:
        return _read_token(path), path
    token = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(token + "\n")
    return token, path


def new_token(directory: Path | None = None) -> tuple[str, Path]:
    """A new token in the token file, replacing the old one: a token that leaked (sent to
    a program that held the port) stops working when the engine starts again."""
    directory = _private_directory(directory or app_data_dir())
    path = directory / TOKEN_FILE
    token = secrets.token_urlsafe(32)
    replace_private(path, token + "\n")
    return token, path


def _private_directory(directory: Path) -> Path:
    """The data directory (:func:`engine.paths.private_dir`): another user's token file
    must not be put there."""
    try:
        return private_dir(directory)
    except UnsafeFolderError as error:
        raise TokenFileError(str(error)) from None


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


# --- the server's proof -----------------------------------------------------------------

HANDSHAKE_PATH = "/api/v1/handshake"
_PROOF_CONTEXT = b"privacy-engine handshake v1\n"
_NONCE = re.compile(r"[A-Za-z0-9_-]{22,128}")


def server_proof(token: str, nonce: str) -> str:
    """HMAC-SHA256 of the client's nonce, keyed with the token, in hex."""
    return hmac.new(token.encode(), _PROOF_CONTEXT + nonce.encode(), "sha256").hexdigest()


def _read_token(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except OSError as error:
        raise TokenFileError(f"cannot open the token file: {error.strerror}") from None
    with os.fdopen(fd, encoding="ascii") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise TokenFileError("the token file is not a regular file")
        if sys.platform != "win32" and info.st_uid != os.getuid():
            raise TokenFileError("the token file belongs to another user")
        if open_to_others(path, info):
            raise TokenFileError(
                "the token file is readable by others: delete it to create a new one"
            )
        token = handle.read().strip()
    if len(token) < 32:
        raise TokenFileError("the token file is empty or damaged: delete it to create one")
    return token


# --- request guard ----------------------------------------------------------------------


class RequestGuard:
    """ASGI middleware: Host, Origin, body size and the bearer token, before anything.

    CORS preflight requests from an allowed origin are answered here (they carry no
    token by design); every other request without the token is refused, unknown paths
    included, so the API cannot be probed.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        token: str,
        port: int,
        origins: Iterable[str] = DEFAULT_ORIGINS,
        uploads: bool = False,
    ) -> None:
        self.app = app
        self.uploads = uploads
        self.token = token.encode()
        self.hosts = {f"127.0.0.1:{port}".encode(), f"localhost:{port}".encode()}
        self.origins = {o.encode() for o in check_origins(origins)}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await _respond(send, 403, "forbidden", "Only HTTP requests are served.")
            return
        headers: dict[bytes, list[bytes]] = {}
        for name, value in scope["headers"]:
            headers.setdefault(name.lower(), []).append(value)

        hosts = headers.get(b"host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self.hosts:
            await _respond(send, 400, "bad_host", "The Host header is not allowed.")
            return
        origins = headers.get(b"origin", [])
        if len(origins) > 1 or (origins and origins[0] not in self.origins):
            await _respond(send, 403, "bad_origin", "The Origin is not allowed.")
            return
        origin = origins[0] if origins else None

        if scope["method"] == "OPTIONS" and origin and b"access-control-request-method" in headers:
            await _preflight(send, origin)
            return

        if scope["path"] == HANDSHAKE_PATH:
            await self._handshake(scope, send, origin)
            return

        authorizations = headers.get(b"authorization", [])
        if len(authorizations) != 1 or not _bearer_matches(authorizations[0], self.token):
            await _respond(send, 401, "unauthorized", "A valid token is required.", origin)
            return

        uploaded = self.uploads and scope["path"] == UPLOAD_PATH
        limit = MAX_SOURCE_BYTES if uploaded else MAX_BODY_BYTES
        lengths = headers.get(b"content-length", [])
        if any(not v.isdigit() or int(v) > limit for v in lengths):
            await _respond(send, 413, "body_too_large", "The request body is too large.", origin)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise ApiError(413, "body_too_large", "The request body is too large.")
            return message

        async def send_with_cors(message: Message) -> None:
            if origin and message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *_cors_headers(origin)]
            await send(message)

        await self.app(scope, limited_receive, send_with_cors)

    async def _handshake(self, scope: Scope, send: Send, origin: bytes | None) -> None:
        """The proof for the client's nonce; no token needed, nothing else answered."""
        if scope["method"] != "GET":
            await _respond(send, 405, "method_not_allowed", "Use GET.", origin)
            return
        nonces = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("nonce", [])
        if len(nonces) != 1 or not _NONCE.fullmatch(nonces[0]):
            await _respond(
                send,
                400,
                "bad_nonce",
                "A nonce of 22 to 128 characters (letters, digits, - and _) is required.",
                origin,
            )
            return
        body = json.dumps({"proof": server_proof(self.token.decode(), nonces[0])}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"cache-control", b"no-store"),
            *(_cors_headers(origin) if origin else []),
        ]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": body})


def _bearer_matches(header: bytes, token: bytes) -> bool:
    scheme, _, value = header.partition(b" ")
    return scheme.lower() == b"bearer" and hmac.compare_digest(value.strip(), token)


def _cors_headers(origin: bytes) -> list[tuple[bytes, bytes]]:
    return [(b"access-control-allow-origin", origin), (b"vary", b"Origin")]


async def _preflight(send: Send, origin: bytes) -> None:
    headers = [
        *_cors_headers(origin),
        (b"access-control-allow-methods", b"GET, POST, DELETE"),
        (b"access-control-allow-headers", b"authorization, content-type"),
        (b"access-control-max-age", b"600"),
        (b"content-length", b"0"),
    ]
    await send({"type": "http.response.start", "status": 204, "headers": headers})
    await send({"type": "http.response.body", "body": b""})


async def _respond(
    send: Send, status: int, code: str, message: str, origin: bytes | None = None
) -> None:
    body = ApiError(status, code, message).body()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
        *(_cors_headers(origin) if origin else []),
    ]
    if status == 401:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


# --- paths ------------------------------------------------------------------------------


@dataclass(frozen=True)
class PathPolicy:
    roots: Sequence[Path] = field(default_factory=lambda: (Path.home(),))
    denied: Sequence[Path] = field(default_factory=lambda: _default_denied())

    def __post_init__(self) -> None:
        object.__setattr__(self, "roots", tuple(_resolved(r) for r in self.roots))
        object.__setattr__(self, "denied", tuple(_resolved(d) for d in self.denied))

    def input_file(self, raw: str) -> Path:
        """An existing regular file the client may read."""
        path = self._allowed(raw)
        try:
            info = path.stat()
        except OSError:
            raise ApiError(404, "file_not_found", "The file does not exist.") from None
        if not stat.S_ISREG(info.st_mode):
            raise ApiError(400, "not_a_file", "The path is not a regular file.")
        if not os.access(path, os.R_OK):
            raise ApiError(403, "not_readable", "The file is not readable.")
        return path

    def output_file(self, raw: str, *, source: Path | None, overwrite: bool) -> Path:
        """A file the engine may write: in an allowed directory, not the source."""
        given = self._absolute(raw)
        name = given.name
        if not name or name.startswith(".") or name in ("..",) or given.is_reserved():
            raise ApiError(400, "bad_output_name", "The output file name is not allowed.")
        directory = self._allowed(str(given.parent))
        if not directory.is_dir():
            raise ApiError(400, "not_a_directory", "The output directory does not exist.")
        path = directory / name
        if path.is_symlink():
            raise ApiError(403, "path_not_allowed", "The output path is not allowed.")
        if path.exists():
            if source is not None and path.resolve() == source:
                raise ApiError(409, "output_is_source", "The output would replace the source.")
            if not path.is_file():
                raise ApiError(400, "not_a_file", "The output path is not a regular file.")
            if not overwrite:
                raise ApiError(409, "output_exists", "The output file exists.")
        if not os.access(directory, os.W_OK):
            raise ApiError(403, "not_writable", "The output directory is not writable.")
        return path

    def _absolute(self, raw: str) -> Path:
        if not raw or "\x00" in raw or len(raw) > 4096:
            raise ApiError(400, "bad_path", "The path is not valid.")
        path = Path(raw)
        if not path.is_absolute():
            raise ApiError(400, "bad_path", "The path must be absolute.")
        if sys.platform == "win32" and not _on_a_drive(path):
            raise ApiError(403, "path_not_allowed", "The path is outside the allowed folders.")
        return path

    def _allowed(self, raw: str) -> Path:
        path = self._absolute(raw)
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError:
            raise ApiError(404, "file_not_found", "The file does not exist.") from None
        except (OSError, RuntimeError):
            raise ApiError(400, "bad_path", "The path cannot be resolved.") from None
        for root in self.roots:
            if not resolved.is_relative_to(root):
                continue
            inside = resolved.relative_to(root).parts
            if any(part.startswith(".") for part in inside):
                break
            if any(resolved.is_relative_to(denied) for denied in self.denied):
                break
            return resolved
        raise ApiError(403, "path_not_allowed", "The path is outside the allowed folders.")


def _on_a_drive(path: Path) -> bool:
    """On Windows, a plain path on a drive (``C:\\…``). Another computer's (``\\\\server``)
    must be refused before it is looked at: looking connects to it, and signs in. A colon
    further on names a hidden stream of a file."""
    return _DRIVE.fullmatch(path.drive) is not None and ":" not in str(path)[2:]


def _resolved(path: Path) -> Path:
    return path.expanduser().resolve()


def _default_denied() -> tuple[Path, ...]:
    denied = [app_data_dir()]
    if sys.platform == "darwin":
        denied.append(Path.home() / "Library")
    if sys.platform == "win32":
        denied.append(Path.home() / "AppData")
    return tuple(denied)
