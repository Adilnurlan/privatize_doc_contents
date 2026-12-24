"""The packaged engine's record of itself (ADR 0027): ``bundle.json``, written by
``scripts/build_engine_bundle.py``, holds one digest over every file of the bundle, so a
check after a run (``scripts/verify_offline.py``, the packaging tests) shows that the
engine wrote nothing into itself and nothing in it was changed."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

__all__ = ["MANIFEST", "bundle_digest", "bundle_of", "read_manifest"]

MANIFEST = "bundle.json"


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_digest(bundle: Path) -> tuple[str, int]:
    """One SHA-256 over every file's path, executable bit and SHA-256 (``bundle.json``
    left out), and the number of files. A link counts as a file with its target's
    content; the build refuses links."""
    digest = hashlib.sha256()
    count = 0
    for path in sorted(bundle.rglob("*")):
        relative = path.relative_to(bundle).as_posix()
        if relative == MANIFEST or path.is_dir():
            continue
        executable = "x" if os.access(path, os.X_OK) else "-"
        digest.update(f"{relative}\0{executable}\0{_file_digest(path)}\n".encode())
        count += 1
    return digest.hexdigest(), count


def bundle_of(python: Path) -> Path | None:
    """The bundle an interpreter belongs to (``…/bin/python3`` → ``…``), if it is one."""
    root = python.parent.parent
    return root if (root / MANIFEST).is_file() else None


def read_manifest(bundle: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((bundle / MANIFEST).read_text(encoding="utf-8"))
    return data
