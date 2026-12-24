"""The reviewed list of runtime packages with network code is current (ADR 0024)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from engine.evaluation.network_audit import (
    NetworkCode,
    _network_modules,
    native_scan_available,
    network_code,
    runtime_distributions,
)

LIST = Path(__file__).resolve().parents[2] / "docs" / "security" / "network-code.toml"


def _reviewed() -> dict[str, NetworkCode]:
    packages = tomllib.loads(LIST.read_text(encoding="utf-8"))["packages"]
    reviewed = {}
    for name, entry in packages.items():
        assert entry.get("reason", "").strip(), f"{name} has no reason"
        assert set(entry) <= {"modules", "functions", "reason", "imported"}, name
        reviewed[name] = NetworkCode(set(entry.get("modules", ())), set(entry.get("functions", ())))
    return reviewed


def test_the_closure_is_the_runtime_packages_only() -> None:
    names = set(runtime_distributions())
    assert {"privacy-engine", "presidio-analyzer", "spacy", "pymupdf", "fastapi"} <= names
    # The development group is not part of what the engine runs on.
    assert not names & {"pytest", "ruff", "mypy", "pytest-socket"}


def test_every_package_with_network_code_is_reviewed() -> None:
    found = network_code()
    reviewed = _reviewed()
    if not native_scan_available():  # pragma: no cover (nm is in the developer tools)
        pytest.skip("nm is not installed: native libraries cannot be read")
    unreviewed = {
        name: (
            sorted(code.modules - reviewed.get(name, NetworkCode()).modules),
            sorted(code.functions - reviewed.get(name, NetworkCode()).functions),
        )
        for name, code in found.items()
    }
    unreviewed = {name: new for name, new in unreviewed.items() if new != ([], [])}
    assert not unreviewed, f"review and add to {LIST.name}: {unreviewed}"
    stale = {
        name: (
            sorted(code.modules - found.get(name, NetworkCode()).modules),
            sorted(code.functions - found.get(name, NetworkCode()).functions),
        )
        for name, code in reviewed.items()
    }
    stale = {name: gone for name, gone in stale.items() if gone != ([], [])}
    assert not stale, f"no longer found, remove from {LIST.name}: {stale}"


def test_imports_are_read_in_every_form() -> None:
    text = (
        "import socket\n"
        "import os, ssl as tls\n"
        "from http import client\n"
        "from urllib import request\n"
        "from urllib import parse\n"
        "    from requests.adapters import (HTTPAdapter,\n"
        "import socketserver\n"
    )
    assert _network_modules(text) == {"socket", "ssl", "http.client", "urllib.request", "requests"}
