"""Which installed runtime packages carry network code (ADR 0024).

The engine's runtime packages are the dependency closure of the ``privacy-engine``
distribution: what ``uv sync`` installs for it, without the development group. In each
one this finds:

* Python files that import a network module (``socket``, ``ssl``, ``http.client``,
  ``urllib.request``, ``requests``, ``httpx``, ...);
* native libraries that import a network function of the C library (``connect``,
  ``getaddrinfo``, ...), read with ``nm -u``.

Carrying such code is not a fault: a web server must import ``socket``. Each package
found is in a reviewed list (``docs/security/network-code.toml``) with the reason it
cannot reach the network while the engine runs, and a test fails when a package, a
module or a function is found that the list does not have, or when the list names one
that is gone. What this cannot see (an import built at run time, a library that looks a
function up by name) is what the operating system's sandbox is for.
"""

from __future__ import annotations

import importlib.metadata as metadata
import re
import shutil
import subprocess
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "NETWORK_FUNCTIONS",
    "NETWORK_MODULES",
    "NetworkCode",
    "native_scan_available",
    "network_code",
    "runtime_distributions",
]

ROOT_DISTRIBUTION = "privacy-engine"
NETWORK_MODULES = frozenset(
    {
        "aiohttp",
        "boto3",
        "botocore",
        "ftplib",
        "grpc",
        "http.client",
        "httplib2",
        "httpx",
        "imaplib",
        "paramiko",
        "poplib",
        "pycurl",
        "requests",
        "smtplib",
        "socket",
        "ssl",
        "telnetlib",
        "urllib.request",
        "urllib3",
        "websocket",
        "websockets",
        "xmlrpc.client",
    }
)
NETWORK_FUNCTIONS = frozenset(
    {"connect", "getaddrinfo", "gethostbyname", "sendmsg", "sendto", "SSL_connect"}
)
_IMPORT = re.compile(
    r"^[ \t]*(?:import[ \t]+(?P<names>[\w., \t]+)"
    r"|from[ \t]+(?P<base>[\w.]+)[ \t]+import[ \t]+\(?(?P<members>[\w., \t]+))",
    re.MULTILINE,
)
_REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_NATIVE_SUFFIXES = (".so", ".dylib", ".pyd", ".dll")


@dataclass
class NetworkCode:
    """What one distribution carries: network modules imported, network functions its
    native libraries import."""

    modules: set[str] = field(default_factory=set)
    functions: set[str] = field(default_factory=set)


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_distributions(root: str = ROOT_DISTRIBUTION) -> dict[str, metadata.Distribution]:
    """The installed closure of ``root``'s requirements, extras left out. A requirement
    that is not installed (another platform's) is not followed."""
    found: dict[str, metadata.Distribution] = {}
    pending = [root]
    while pending:
        name = _normalized(pending.pop())
        if name in found:
            continue
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        found[name] = distribution
        for requirement in distribution.requires or ():
            if re.search(r"\bextra\s*==", requirement):
                continue
            match = _REQUIREMENT_NAME.match(requirement)
            if match:
                pending.append(match.group(0))
    return found


def _imported(text: str) -> Iterator[str]:
    for match in _IMPORT.finditer(text):
        if match.group("names"):
            for part in match.group("names").split(","):
                words = part.split()
                if words:
                    yield words[0]
            continue
        base = match.group("base")
        yield base
        for member in match.group("members").split(","):
            words = member.split()
            if words:
                yield f"{base}.{words[0]}"


def _network_modules(text: str) -> set[str]:
    found = set()
    for name in _imported(text):
        for module in NETWORK_MODULES:
            if name == module or name.startswith(module + "."):
                found.add(module)
    return found


def native_scan_available() -> bool:
    return shutil.which("nm") is not None


def _native_functions(path: Path) -> set[str]:
    nm = shutil.which("nm")
    if nm is None:
        return set()
    done = subprocess.run(  # noqa: S603 (the system's nm on an installed library)
        [nm, "-u", str(path)], capture_output=True, text=True, check=False, timeout=120
    )
    symbols = set()
    for line in done.stdout.splitlines():
        words = line.split()
        if not words:
            continue
        # macOS prefixes C symbols with "_"; glibc adds a version ("connect@GLIBC_2.2").
        symbol = words[-1].split("@")[0]
        symbol = symbol.removeprefix("_")
        if symbol in NETWORK_FUNCTIONS:
            symbols.add(symbol)
    return symbols


def _files(distribution: metadata.Distribution) -> Iterable[Path]:
    for file in distribution.files or ():
        path = Path(str(file.locate()))
        if path.is_file():
            yield path


def network_code(
    distributions: dict[str, metadata.Distribution] | None = None,
) -> dict[str, NetworkCode]:
    """The network code in each runtime distribution, the engine's own left out (its
    network code is the local API and the guard, covered by ``tests/security``)."""
    if distributions is None:
        distributions = runtime_distributions()
    found: dict[str, NetworkCode] = {}
    native: list[tuple[str, Path]] = []
    for name, distribution in sorted(distributions.items()):
        if name == ROOT_DISTRIBUTION:
            continue
        code = NetworkCode()
        for path in _files(distribution):
            if path.suffix == ".py":
                text = path.read_text(encoding="utf-8", errors="replace")
                code.modules |= _network_modules(text)
            elif path.name.endswith(_NATIVE_SUFFIXES):
                native.append((name, path))
        # A package importing its own modules (httpx in httpx) adds nothing.
        code.modules = {m for m in code.modules if _normalized(m.split(".")[0]) != name}
        found[name] = code
    with ThreadPoolExecutor(max_workers=8) as pool:
        for (name, _), functions in zip(
            native, pool.map(lambda item: _native_functions(item[1]), native), strict=True
        ):
            found[name].functions |= functions
    return {name: code for name, code in found.items() if code.modules or code.functions}
