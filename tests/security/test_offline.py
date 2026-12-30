import asyncio
import socket
import sys

import pytest
from pytest_socket import SocketBlockedError

from engine.offline import (
    NetworkAccessError,
    blocked_attempts,
    is_network_blocked,
    network_blocked,
)


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_suite_runs_without_network() -> None:
    # pytest-socket blocks socket creation for every test that does not opt in.
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


@pytest.mark.enable_socket
def test_guard_blocks_tcp_connect_and_dns() -> None:
    with network_blocked():
        assert is_network_blocked()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(NetworkAccessError):
                sock.connect(("127.0.0.1", 9))
            assert sock.connect_ex  # attribute still exists
            with pytest.raises(NetworkAccessError):
                sock.connect_ex(("127.0.0.1", 9))
        finally:
            sock.close()
        with pytest.raises(NetworkAccessError):
            socket.getaddrinfo("example.com", 443)
        with pytest.raises(NetworkAccessError):
            socket.create_connection(("example.com", 443))
    assert not is_network_blocked()


@pytest.mark.enable_socket
def test_guard_blocks_datagrams_and_every_name_lookup() -> None:
    with network_blocked():
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Loopback's discard port: nothing would leave the machine if it went out.
            with pytest.raises(NetworkAccessError):
                udp.sendto(b"x", ("127.0.0.1", 9))
            with pytest.raises(NetworkAccessError):
                udp.sendto(b"x", 0, ("127.0.0.1", 9))
            if sys.platform != "win32":  # Windows has none
                with pytest.raises(NetworkAccessError):
                    udp.sendmsg([b"x"], [], 0, ("127.0.0.1", 9))
        finally:
            udp.close()
        for lookup, argument in (
            (socket.gethostbyname, "localhost"),
            (socket.gethostbyname_ex, "localhost"),
            (socket.gethostbyaddr, "127.0.0.1"),
        ):
            with pytest.raises(NetworkAccessError):
                lookup(argument)
        with pytest.raises(NetworkAccessError):
            socket.getnameinfo(("127.0.0.1", 80), 0)
        # Local sockets still work: a pair of Unix sockets talks to itself.
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b"ok")
            assert right.recv(2) == b"ok"
    assert socket.gethostbyname("localhost")  # restored


@pytest.mark.enable_socket
def test_guard_stops_an_event_loops_own_calls() -> None:
    """On Windows, asyncio connects and sends past ``socket``'s methods."""

    async def attempts() -> None:
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp:
            tcp.setblocking(False)
            with pytest.raises(NetworkAccessError):
                await loop.sock_connect(tcp, ("127.0.0.1", 9))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setblocking(False)
            with pytest.raises(NetworkAccessError):
                await loop.sock_sendto(udp, b"x", ("127.0.0.1", 9))
            with pytest.raises(NetworkAccessError):
                await loop.sock_connect(udp, ("127.0.0.1", 9))

    with network_blocked():
        asyncio.run(attempts())


@pytest.mark.enable_socket
def test_only_a_socket_pair_may_connect_on_loopback() -> None:
    with network_blocked():
        left, right = socket.socketpair()
        left.close()
        right.close()
        with (
            socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
            pytest.raises(NetworkAccessError),
        ):
            sock.connect(("127.0.0.1", 9))


@pytest.mark.enable_socket
def test_a_guard_that_cannot_be_put_in_place_is_not_on(monkeypatch: pytest.MonkeyPatch) -> None:
    connect = socket.socket.connect
    monkeypatch.delattr(socket, "getnameinfo")
    with pytest.raises(AttributeError), network_blocked():
        pass
    assert not is_network_blocked()
    assert socket.socket.connect is connect


@pytest.mark.enable_socket
def test_guard_sets_offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with network_blocked():
        import os

        assert os.environ["HF_HUB_OFFLINE"] == "1"
        assert os.environ["TRANSFORMERS_OFFLINE"] == "1"


@pytest.mark.enable_socket
def test_guard_counts_refused_attempts_by_kind_only() -> None:
    before = blocked_attempts()
    with network_blocked():
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with tcp, udp:
            for attempt in (
                lambda: tcp.connect(("127.0.0.1", 9)),
                lambda: udp.sendto(b"x", ("127.0.0.1", 9)),
                lambda: socket.getaddrinfo("example.com", 443),
                lambda: socket.gethostbyname("localhost"),
            ):
                with pytest.raises(NetworkAccessError):
                    attempt()
    after = blocked_attempts()
    added = {kind: after[kind] - before.get(kind, 0) for kind in after}
    assert {kind: n for kind, n in added.items() if n} == {
        "connect": 1,
        "datagram": 1,
        "lookup": 2,
    }
    # Kinds and counts: no address, host or port is kept.
    assert all(isinstance(n, int) for n in after.values())
    assert set(after) <= {"connect", "datagram", "lookup"}
    # A copy: changing it changes nothing.
    after["connect"] = -1
    assert blocked_attempts()["connect"] != -1
