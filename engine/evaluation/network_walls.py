"""Whether the operating system closes the network for this process (ADR 0024).

Run inside the engine's sandbox, every check here must pass; outside it, the outbound
ones fail. Each check makes the kernel answer without sending anything that could
reach another computer:

* connections and datagrams go to documentation addresses (RFC 5737, RFC 3849) that
  no network routes, and the sandbox refuses them with ``EPERM`` before a packet;
* the system's name resolver is reached the way the C library reaches it, through its
  Unix socket and its Mach service, and both must be refused. A name that would need a
  DNS query is never looked up: if the resolver were open, the query would go out.
* a child process must be refused the same way: the sandbox is inherited.

Outside a sandbox nothing is tried: the outbound checks would send packets.
"""

from __future__ import annotations

import ctypes
import errno
import socket
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass

from engine.sandbox import process_sandboxed

__all__ = ["WallCheck", "check_walls"]

# RFC 5737 (TEST-NET-1) and RFC 3849: documentation only, routed nowhere.
_IPV4 = "192.0.2.1"
_IPV6 = "2001:db8::1"
_RESOLVER_SOCKET = "/var/run/mDNSResponder"
_RESOLVER_SERVICE = b"com.apple.dnssd.service"
_BOOTSTRAP_NOT_PRIVILEGED = 1100
_TIMEOUT = 2.0

_CHILD = f"""
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout({_TIMEOUT})
try:
    s.connect(({_IPV4!r}, 443))
except PermissionError:
    sys.exit(0)
except OSError:
    sys.exit(2)
sys.exit(3)
"""


@dataclass(frozen=True)
class WallCheck:
    name: str
    passed: bool
    detail: str


def _refused(action: Callable[[], object]) -> tuple[bool, str]:
    """Passes when the kernel answers ``EPERM`` (the sandbox's refusal)."""
    try:
        action()
    except OSError as error:
        if error.errno == errno.EPERM:
            return True, "refused (EPERM)"
        return False, f"failed otherwise: {errno.errorcode.get(error.errno or 0, error.errno)}"
    return False, "ALLOWED"


def _connect(family: socket.AddressFamily, address: tuple[str, int]) -> Callable[[], object]:
    def connect() -> None:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(_TIMEOUT)
            sock.connect(address)

    return connect


def _datagram() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(b"\0", (_IPV4, 53))


def _resolver_socket() -> None:
    if sys.platform == "win32":
        raise NotImplementedError("the checks are for macOS's sandbox")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(_TIMEOUT)
        sock.connect(_RESOLVER_SOCKET)


def _resolver_service() -> tuple[bool, str]:
    """The resolver's Mach service: looking its port up sends nothing."""
    library = ctypes.CDLL("/usr/lib/libSystem.dylib")
    bootstrap = ctypes.c_uint.in_dll(library, "bootstrap_port")
    look_up = library.bootstrap_look_up
    look_up.argtypes = [ctypes.c_uint, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint)]
    look_up.restype = ctypes.c_int
    port = ctypes.c_uint(0)
    result = look_up(bootstrap.value, _RESOLVER_SERVICE, ctypes.byref(port))
    if result == _BOOTSTRAP_NOT_PRIVILEGED:
        return True, "refused (not privileged)"
    return False, "ALLOWED" if result == 0 else f"failed otherwise: {result}"


def _loopback() -> tuple[tuple[bool, str], tuple[bool, str]]:
    """Listening on loopback is allowed (the local API); connecting, even there, is not."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        try:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
        except OSError as error:
            failed = (False, f"refused: {errno.errorcode.get(error.errno or 0, error.errno)}")
            return failed, failed
        port = server.getsockname()[1]
        return (True, "allowed"), _refused(_connect(socket.AF_INET, ("127.0.0.1", port)))


def _child() -> tuple[bool, str]:
    code = subprocess.run(  # noqa: S603 (this interpreter, fixed code)
        [sys.executable, "-I", "-B", "-c", _CHILD],
        check=False,
        timeout=30,
        capture_output=True,
    ).returncode
    return {
        0: (True, "refused (EPERM)"),
        2: (False, "failed otherwise"),
        3: (False, "ALLOWED"),
    }.get(code, (False, f"exit code {code}"))


def check_walls() -> list[WallCheck]:
    """Every check; all pass only inside the engine's sandbox on macOS."""
    if sys.platform != "darwin":
        return [WallCheck("macOS sandbox", passed=False, detail="not macOS")]
    if not process_sandboxed():
        # Outside a sandbox the outbound checks would send packets: they are not run.
        return [WallCheck("macOS sandbox", passed=False, detail="this process is not in one")]
    listen, loopback_connect = _loopback()
    results = [
        ("TCP over IPv4", _refused(_connect(socket.AF_INET, (_IPV4, 443)))),
        ("TCP over IPv6", _refused(_connect(socket.AF_INET6, (_IPV6, 443)))),
        ("UDP datagram", _refused(_datagram)),
        ("name resolver, Unix socket", _refused(_resolver_socket)),
        ("name resolver, Mach service", _resolver_service()),
        ("connect to loopback (a local proxy)", loopback_connect),
        ("listen on loopback (the local API)", listen),
        ("TCP from a child process", _child()),
    ]
    return [WallCheck(name, passed, detail) for name, (passed, detail) in results]
