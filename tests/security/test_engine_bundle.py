"""The packaged engine (ADR 0027).

The digest and the build's checks are tested on a small tree. The engine that was
actually built (``apps/desktop/src-tauri/engine-bundle``, or ``PRIVACY_ENGINE_BUNDLE``)
and the built application (``PRIVACY_ENGINE_APP``, or Tauri's release output) are
checked when they exist: they are large and made by ``scripts/build_engine_bundle.py``
and ``npm run release``, not by the tests."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from engine.evaluation.bundle import MANIFEST, bundle_digest, bundle_of, read_manifest
from tests.system import needs_links

ROOT = Path(__file__).resolve().parents[2]
TAURI = ROOT / "apps" / "desktop" / "src-tauri"
BUNDLE = Path(os.environ.get("PRIVACY_ENGINE_BUNDLE") or TAURI / "engine-bundle")
APP = Path(
    os.environ.get("PRIVACY_ENGINE_APP")
    or TAURI / "target" / "release" / "bundle" / "macos" / "Privacy Engine.app"
)


def _build_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_engine_bundle", ROOT / "scripts" / "build_engine_bundle.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root: Path) -> Path:
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "python3").write_bytes(b"interpreter")
    (root / "bin" / "python3").chmod(0o755)
    (root / "lib").mkdir()
    (root / "lib" / "module.py").write_text("x = 1\n", encoding="utf-8")
    return root


def test_the_digest_sees_every_change(tmp_path: Path) -> None:
    root = _tree(tmp_path / "bundle")
    digest, count = bundle_digest(root)
    assert count == 2
    (root / MANIFEST).write_text("{}", encoding="utf-8")
    assert bundle_digest(root) == (digest, 2)  # the record itself is left out
    changes: list[Callable[[], object]] = [
        lambda: (root / "lib" / "module.py").write_text("x = 2\n", encoding="utf-8"),
        *([] if sys.platform == "win32" else [lambda: (root / "bin" / "python3").chmod(0o644)]),
        lambda: (root / "lib" / "module.cpython-312.pyc").write_bytes(b""),  # bytecode written
    ]
    seen = {digest}
    for change in changes:
        change()
        changed, _ = bundle_digest(root)
        assert changed not in seen
        seen.add(changed)


def test_an_interpreter_knows_its_bundle(tmp_path: Path) -> None:
    root = _tree(tmp_path / "bundle")
    assert bundle_of(root / "bin" / "python3") is None
    (root / MANIFEST).write_text("{}", encoding="utf-8")
    assert bundle_of(root / "bin" / "python3") == root


@needs_links
def test_the_build_finds_links_and_this_computers_paths(tmp_path: Path) -> None:
    build = _build_script()
    root = _tree(tmp_path / "bundle")
    assert build.links(root) == []
    assert build.leaks(root, ["/Users/someone-else"]) == []
    (root / "lib" / "config.py").write_text("prefix = '/Users/someone-else/x'\n", encoding="utf-8")
    (root / "bin" / "python").symlink_to("python3")
    assert build.leaks(root, ["/Users/someone-else"]) == ["lib/config.py"]
    assert build.links(root) == ["bin/python"]


def test_the_build_removes_what_could_install_or_leak(tmp_path: Path) -> None:
    build = _build_script()
    assert "bin" in build.REMOVE  # launchers carry absolute paths of the build
    assert "pip" in build.REMOVE_PACKAGES
    assert f"lib/{build.PYTHON}/ensurepip" in build.REMOVE


# --- The engine that was built ---------------------------------------------------

needs_bundle = pytest.mark.skipif(
    not (BUNDLE / MANIFEST).is_file(), reason="no packaged engine built"
)


def _run(python: Path, code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (the packaged interpreter, fixed code)
        [str(python), "-I", "-B", "-c", code],
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"},
        cwd="/",
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@needs_bundle
def test_the_built_engine_is_what_its_record_says() -> None:
    manifest = read_manifest(BUNDLE)
    assert bundle_digest(BUNDLE) == (manifest["bundle_digest"], manifest["files"])
    assert sorted(p.name for p in (BUNDLE / "bin").iterdir()) == ["python3"]
    assert not any(p.is_symlink() for p in BUNDLE.rglob("*"))


@needs_bundle
def test_the_built_engine_runs_its_own_code_and_cannot_install() -> None:
    python = BUNDLE / "bin" / "python3"
    found = _run(python, "import sys, engine; print(sys.prefix); print(engine.__file__)")
    assert found.returncode == 0, found.stderr
    prefix, engine_file = found.stdout.split()
    assert Path(prefix).resolve() == BUNDLE.resolve()
    assert Path(engine_file).resolve().is_relative_to(BUNDLE.resolve())
    for module in ("pip", "ensurepip", "tkinter"):
        assert _run(python, f"import {module}").returncode != 0, module
    imported = _run(python, "import engine.api.app, engine.cli.main, engine.models.pack")
    assert imported.returncode == 0, imported.stderr
    # Running it wrote nothing into it.
    assert bundle_digest(BUNDLE)[0] == read_manifest(BUNDLE)["bundle_digest"]


@needs_bundle
def test_the_built_engine_holds_no_path_of_this_computer() -> None:
    build = _build_script()
    assert build.leaks(BUNDLE, [str(Path.home()), str(ROOT)]) == []


# --- The application that was built ----------------------------------------------

needs_app = pytest.mark.skipif(
    sys.platform != "darwin" or not (APP / "Contents" / "Resources" / "engine").is_dir(),
    reason="no application built",
)


@needs_app
def test_the_application_is_signed_and_its_seal_holds() -> None:
    done = subprocess.run(  # noqa: S603 (the system's codesign, fixed arguments)
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(APP)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@needs_app
def test_the_application_carries_the_engine_unchanged() -> None:
    engine = APP / "Contents" / "Resources" / "engine"
    manifest = read_manifest(engine)
    assert bundle_digest(engine) == (manifest["bundle_digest"], manifest["files"])
    assert os.access(engine / "bin" / "python3", os.X_OK)
