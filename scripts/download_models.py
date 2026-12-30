"""Download this release's models once (needs network), then the engine works offline.

    uv run python scripts/download_models.py

Fetches the model pack (ADR 0027), one file of 616 MB with the names' model and the OCR
models, from this project's releases on GitHub, and installs it as ``privacy-engine models
install`` does: every file must have the SHA-256 fixed in the engine
(``engine/models/release_models.json``), otherwise nothing changes. Models that are already
installed are not fetched again. A download that broke off goes on where it stopped when
the script is run again.

A script and not a command of the engine: the engine, and the application it is packaged in,
hold no code that downloads (ADR 0041). Nothing about this computer or its documents is sent.
"""

from __future__ import annotations

import http.client
import shutil
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.models.pack import PackError, install_pack, pinned_files, store_matches
from engine.models.registry import models_dir
from engine.paths import UnsafeFolderError, private_dir

# The release that holds the pack of engine/models/release_models.json. Other models need a
# new release with a new tag: the engines of before still ask for theirs.
MODELS_TAG = "models-1"
REPOSITORY = "https://github.com/Adilnurlan/privatize_doc_contents"
PACK_URL = f"{REPOSITORY}/releases/download/{MODELS_TAG}/privacy-engine-models.tar"

PARTIAL = f".downloading-{MODELS_TAG}.tar"
_CHUNK = 1 << 20
_TIMEOUT_SECONDS = 60
_AGAIN = "run the script again, it goes on from there"
# What a tar adds to its files: headers and padding.
_TAR_OVERHEAD = 1 << 20


class DownloadError(RuntimeError):
    """The pack could not be fetched. The message says what to do."""


class _StayOnHttps(urllib.request.HTTPRedirectHandler):
    """GitHub sends a download on to its storage; never to a plain connection."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if req.full_url.startswith("https:") and not newurl.startswith("https:"):
            raise DownloadError("the server sent the download on to an unencrypted address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, have: int) -> Any:
    headers = {"User-Agent": "privacy-engine-models"}
    if have:
        headers["Range"] = f"bytes={have}-"
    opener = urllib.request.build_opener(_StayOnHttps)
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 (PACK_URL)
    return opener.open(request, timeout=_TIMEOUT_SECONDS)


def fetch(url: str, partial: Path, limit: int, progress: Callable[[int, int | None], None]) -> None:
    """Fetch ``url`` into ``partial``, after what it already holds; at most ``limit`` bytes.
    What was fetched is not checked here: the installation does that."""
    have = partial.stat().st_size if partial.exists() else 0
    try:
        response = _open(url, have)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 416 and have:
            return  # nothing after what is here: it is whole, or the installation refuses it
        if error.code == 404:
            raise DownloadError(
                f"{url} is not there: the release is not published, or the repository is "
                "private. The README says how to make the models yourself or to take them "
                "from another computer."
            ) from None
        raise DownloadError(f"the server answered {error.code}; try again later") from None
    except (OSError, http.client.HTTPException) as error:
        raise DownloadError(f"no connection to the server ({_kind(error)})") from None

    with response:
        goes_on = response.status == 206 and str(
            response.headers.get("Content-Range", "")
        ).startswith(f"bytes {have}-")
        if response.status == 206 and not goes_on:
            raise DownloadError("the server sent another part of the file; try again later")
        done = have if goes_on else 0
        length = response.headers.get("Content-Length", "")
        total = done + int(length) if length.isdecimal() else None
        if max(done, total or 0) > limit:
            raise DownloadError("the file on the server is larger than this release's models")
        with partial.open("ab" if goes_on else "wb") as out:
            while chunk := _read(response):
                done += len(chunk)
                if done > limit:
                    raise DownloadError(
                        "the file on the server is larger than this release's models"
                    )
                out.write(chunk)
                progress(done, total)
    if total is not None and done < total:
        raise DownloadError(f"the download broke off; {_AGAIN}")


def _read(response: Any) -> bytes:
    try:
        chunk: bytes = response.read(_CHUNK)
    except (OSError, http.client.HTTPException) as error:
        raise DownloadError(f"the download broke off ({_kind(error)}); {_AGAIN}") from None
    return chunk


def _kind(error: Exception) -> str:
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return type(reason).__name__ if isinstance(reason, Exception) else str(reason)


def _show(done: int, total: int | None) -> None:
    if sys.stderr.isatty():
        of = f" of {total / 1e6:.0f}" if total else ""
        print(f"\r{done / 1e6:.0f}{of} MB", end="", file=sys.stderr, flush=True)


def download(url: str = PACK_URL, store: Path | None = None) -> list[str]:
    """Fetch the pack and install it; the directories installed, none if they were there."""
    if store is None:
        private_dir()  # the data folder, made private if this is the first to need it
        store = models_dir()
    if all(store_matches(store).values()):
        return []
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = store / PARTIAL
    unpacked = sum(f.size for f in pinned_files().values())
    limit = unpacked + _TAR_OVERHEAD
    have = partial.stat().st_size if partial.exists() else 0
    needed = limit - have + unpacked
    if shutil.disk_usage(store).free < needed:
        raise DownloadError(f"not enough free disk space: {needed / 1e9:.1f} GB are needed")
    print(f"fetching {unpacked / 1e6:.0f} MB from {url}", file=sys.stderr)
    fetch(url, partial, limit, _show)
    if sys.stderr.isatty():
        print(file=sys.stderr)
    print("checking and installing", file=sys.stderr)
    try:
        installed = install_pack(partial, store)
    except PackError:
        partial.unlink()  # not this release's models: going on from it would not help
        raise
    partial.unlink()
    return installed


def main() -> int:
    try:
        installed = download()
    except (DownloadError, PackError, UnsafeFolderError, OSError) as error:
        print(f"error: the models were not installed: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"\nstopped; {_AGAIN}", file=sys.stderr)
        return 130
    print(
        f"installed in {models_dir()}: {', '.join(installed)}"
        if installed
        else f"already installed in {models_dir()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
