"""IPv4 and IPv6 addresses, validated with the standard library ``ipaddress`` module."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from typing import ClassVar

import regex

from engine.core.detection.entity_types import IP_ADDRESS
from engine.recognizers.base import Candidate, DeterministicRecognizer, context_pattern, has_context

__all__ = ["IpRecognizer"]

# Not part of a longer dotted number ("1.2.3.4.5"), a word, or an IPv6 address
# ("::ffff:192.0.2.1"). A sentence-final dot is fine.
_IPV4 = regex.compile(r"(?<![\w.:])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\w]|\.[0-9])")
_HEX = r"[0-9A-Fa-f]{0,4}"
_IPV6 = regex.compile(
    rf"(?<![\w:.])(?:{_HEX}:){{2,7}}(?:[0-9]{{1,3}}(?:\.[0-9]{{1,3}}){{3}}|{_HEX})"
    r"(?:%[0-9A-Za-z_.-]+)?(?![\w:])"
)

# Dotted numbers that are versions, not addresses: "version 1.2.3.4", "v. 10.0.0.1".
_VERSION_CONTEXT = context_pattern(
    ("version", "ver.", "v.", "build", "release", "версия", "верс.", "сборка", "нұсқа")
)


def _parse_ipv6(candidate: str) -> str | None:
    """Validate, retrying without trailing ':' / '.' (e.g. "fe80::1:" at a clause end)."""
    value = candidate
    while value:
        try:
            address = ipaddress.IPv6Address(value)
        except ValueError:
            if value[-1] not in ":.":
                return None
            value = value[:-1]
            continue
        return None if address.is_unspecified else value
    return None


class IpRecognizer(DeterministicRecognizer):
    ENTITY = IP_ADDRESS
    CONTEXT: ClassVar[tuple[str, ...]] = (
        "ip",
        "address",
        "host",
        "server",
        "адрес",
        "хост",
        "сервер",
        "мекенжай",
    )
    IPV4_SCORE: ClassVar[float] = 0.8
    IPV6_SCORE: ClassVar[float] = 0.85
    # Very short IPv6 forms ("a::b") are valid but often something else.
    IPV6_SHORT_SCORE: ClassVar[float] = 0.5

    def find(self, text: str) -> Iterable[Candidate]:
        for match in _IPV4.finditer(text):
            start, end = match.span()
            try:
                ipaddress.IPv4Address(match.group())
            except ValueError:
                continue
            if has_context(text, start, end, _VERSION_CONTEXT, before=15, after=0):
                continue
            yield Candidate(start, end, self.IPV4_SCORE, True, "ip: valid IPv4")

        for match in _IPV6.finditer(text):
            value = _parse_ipv6(match.group())
            if value is None:
                continue
            start = match.start()
            end = start + len(value)
            groups = [g for g in value.split("%")[0].split(":") if g]
            score = self.IPV6_SCORE if len(groups) >= 3 or "." in value else self.IPV6_SHORT_SCORE
            yield Candidate(start, end, score, True, "ip: valid IPv6")
