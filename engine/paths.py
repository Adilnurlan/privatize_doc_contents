"""Where the engine keeps its per-user files (models, the local API's token), and how it
keeps them to that user: modes and owners on POSIX, access control lists on Windows."""

from __future__ import annotations

import os
import secrets
import sys
import time
from pathlib import Path

from engine import windows

__all__ = [
    "HOME_ENV",
    "UnsafeFolderError",
    "app_data_dir",
    "create_private",
    "open_to_others",
    "private_dir",
    "replace_file",
    "replace_private",
]

HOME_ENV = "PRIVACY_ENGINE_HOME"
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
# Seconds between the tries of replace_file on Windows.
_REPLACE_AGAIN = (0.02, 0.05, 0.1, 0.2, 0.4)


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
    if sys.platform == "win32":
        try:
            access = windows.access(directory)
        except OSError:
            raise UnsafeFolderError("who may open the data folder cannot be read") from None
        belongs, writable = access.owned, access.writable_by_others
    else:
        info = os.stat(directory)
        belongs, writable = info.st_uid == os.getuid(), bool(info.st_mode & 0o022)
    if not belongs:
        raise UnsafeFolderError("the data folder belongs to another user")
    if writable:
        raise UnsafeFolderError("the data folder is writable by others")
    return directory


def create_private(path: Path) -> int:
    """A new file that only this user may open, before anything is in it: its descriptor,
    to write to. FileExistsError when there is a file (or a link) already."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    if sys.platform == "win32":  # the mode says nothing there
        try:
            windows.make_private(path)
        except BaseException:
            os.close(fd)
            path.unlink(missing_ok=True)
            raise
    return fd


def replace_private(path: Path, text: str) -> None:
    """A file that only this user may open, in place of the one there was."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    fd = create_private(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        replace_file(temporary, path)  # replaces a link itself, never what it points to
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def open_to_others(path: Path, info: os.stat_result) -> bool:
    """Whether another user may open the file; ``info`` is its status."""
    if sys.platform == "win32":
        access = windows.access(path)
        return access.readable_by_others or access.writable_by_others
    return bool(info.st_mode & 0o077)


def replace_file(source: Path, target: Path) -> None:
    """``os.replace``. Windows refuses it while another program (a client reading the
    token, an antivirus) has the file open for a moment: tried again for under a second."""
    if sys.platform == "win32":
        for delay in _REPLACE_AGAIN:
            try:
                os.replace(source, target)
            except PermissionError:
                time.sleep(delay)
            else:
                return
    os.replace(source, target)
