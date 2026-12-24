"""The engine's token: where it is, and reading it safely.

The engine writes a new token to ``api-token`` in its data folder each time it starts
(mode 0600). The folder is found by the engine's own rule (``engine/paths.py``):
``$PRIVACY_ENGINE_HOME``, else the per-user application data folder. A token file that
is a link, that others can read or that another user owns is refused, as the engine
refuses it: it could be someone else's.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from privacy_engine_sdk.errors import TokenError

__all__ = ["HOME_ENV", "TOKEN_FILE", "data_dir", "read_token"]

HOME_ENV = "PRIVACY_ENGINE_HOME"
TOKEN_FILE = "api-token"  # noqa: S105 (a file name)
_MIN_LENGTH = 32
_MAX_BYTES = 4096
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def data_dir() -> Path:
    """The engine's data folder, by the engine's rule."""
    configured = os.environ.get(HOME_ENV)
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "privacy-engine"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "privacy-engine"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "privacy-engine"


def read_token(home: Path | None = None) -> str:
    """The token in ``home`` (default: the engine's data folder)."""
    path = (home or data_dir()) / TOKEN_FILE
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except FileNotFoundError:
        raise TokenError(
            "token_missing", "No token file: the engine has not been started on this account."
        ) from None
    except OSError as error:
        raise TokenError(
            "token_unreadable", f"The token file cannot be opened: {error.strerror}."
        ) from None
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise TokenError("token_unsafe", "The token file is not a regular file.")
    with os.fdopen(fd, "rb") as handle:
        if sys.platform != "win32":
            if info.st_uid != os.getuid():
                raise TokenError("token_unsafe", "The token file belongs to another user.")
            if info.st_mode & 0o077:
                raise TokenError("token_unsafe", "The token file is readable by others.")
        raw = handle.read(_MAX_BYTES + 1)
    try:
        token = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        token = ""
    if len(raw) > _MAX_BYTES or len(token) < _MIN_LENGTH or not token.isprintable():
        raise TokenError("token_damaged", "The token file is empty or damaged.")
    return token
