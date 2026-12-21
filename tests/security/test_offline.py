import socket

import pytest
from pytest_socket import SocketBlockedError

from engine.offline import NetworkAccessError, is_network_blocked, network_blocked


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
def test_guard_sets_offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with network_blocked():
        import os

        assert os.environ["HF_HUB_OFFLINE"] == "1"
        assert os.environ["TRANSFORMERS_OFFLINE"] == "1"
