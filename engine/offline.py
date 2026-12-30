"""Process-level network guard.

The engine must never reach the network while processing documents. Model loading is
already configured to use local files only; this guard is defence in depth: it makes any
outbound connection, datagram or name lookup from Python code in this process fail
loudly instead of silently leaking data or downloading something.

It works on Python's ``socket`` module. Native code (a library's own C or Rust) and
other programs are outside it: the operating system's sandbox covers those (ADR 0024).
Sockets of the local families (Unix domain) are allowed; listening on loopback, as the
local API does, is not an outbound connection.

Windows differs in two ways (ADR 0042). There, asyncio's event loop connects and sends
datagrams with calls of its own, past ``socket``: they are refused too. And a pair of
connected sockets (``socket.socketpair``, which every event loop needs to wake itself) is
made there of two TCP sockets on loopback: that one connection, inside ``socketpair``, is
allowed.

Every attempt it stops is counted by kind (:func:`blocked_attempts`), without the
address: ``/api/v1/health`` and ``privacy-engine doctor`` show the counts, which stay at
zero in normal use (ADR 0024).
"""

from __future__ import annotations

import os
import socket
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

__all__ = [
    "NetworkAccessError",
    "block_network",
    "blocked_attempts",
    "is_network_blocked",
    "network_blocked",
]

# Libraries that would otherwise try to reach Hugging Face Hub or similar services.
_OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
}

_LOCAL_FAMILIES = {getattr(socket, "AF_UNIX", None)} - {None}
_LOOPBACK = {"127.0.0.1", "::1"}


class NetworkAccessError(RuntimeError):
    """Raised when code running inside the engine attempts network access."""


# What the guard replaced: the owner, the name and the original.
_originals: list[tuple[Any, str, Any]] = []
_attempts: Counter[str] = Counter()
_attempts_lock = threading.Lock()
# Set in a thread while it makes a socket pair of two loopback sockets (Windows).
_pairing = threading.local()


def blocked_attempts() -> dict[str, int]:
    """Attempts the guard stopped in this process, by kind: connect, datagram, lookup."""
    with _attempts_lock:
        return dict(_attempts)


def _refuse(kind: str) -> Any:
    with _attempts_lock:
        _attempts[kind] += 1
    raise NetworkAccessError("Network access is disabled: the privacy engine runs fully offline.")


def _deny(*_args: Any, **_kwargs: Any) -> Any:
    return _refuse("connect")


def _deny_lookup(*_args: Any, **_kwargs: Any) -> Any:
    return _refuse("lookup")


def _guarded_connect(original: Callable[..., Any]) -> Callable[..., Any]:
    def connect(self: socket.socket, address: Any) -> Any:
        if self.family in _LOCAL_FAMILIES or _joins_a_pair(address):
            return original(self, address)
        return _deny()

    return connect


def _joins_a_pair(address: Any) -> bool:
    return getattr(_pairing, "active", False) and address[0] in _LOOPBACK


def _guarded_pair(original: Callable[..., Any]) -> Callable[..., Any]:
    def socketpair(*args: Any, **kwargs: Any) -> Any:
        _pairing.active = True
        try:
            return original(*args, **kwargs)
        finally:
            _pairing.active = False

    return socketpair


def _guarded_send(original: Callable[..., Any], address_at: int) -> Callable[..., Any]:
    """``sendto`` and ``sendmsg`` with an address: a datagram needs no ``connect``."""

    def send(self: socket.socket, *args: Any) -> Any:
        if self.family in _LOCAL_FAMILIES or len(args) <= address_at:
            return original(self, *args)
        return _refuse("datagram")

    return send


def _deny_datagram(*_args: Any, **_kwargs: Any) -> Any:
    return _refuse("datagram")


# Name lookups other than getaddrinfo: each can send a DNS query.
_LOOKUPS = ("gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo")


def _replacements() -> list[tuple[Any, str, Callable[..., Any]]]:
    """Every function the guard replaces: where it is, its name, and what stands there
    instead. Nothing is changed here."""
    sock = socket.socket
    replaced: list[tuple[Any, str, Callable[..., Any]]] = [
        (sock, "connect", _guarded_connect(sock.connect)),
        (sock, "connect_ex", _guarded_connect(sock.connect_ex)),
        # sendto(data, address) / sendto(data, flags, address)
        (sock, "sendto", _guarded_send(sock.sendto, 1)),
        (socket, "create_connection", _deny),
        (socket, "getaddrinfo", _deny_lookup),
        *((socket, name, _deny_lookup) for name in _LOOKUPS),
    ]
    if sys.platform == "win32":
        from asyncio.windows_events import IocpProactor

        replaced += [
            (socket, "socketpair", _guarded_pair(socket.socketpair)),
            (IocpProactor, "connect", _deny),
            (IocpProactor, "sendto", _deny_datagram),
        ]
    else:
        # sendmsg(buffers, ancdata, flags, address); Windows has none.
        replaced.append((sock, "sendmsg", _guarded_send(sock.sendmsg, 3)))
    return replaced


def is_network_blocked() -> bool:
    return bool(_originals)


def block_network() -> None:
    """Block outbound network access for the rest of the process. Idempotent."""
    if _originals:
        return
    # All or nothing: whatever is missing on this system fails here, with nothing replaced.
    replaced = _replacements()
    originals = [(owner, name, getattr(owner, name)) for owner, name, _ in replaced]
    for key, value in _OFFLINE_ENV.items():
        os.environ[key] = value
    for owner, name, guarded in replaced:
        setattr(owner, name, guarded)
    _originals.extend(originals)


def unblock_network() -> None:
    """Restore the original functions. Intended for tests only."""
    while _originals:
        owner, name, original = _originals.pop()
        setattr(owner, name, original)


@contextmanager
def network_blocked() -> Iterator[None]:
    already = is_network_blocked()
    block_network()
    try:
        yield
    finally:
        if not already:
            unblock_network()
