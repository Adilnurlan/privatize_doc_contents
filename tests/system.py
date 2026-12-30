"""What tests need to know of the system they run on: fonts, links, and who may open a file
(modes on POSIX, access control lists on Windows)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

import pytest

__all__ = ["ARIAL", "interpreter", "is_private", "link_folder", "needs_links", "open_to_everyone"]

# A font with Cyrillic and Kazakh letters that the system has.
ARIAL = (
    str(Path(os.environ.get("SYSTEMROOT", "C:/Windows"), "Fonts", "arial.ttf"))
    if sys.platform == "win32"
    else "/System/Library/Fonts/Supplemental/Arial.ttf"
)


def interpreter() -> str:
    """Python as one process: on Windows a virtual environment's ``python.exe`` starts the
    real one as another, and a test would measure the wrong one."""
    if sys.platform == "win32":
        return str(getattr(sys, "_base_executable", sys.executable))
    return sys.executable


def is_private(path: Path) -> bool:
    """Only this user may open the file or folder."""
    if sys.platform == "win32":
        from engine.windows import access

        found = access(path)
        return found.owned and not (found.readable_by_others or found.writable_by_others)
    return stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)


def open_to_everyone(path: Path, *, write: bool = False) -> None:
    if sys.platform == "win32":
        rights = "M" if write else "R"
        inherited = "(OI)(CI)" if path.is_dir() else ""
        icacls = Path(os.environ["SYSTEMROOT"], "System32", "icacls.exe")
        # S-1-1-0: everyone, whatever the system's language calls them.
        subprocess.run(  # noqa: S603
            [str(icacls), str(path), "/grant", f"*S-1-1-0:{inherited}({rights})"],
            check=True,
            capture_output=True,
        )
    elif path.is_dir():
        path.chmod(0o777 if write else 0o755)
    else:
        path.chmod(0o666 if write else 0o644)


@cache
def _links_work() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        try:
            Path(folder, "link").symlink_to(Path(folder, "target"))
        except OSError:
            return False
    return True


# Windows lets only an administrator, or a user in developer mode, make symbolic links.
needs_links = pytest.mark.skipif(
    not _links_work(), reason="this user may not make symbolic links here"
)


def link_folder(link: Path, target: Path) -> None:
    """A link to a folder that any user may make: a junction on Windows."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target)
