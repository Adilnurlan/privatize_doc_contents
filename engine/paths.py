"""Where the engine keeps its per-user files (models, the local API's token)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["HOME_ENV", "UnsafeFolderError", "app_data_dir", "private_dir"]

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


class UnsafeFolderError(RuntimeError):
    """A folder for private files that another user owns or others may write to."""


def private_dir(directory: Path | None = None) -> Path:
    """The folder (by default the data folder), created 0700; refused if another user
    owns it or others may write to it: they could put their own files there."""
    directory = directory or app_data_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != "win32":
        info = os.stat(directory)
        if info.st_uid != os.getuid():
            raise UnsafeFolderError("the data folder belongs to another user")
        if info.st_mode & 0o022:
            raise UnsafeFolderError("the data folder is writable by others")
    return directory
