"""The model pack: the models that do not ship with the application, in one file (ADR 0027).

spaCy's English and Russian pipelines are Python packages and come with the engine. The
Kazakh NER model (an ONNX export, ``scripts/export_kazakh_ner.py``) and the OCR models
(``scripts/install_ocr_models.py``) live in the model store. A computer that has them
makes a pack (``privacy-engine models pack FILE``); another installs it
(``privacy-engine models install FILE``, or the desktop application's settings). Nothing
is downloaded here: ``scripts/download_models.py`` fetches a pack and installs it the same
way (ADR 0041).

The pack is a plain tar file. What it must hold is fixed by this release of the engine:
``release_models.json`` names every file of every model directory with its SHA-256 and
size. A pack is trusted for that alone, not for what it says about itself: whoever sent
the file cannot change what is installed. Installing reads the tar one member at a
time and never lets ``tarfile`` extract anything. A member that is not a regular file,
a name the release does not list, a size other than the listed one, a repeated name
or a missing file refuses the whole pack. Every file is written into a new folder in the
model store, its hash checked while it is written; only when every file of every
directory is right are the directories put in place, each by one rename. An existing
directory is kept until its replacement is in place.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import stat
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import IO

from engine.models.registry import models_dir, verify_model_dir
from engine.paths import private_dir

__all__ = [
    "PackError",
    "PinnedFile",
    "install_pack",
    "make_pack",
    "pinned_files",
    "pinned_models",
]

RELEASE_MODELS = Path(__file__).with_name("release_models.json")
_CHUNK = 1 << 20
_STAGING_PREFIX = ".installing-"
_BLOCK = 512
# Headers that carry data tarfile reads into memory (pax, GNU long names): a pack of
# ours has none bigger than this.
_EXTENDED = frozenset(b"xgLK")
_MAX_EXTENDED = 1 << 16


class PackError(RuntimeError):
    """The file is not this release's model pack, or the store cannot take it."""


@dataclass(frozen=True, slots=True)
class PinnedFile:
    directory: str
    name: str
    sha256: str
    size: int

    @property
    def member(self) -> str:
        return f"{self.directory}/{self.name}"


def _plain(name: str) -> bool:
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name


@cache
def pinned_models(path: Path = RELEASE_MODELS) -> dict[str, tuple[PinnedFile, ...]]:
    """The model directories of this release and their files, from ``release_models.json``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != 1 or not isinstance(data.get("directories"), dict):
        raise PackError(f"{path.name} is not a model list this engine reads")
    result: dict[str, tuple[PinnedFile, ...]] = {}
    for directory, files in data["directories"].items():
        if not _plain(directory) or not isinstance(files, dict) or not files:
            raise PackError(f"{path.name}: bad directory {directory!r}")
        pinned = []
        for name, entry in sorted(files.items()):
            sha256, size = entry.get("sha256"), entry.get("size")
            if (
                not _plain(name)
                or not isinstance(sha256, str)
                or len(sha256) != 64
                or not isinstance(size, int)
                or size < 0
            ):
                raise PackError(f"{path.name}: bad entry {directory}/{name}")
            pinned.append(PinnedFile(directory, name, sha256, size))
        result[directory] = tuple(pinned)
    return result


def pinned_files(path: Path = RELEASE_MODELS) -> dict[str, PinnedFile]:
    """Every pinned file by its name in the pack (``directory/file``)."""
    return {f.member: f for files in pinned_models(path).values() for f in files}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def store_matches(store: Path | None = None, path: Path = RELEASE_MODELS) -> dict[str, bool]:
    """Whether each pinned directory in the store holds exactly this release's files."""
    store = store or models_dir()
    result = {}
    for directory, files in pinned_models(path).items():
        folder = store / directory
        present = folder.is_dir() and {p.name for p in folder.iterdir()} == {f.name for f in files}
        result[directory] = present and all(
            (folder / f.name).is_file()
            and not (folder / f.name).is_symlink()
            and (folder / f.name).stat().st_size == f.size
            and _sha256(folder / f.name) == f.sha256
            for f in files
        )
    return result


def make_pack(output: Path, store: Path | None = None, *, path: Path = RELEASE_MODELS) -> int:
    """Write this release's models from the store into a pack. Refused when a file in the
    store is not the pinned one. Headers carry no owner, time or permissions of this
    computer. Returns the pack's size in bytes."""
    store = store or models_dir()
    matches = store_matches(store, path)
    wrong = sorted(d for d, ok in matches.items() if not ok)
    if wrong:
        raise PackError("the model store does not hold this release's models: " + ", ".join(wrong))
    partial = output.with_name(output.name + ".partial")
    try:
        with tarfile.open(partial, "w", format=tarfile.PAX_FORMAT) as tar:
            for pinned in pinned_files(path).values():
                info = tarfile.TarInfo(pinned.member)
                info.size = pinned.size
                info.mode = 0o644
                info.mtime = 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                with (store / pinned.directory / pinned.name).open("rb") as handle:
                    tar.addfile(info, handle)
        partial.replace(output)
    finally:
        partial.unlink(missing_ok=True)
    return output.stat().st_size


