"""Download the OCR models once (needs network), then the engine reads scans offline.

    uv run python scripts/install_ocr_models.py

Tesseract itself is a system program: ``brew install tesseract`` on macOS. This script
fetches the ``tessdata_best`` models for English, Russian and Kazakh (Apache-2.0) from
a pinned commit of github.com/tesseract-ocr/tessdata_best, checks each file against its
git object hash at that commit, and writes them with ``manifest.json`` (SHA-256 of
every file) to the engine model store, where the engine checks them before use.
Files already present with the right hash are not fetched again.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.models.registry import MANIFEST, models_dir
from engine.ocr.tesseract import LANGUAGES, MODEL_DIRECTORY

REPOSITORY = "tesseract-ocr/tessdata_best"
REVISION = "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"  # 2024-03-09
LICENSE = "Apache-2.0"
# Git blob hashes of the files at REVISION (git ls-tree), so a download is checked
# against the repository, not only against itself.
GIT_BLOBS = {
    "eng.traineddata": "176dc3220de7db34d3b3aecbfa42043a6038348b",
    "rus.traineddata": "702e3c43c863cf3325002c9d2cc38045e01314a9",
    "kaz.traineddata": "ef5f6c521b066935bf8a8d5c4d4c7e3436ee3315",
}


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def fetch(name: str) -> bytes:
    url = f"https://raw.githubusercontent.com/{REPOSITORY}/{REVISION}/{name}"
    with urllib.request.urlopen(url, timeout=600) as response:
        data: bytes = response.read()
    return data


def main() -> None:
    target = models_dir() / MODEL_DIRECTORY
    target.mkdir(parents=True, exist_ok=True)
    files = {}
    for language in LANGUAGES:
        name = f"{language}.traineddata"
        path = target / name
        expected = GIT_BLOBS[name]
        if path.is_file() and git_blob(path.read_bytes()) == expected:
            print(f"{name}: present")
        else:
            print(f"{name}: downloading")
            data = fetch(name)
            if git_blob(data) != expected:
                raise SystemExit(f"{name} does not match {REPOSITORY}@{REVISION[:12]}")
            partial = path.with_suffix(".partial")
            partial.write_bytes(data)
            partial.replace(path)
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "source": f"https://github.com/{REPOSITORY}",
        "revision": REVISION,
        "license": LICENSE,
        "files": files,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"OCR models verified in {target}")


if __name__ == "__main__":
    main()
