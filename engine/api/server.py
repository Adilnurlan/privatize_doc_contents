"""Run the local API: ``privacy-engine serve``, and the window in a browser with it
(``privacy-engine web``, ADR 0043).

The socket is bound here, to 127.0.0.1 only, before uvicorn sees it: there is no option
to listen on another address. Network access stays blocked for the process (the guard
refuses outbound connections; accepting on loopback is not one). Uvicorn's access log
and its own logging setup are off: the engine's scrubbing log handler is the only one.
"""

from __future__ import annotations

import secrets
import socket
import sys
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import BinaryIO

import uvicorn
from starlette.types import ASGIApp

from engine.api.app import create_app
from engine.api.security import DEFAULT_ORIGINS, PathPolicy, new_token
from engine.api.service import AnalyzerFactory, Engine
from engine.api.web import Entry, WebWindow, read_page

__all__ = ["DEFAULT_PORT", "HOST", "WEB_PORT", "bind", "serve", "serve_web", "server_config"]

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
# Not the application's: both may run. Fixed, as a browser keeps settings by address.
WEB_PORT = 8766


def server_config(app: ASGIApp) -> uvicorn.Config:
    """No logging setup, no access log, no server or date header, no proxy headers."""
    return uvicorn.Config(
        app,
        log_config=None,
        access_log=False,
        server_header=False,
        date_header=False,
        proxy_headers=False,
        lifespan="off",
    )


def bind(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        # There, SO_REUSEADDR would let another program take the port from us.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        # A restart must not wait for the last connections' TIME_WAIT (the application
        # closed and opened again). A second server on the port is still refused: this
        # is not SO_REUSEPORT.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((HOST, port))
        sock.listen(64)
    except OSError:
        sock.close()
        raise
    sock.set_inheritable(False)
    return sock


def serve(
    *,
    port: int = DEFAULT_PORT,
    roots: Iterable[Path] | None = None,
    origins: Iterable[str] = DEFAULT_ORIGINS,
    analyzer_factory: AnalyzerFactory | None = None,
    token_dir: Path | None = None,
    exit_with: BinaryIO | None = None,
) -> None:
    """``exit_with``: a stream the parent holds open (the desktop application's pipe to
    stdin); the server stops when it is closed, also when the parent crashed."""
    sock = bind(port)
    # A new token once the port is ours: if it is taken (an engine already runs there),
    # that engine's token stays valid.
    try:
        token, _ = new_token(token_dir)
    except BaseException:
        sock.close()
        raise
    bound = sock.getsockname()[1]
    engine = Engine(analyzer_factory)
    paths = PathPolicy(tuple(roots)) if roots else PathPolicy()
    app = create_app(engine, token=token, port=bound, paths=paths, origins=origins)
    server = uvicorn.Server(server_config(app))
    if exit_with is not None:
        threading.Thread(
            target=_stop_at_eof, args=(exit_with, server), name="parent-watch", daemon=True
        ).start()
    try:
        server.run(sockets=[sock])
    finally:
        engine.shutdown()
        sock.close()


def serve_web(
    *,
    page: Path,
    control: BinaryIO,
    ready: Callable[[], None],
    port: int = WEB_PORT,
    analyzer_factory: AnalyzerFactory | None = None,
) -> None:
    """The window for a browser. ``control`` is the pipe of the command that started this
    process: each line on it is a code that opens the window once, and its end stops the
    server. ``ready`` is called when the port is held and a code can be given.

    The token is made here and stays in memory: the one in the data folder belongs to an
    engine started by :func:`serve`, which may be running."""
    files = read_page(page)
    sock = bind(port)
    bound = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    entry = Entry()
    engine = Engine(analyzer_factory)
    api = create_app(
        engine, token=token, port=bound, origins=(f"http://{HOST}:{bound}",), browser=True
    )
    window = WebWindow(api, page=files, entry=entry, token=token, port=bound)
    server = uvicorn.Server(server_config(window))
    threading.Thread(
        target=_take_codes, args=(control, entry, server), name="parent-watch", daemon=True
    ).start()
    try:
        ready()
        server.run(sockets=[sock])
    finally:
        engine.shutdown()
        sock.close()


def _take_codes(stream: BinaryIO, entry: Entry, server: uvicorn.Server) -> None:
    try:
        while line := stream.readline(256):
            if code := line.strip().decode("ascii", errors="ignore"):
                entry.allow(code)
    except OSError:
        pass
    server.should_exit = True


def _stop_at_eof(stream: BinaryIO, server: uvicorn.Server) -> None:
    try:
        while stream.read(4096):
            pass
    except OSError:
        pass
    server.should_exit = True
