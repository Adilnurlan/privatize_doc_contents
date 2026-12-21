"""Process-level network guard.

The engine must never reach the network while processing documents. Model loading is
already configured to use local files only; this guard is defence in depth: it makes any
outbound connection or DNS lookup from this process fail loudly instead of silently
leaking data or downloading something.
"""

from __future__ import annotations

import os
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

__all__ = ["NetworkAccessError", "block_network", "is_network_blocked", "network_blocked"]

# Libraries that would otherwise try to reach Hugging Face Hub or similar services.
_OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
}

_LOCAL_FAMILIES = {getattr(socket, "AF_UNIX", None)} - {None}


class NetworkAccessError(RuntimeError):
    """Raised when code running inside the engine attempts network access."""


_originals: dict[str, Any] = {}


def _deny(*_args: Any, **_kwargs: Any) -> Any:
    raise NetworkAccessError("Network access is disabled: the privacy engine runs fully offline.")


def _guarded_connect(original: Callable[..., Any]) -> Callable[..., Any]:
    def connect(self: socket.socket, address: Any) -> Any:
        if self.family in _LOCAL_FAMILIES:
            return original(self, address)
        return _deny()

    return connect


def is_network_blocked() -> bool:
    return bool(_originals)


def block_network() -> None:
    """Block outbound network access for the rest of the process. Idempotent."""
    if _originals:
        return
    for key, value in _OFFLINE_ENV.items():
        os.environ[key] = value
    _originals["connect"] = socket.socket.connect
    _originals["connect_ex"] = socket.socket.connect_ex
    _originals["create_connection"] = socket.create_connection
    _originals["getaddrinfo"] = socket.getaddrinfo
    socket.socket.connect = _guarded_connect(_originals["connect"])  # type: ignore[method-assign]
    socket.socket.connect_ex = _guarded_connect(_originals["connect_ex"])  # type: ignore[method-assign]
    socket.create_connection = _deny
    socket.getaddrinfo = _deny


def unblock_network() -> None:
    """Restore the original socket functions. Intended for tests only."""
    if not _originals:
        return
    socket.socket.connect = _originals.pop("connect")  # type: ignore[method-assign]
    socket.socket.connect_ex = _originals.pop("connect_ex")  # type: ignore[method-assign]
    socket.create_connection = _originals.pop("create_connection")
    socket.getaddrinfo = _originals.pop("getaddrinfo")


@contextmanager
def network_blocked() -> Iterator[None]:
    already = is_network_blocked()
    block_network()
    try:
        yield
    finally:
        if not already:
            unblock_network()
