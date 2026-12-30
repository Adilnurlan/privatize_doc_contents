"""Which ML models the engine uses, where they live, and whether they are present.

Nothing here downloads anything. spaCy pipelines are Python packages installed with the
project; the Kazakh NER model is an exported ONNX directory placed in the model store by
``scripts/download_models.py`` or ``scripts/export_kazakh_ner.py``. Every check is local.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Literal

from engine.core.document_ir.models import Language
from engine.paths import app_data_dir

__all__ = [
    "KAZAKH_NER",
    "SPACY_MODELS",
    "KazakhNerSpec",
    "ModelIntegrityError",
    "ModelNotInstalledError",
    "ModelState",
    "SpacyModelSpec",
    "model_state",
    "models_dir",
    "spacy_model_version",
    "verify_model_dir",
]

MODELS_DIR_ENV = "PRIVACY_ENGINE_MODELS_DIR"
MANIFEST = "manifest.json"

ModelState = Literal["verified", "missing", "damaged"]


class ModelNotInstalledError(RuntimeError):
    """A required model is not available locally. The engine never downloads it itself."""


class ModelIntegrityError(RuntimeError):
    """A local model file does not match its manifest (corrupted or tampered with)."""


@dataclass(frozen=True, slots=True)
class SpacyModelSpec:
    language: Language
    package: str
    version: str
    # spaCy label -> engine entity type
    labels: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class KazakhNerSpec:
    directory: str
    source_repo: str
    license: str
    # KazNERD label -> engine entity type
    labels: tuple[tuple[str, str], ...]


# md pipelines for now: NER quality is close to lg (lg is larger mainly because of word
# vectors). To switch to lg, change the package names here and in pyproject.toml.
SPACY_MODELS: dict[Language, SpacyModelSpec] = {
    Language.EN: SpacyModelSpec(
        Language.EN,
        "en_core_web_md",
        "3.8.0",
        (("PERSON", "PERSON"), ("ORG", "MODEL_ORGANIZATION")),
    ),
    Language.RU: SpacyModelSpec(
        Language.RU,
        "ru_core_news_md",
        "3.8.0",
        (("PER", "PERSON"), ("ORG", "MODEL_ORGANIZATION")),
    ),
}

KAZAKH_NER = KazakhNerSpec(
    directory="kk-xlmr-large-kaznerd-int8",
    source_repo="yeshpanovrustem/xlm-roberta-large-kaznerd",
    license="CC-BY-4.0",
    labels=(("PERSON", "PERSON"), ("ORGANISATION", "MODEL_ORGANIZATION")),
)


def models_dir() -> Path:
    """Model store: ``$PRIVACY_ENGINE_MODELS_DIR`` or ``models`` in the application data
    directory (:func:`engine.paths.app_data_dir`)."""
    configured = os.environ.get(MODELS_DIR_ENV)
    if configured:
        return Path(configured).expanduser()
    return app_data_dir() / "models"


def spacy_model_version(package: str) -> str | None:
    """Installed version of a spaCy pipeline package, from local metadata only."""
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@cache
def verify_model_dir(path: Path) -> dict[str, object]:
    """Check every file listed in ``manifest.json`` against its SHA-256. Returns the manifest."""
    manifest_path = path / MANIFEST
    if not manifest_path.is_file():
        raise ModelNotInstalledError(
            f"Model not found in {path}. Run scripts/download_models.py once "
            f"(needs network), install a model pack or set {MODELS_DIR_ENV}."
        )
    manifest: dict[str, object] = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ModelIntegrityError(f"{manifest_path} lists no files")
    for name, expected in files.items():
        file_path = path / name
        if not file_path.is_file():
            raise ModelIntegrityError(f"{name} is missing from {path}")
        if _sha256(file_path) != expected:
            raise ModelIntegrityError(f"{name} in {path} does not match its manifest hash")
    return manifest


def model_state(path: Path) -> ModelState:
    """``verified``, ``missing`` or ``damaged``: the model directory against its manifest."""
    try:
        verify_model_dir(path)
    except ModelNotInstalledError:
        return "missing"
    except (ModelIntegrityError, ValueError, OSError):
        return "damaged"
    return "verified"
