"""Pin the model store's models as this release's (``engine/models/release_models.json``).

    uv run python scripts/pin_models.py

Run after ``scripts/export_kazakh_ner.py`` and ``scripts/install_ocr_models.py``, when the
models change. Each directory is first checked against its own manifest; then every file
in it is written to the list with its SHA-256 and size. The engine installs a model pack
only if it holds exactly these files (``engine/models/pack.py``, ADR 0027). Then the new pack
needs a new release on GitHub and its tag in ``scripts/download_models.py`` (ADR 0041).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.models.pack import RELEASE_MODELS  # noqa: E402
from engine.models.registry import KAZAKH_NER, models_dir, verify_model_dir  # noqa: E402
from engine.ocr.tesseract import MODEL_DIRECTORY  # noqa: E402

DIRECTORIES = (KAZAKH_NER.directory, MODEL_DIRECTORY)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    store = models_dir()
    directories: dict[str, dict[str, dict[str, object]]] = {}
    for directory in DIRECTORIES:
        folder = store / directory
        verify_model_dir(folder)
        files: dict[str, dict[str, object]] = {}
        for path in sorted(folder.iterdir()):
            if path.is_symlink() or not path.is_file():
                raise SystemExit(f"{directory}/{path.name} is not a regular file")
            files[path.name] = {"sha256": sha256(path), "size": path.stat().st_size}
        directories[directory] = files
    data = {"format": 1, "directories": directories}
    RELEASE_MODELS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    count = sum(len(files) for files in directories.values())
    print(f"{count} files of {len(directories)} model directories pinned in {RELEASE_MODELS}")


if __name__ == "__main__":
    main()
