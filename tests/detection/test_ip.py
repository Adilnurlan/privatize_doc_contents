import pytest

from engine.recognizers.common.ip_address import IpRecognizer
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> IpRecognizer:
    return IpRecognizer("en")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("server 192.168.10.25", "192.168.10.25"),
        ("Адрес сервера: 10.0.0.1.", "10.0.0.1"),
        ("(8.8.8.8)", "8.8.8.8"),
        ("IPv6 2001:db8::8a2e:370:7334 ok", "2001:db8::8a2e:370:7334"),
        ("full 2001:0db8:85a3:0000:0000:8a2e:0370:7334", "2001:0db8:85a3:0000:0000:8a2e:0370:7334"),
        ("mapped ::ffff:192.0.2.1", "::ffff:192.0.2.1"),
        ("loopback ::1", "::1"),
        ("zone fe80::1%en0 up", "fe80::1%en0"),
        ("clause fe80::1: down", "fe80::1"),
    ],
)
def test_finds_ip_addresses(recognizer: IpRecognizer, text: str, expected: str) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "256.1.1.1",
        "192.168.01.1",  # leading zero is ambiguous (octal), ipaddress rejects it
        "1.2.3.4.5",
        "version 1.2.3.4",
        "версия 10.0.0.1",
        "time 12:30:45",
        "std::vector",
        "unspecified ::",
        "ratio 1:2:3",
        "MAC 00:1A:2B:3C:4D:5E",
    ],
)
def test_rejects_non_addresses(recognizer: IpRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_short_ipv6_gets_low_score(recognizer: IpRecognizer) -> None:
    (short,) = results(recognizer, "x dead::beef y")
    assert short.score == pytest.approx(IpRecognizer.IPV6_SHORT_SCORE)