def _members(tar: tarfile.TarFile) -> Iterator[tarfile.TarInfo]:
    while True:
        member = tar.next()
        if member is None:
            return
        yield member


def _write(source: IO[bytes], target: Path, pinned: PinnedFile) -> None:
    digest = hashlib.sha256()
    written = 0
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(target, flags, 0o644), "wb") as out:
        while chunk := source.read(_CHUNK):
            written += len(chunk)
            if written > pinned.size:
                raise PackError(f"{pinned.member} is longer than this release's file")
            digest.update(chunk)
            out.write(chunk)
    if written != pinned.size or digest.hexdigest() != pinned.sha256:
        raise PackError(f"{pinned.member} is not this release's file (its hash differs)")


def install_pack(
    pack: Path, store: Path | None = None, *, path: Path = RELEASE_MODELS
) -> list[str]:
    """Install a pack into the model store; returns the directories installed. Nothing in
    the store changes unless every file is this release's."""
    if store is None:
        private_dir()  # the data folder, made private if the installer is first
        store = models_dir()
    expected = pinned_files(path)
    _check_headers(pack, len(expected))
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = store / f"{_STAGING_PREFIX}{secrets.token_hex(8)}"
    staging.mkdir(mode=0o700)
    try:
        for directory in pinned_models(path):
            (staging / directory).mkdir()
        try:
            with tarfile.open(pack, "r:") as tar:  # an uncompressed tar only
                seen = _stage(tar, staging, expected)
        except tarfile.TarError as error:
            raise PackError("the file is not a model pack, or it is damaged") from error
        missing = sorted(set(expected) - seen)
        if missing:
            raise PackError(f"the pack is incomplete: {len(missing)} file(s) missing")
        installed = _put_in_place(staging, store, list(pinned_models(path)))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    verify_model_dir.cache_clear()
    return installed


def _header_size(field: bytes) -> int:
    """A tar header's size field: octal digits, or base-256 for large sizes."""
    if field[0] & 0x80:
        return int.from_bytes(field[1:], "big")
    digits = field.split(b"\0", 1)[0].strip()
    try:
        return int(digits or b"0", 8)
    except ValueError as error:
        raise PackError("the file is not a model pack, or it is damaged") from error


def _check_headers(pack: Path, files: int) -> None:
    """Before ``tarfile`` reads the pack: it must be a regular file (not a FIFO that
    would never end, not a device), and no extended header may be larger than a pack of
    ours needs, since ``tarfile`` reads those into memory whole."""
    with pack.open("rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise PackError("the model pack is not a regular file")
        for _ in range(4 * files + 8):  # each file: its header, maybe a pax header
            header = handle.read(_BLOCK)
            if len(header) < _BLOCK or header == bytes(_BLOCK):
                return  # the end, or a damaged file: tarfile reports which
            size = _header_size(header[124:136])
            if header[156] in _EXTENDED and size > _MAX_EXTENDED:
                raise PackError("the pack has an extended header larger than a model pack's")
            handle.seek((size + _BLOCK - 1) // _BLOCK * _BLOCK, os.SEEK_CUR)
        raise PackError("the pack holds more entries than this release's models")


def _stage(tar: tarfile.TarFile, staging: Path, expected: dict[str, PinnedFile]) -> set[str]:
    """Every member checked and written into the staging folder; the names written. A
    name the release does not list is not repeated in the error: the pack chose it."""
    seen: set[str] = set()
    for member in _members(tar):
        pinned = expected.get(member.name)
        if pinned is None:
            raise PackError("the pack holds a file this release does not list")
        if not member.isreg():
            raise PackError(f"{member.name} in the pack is not a regular file")
        if member.name in seen:
            raise PackError(f"{member.name} is twice in the pack")
        if member.size != pinned.size:
            raise PackError(f"{member.name} is not this release's file (its size differs)")
        seen.add(member.name)
        source = tar.extractfile(member)
        if source is None:  # pragma: no cover (a regular file always has data)
            raise PackError(f"{member.name} cannot be read")
        with source:
            _write(source, staging / pinned.directory / pinned.name, pinned)
    return seen


def _put_in_place(staging: Path, store: Path, directories: list[str]) -> list[str]:
    """Each new directory replaces the old one by a rename; the old one is moved aside
    first and removed only once its replacement is in place."""
    old = staging / ".old"
    old.mkdir()
    for directory in directories:
        target = store / directory
        aside = old / directory
        if target.exists() or target.is_symlink():
            target.rename(aside)
        try:
            (staging / directory).rename(target)
        except OSError:
            if aside.exists() or aside.is_symlink():
                aside.rename(target)
            raise
    return directories
