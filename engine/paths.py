"""Where the engine keeps its per-user files (models, the local API's token)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["HOME_ENV", "app_data_dir"]

HOME_ENV = "PRIVACY_ENGINE_HOME"


def app_data_dir() -> Path:
    """``$PRIVACY_ENGINE_HOME`` or the per-user application data directory."""
    configured = os.environ.get(HOME_ENV)
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "privacy-engine"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "privacy-engine"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "privacy-engine"
