"""The window in a browser on this computer (ADR 0043): the page, and the way in.

:class:`WebWindow` stands in front of the API and serves three things:

* **The page**: a fixed set of files, read once at the start (:func:`read_page`). A request
  can only name one of them, so there is no path to go astray in. They hold no secret.
* **The way in**, ``POST /enter``: a code for the API's token. The command that started
  the engine makes the codes and gives them to it through a pipe; each works once, for a
  few minutes, and a new one replaces the one before (:class:`Entry`).
* **The API** under ``/api/``, guarded as always (:class:`engine.api.security.RequestGuard`).

The page's policy lets it talk to this engine only, and no other page can frame or embed it.
"""

from __future__ import annotations

import hmac
import json
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from starlette.types import ASGIApp, Receive, Scope, Send

from engine.api.errors import ApiError

__all__ = ["ENTER_PATH", "Entry", "PageFile", "PageNotBuilt", "WebWindow", "read_page"]

ENTER_PATH = "/enter"
CODE_SECONDS = 300
_MAX_CODE = 128
_TYPES = {
    ".html": b"text/html; charset=utf-8",
    ".js": b"text/javascript; charset=utf-8",
    ".css": b"text/css; charset=utf-8",
    ".svg": b"image/svg+xml",
    ".png": b"image/png",
    ".woff2": b"font/woff2",
}
# The styles are Emotion's, which puts them into the page as it runs.
_POLICY = (
    b"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    b"img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
    b"form-action 'none'; frame-ancestors 'none'"
)
_SAFE = [
    (b"content-security-policy", _POLICY),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cache-control", b"no-store"),
]


class PageNotBuilt(RuntimeError):
    """There is no built page in the folder."""


@dataclass(frozen=True)
class PageFile:
    kind: bytes
    data: bytes


def read_page(folder: Path) -> dict[str, PageFile]:
    """The built page by address: ``index.html`` as ``/``, and the files of ``assets``.
    Files of other kinds (source maps) and links are left out."""
    index = folder / "index.html"
    if not index.is_file():
        raise PageNotBuilt("the page is not built")
    page = {"/": PageFile(_TYPES[".html"], index.read_bytes())}
    for path in sorted((folder / "assets").glob("*")):
        kind = _TYPES.get(path.suffix)
        if kind is not None and path.is_file() and not path.is_symlink():
            page[f"/assets/{path.name}"] = PageFile(kind, path.read_bytes())
    return page


class Entry:
    """The code that opens the window: one at a time, for one use, for a few minutes."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._code: tuple[bytes, float] | None = None

    def allow(self, code: str) -> None:
        """Let this code in, and no earlier one."""
        with self._lock:
            self._code = (code.encode(), self._clock() + CODE_SECONDS)

    def take(self, code: bytes) -> bool:
        """Whether the code is the one let in; then it is used up. A wrong one changes
        nothing: it must not be able to shut out the person who has the right one."""
        with self._lock:
            if self._code is None:
                return False
            expected, until = self._code
            if self._clock() > until:
                self._code = None
                return False
            if not hmac.compare_digest(code, expected):
                return False
            self._code = None
            return True


class WebWindow:
    """ASGI: the page and the way in; everything under ``/api/`` goes to the API."""

    def __init__(
        self, api: ASGIApp, *, page: Mapping[str, PageFile], entry: Entry, token: str, port: int
    ) -> None:
        self.api = api
        self.page = page
        self.entry = entry
        self.token = token
        self.host = f"127.0.0.1:{port}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith("/api/"):
            await self.api(scope, receive, send)
            return
        # As in RequestGuard: a site that rebinds its name to 127.0.0.1 sends its own name.
        # Only the address, not "localhost": that would be another origin than the API's.
        if _headers(scope, b"host") != [self.host]:
            await _fail(send, 400, "bad_host", "The Host header is not allowed.")
        elif scope["path"] == ENTER_PATH:
            await self._enter(scope, receive, send)
        elif scope["method"] not in ("GET", "HEAD"):
            await _fail(send, 405, "method_not_allowed", "Use GET.")
        elif (file := self.page.get(scope["path"])) is None:
            await _fail(send, 404, "not_found", "There is no such page.")
        else:
            await _send(send, 200, file.kind, file.data, head=scope["method"] == "HEAD")

    async def _enter(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] != "POST":
            await _fail(send, 405, "method_not_allowed", "Use POST.")
            return
        # A browser always says where a POST comes from: only this page may send a code.
        if _headers(scope, b"origin") != [b"http://" + self.host]:
            await _fail(send, 403, "bad_origin", "The Origin is not allowed.")
            return
        code = b""
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return  # the browser is gone
            code += message.get("body", b"")
            more = message.get("more_body", False)
            if len(code) > _MAX_CODE:
                await _fail(send, 413, "body_too_large", "The request body is too large.")
                return
        if not self.entry.take(code):
            await _fail(send, 403, "bad_code", "The code was used already or is too old.")
            return
        body = json.dumps({"token": self.token}).encode()
        await _send(send, 200, b"application/json", body)


def _headers(scope: Scope, name: bytes) -> list[bytes]:
    return [value for key, value in scope["headers"] if key.lower() == name]


async def _fail(send: Send, status: int, code: str, message: str) -> None:
    await _send(send, status, b"application/json", ApiError(status, code, message).body())


async def _send(send: Send, status: int, kind: bytes, body: bytes, *, head: bool = False) -> None:
    headers = [
        (b"content-type", kind),
        (b"content-length", str(len(body)).encode()),
        *_SAFE,
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": b"" if head else body})
