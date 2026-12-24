"""Build the engine that ships inside the desktop application (ADR 0027).

    uv run --no-sync python scripts/build_engine_bundle.py [--output DIR]

Output: ``apps/desktop/src-tauri/engine-bundle`` (not in git). It is a self-contained
Python: the python-build-standalone interpreter the project's virtual environment was
made from (uv manages it, so nothing is downloaded), the engine's runtime dependencies
exactly as ``uv.lock`` pins them (``--require-hashes``, from uv's cache, ``--offline``)
and the engine itself as a wheel. The application starts it as
``engine/bin/python3 -I -B -m engine.cli.main serve`` (``-I``: nothing from the user's
environment or folders is imported; ``-B``: nothing is written into the signed app).

What the engine does not need is removed (pip, Tk, IDLE, the test and demo modules, the
C headers, the other launchers), so a packaged engine cannot install anything. Every
module is compiled ahead of time with its path stripped, and the bundle is searched for
the paths of this computer (the home folder, the project, uv's folders): the build fails
if any is left. ``bundle.json`` records the versions and one digest of every file's
path and SHA-256 (``bundle_digest``), so a run can show that nothing in the bundle
changed; ``THIRD_PARTY.md`` lists every package with its version and licence.

Last, the bundle runs ``doctor`` with an empty environment: no uv, no project, no
virtual environment.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.evaluation.bundle import MANIFEST, bundle_digest  # noqa: E402
from engine.models.registry import models_dir  # noqa: E402

DEFAULT_OUTPUT = ROOT / "apps" / "desktop" / "src-tauri" / "engine-bundle"
PYTHON = "python3.12"
LICENSES = "THIRD_PARTY.md"

# Relative to the interpreter's root: what the engine never uses.
REMOVE = (
    "bin",  # launchers with this computer's paths in them; python3 is put back below
    "include",
    "share",
    "lib/pkgconfig",
    "lib/itcl4.3.9",
    "lib/tcl9",
    "lib/tcl9.0",
    "lib/tk9.0",
    "lib/thread3.0.7",
    "lib/libtcl9.0.dylib",
    "lib/libtcl9tk9.0.dylib",
    # For programs that embed Python; bin/python3 is linked statically. uv writes its
    # own path into it.
    "lib/libpython3.12.dylib",
    "lib/libpython3.12.tbd.in",
    f"lib/{PYTHON}/idlelib",
    f"lib/{PYTHON}/tkinter",
    f"lib/{PYTHON}/turtledemo",
    f"lib/{PYTHON}/ensurepip",
    f"lib/{PYTHON}/test",
    f"lib/{PYTHON}/lib-dynload/_tkinter.cpython-312-darwin.so",
)
REMOVE_PACKAGES = ("pip",)


def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=True, text=True, **kwargs)  # type: ignore[call-overload, no-any-return]  # noqa: S603


def interpreter_root() -> Path:
    """The python-build-standalone installation the project's venv was made from."""
    config = (ROOT / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    home = next(
        line.split("=", 1)[1].strip()
        for line in config.splitlines()
        if line.split("=", 1)[0].strip() == "home"
    )
    root = Path(home).resolve().parent
    if not (root / "bin" / PYTHON).is_file() or not (root / "lib" / PYTHON).is_dir():
        raise SystemExit(f"{root} is not a python-build-standalone {PYTHON} installation")
    return root


def same_version(python: Path) -> None:
    built = run(
        [str(python), "-I", "-c", "import sys; print(sys.version.split()[0])"],
        capture_output=True,
    ).stdout.strip()
    if built != platform.python_version():
        raise SystemExit(f"the venv runs Python {platform.python_version()}, the copy {built}")


def install(bundle: Path, work: Path) -> None:
    python = bundle / "bin" / PYTHON
    requirements = work / "requirements.txt"
    run(
        [
            "uv", "export", "--frozen", "--no-dev", "--no-emit-project",
            "--format", "requirements.txt", "--output-file", str(requirements),
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
    )  # fmt: skip
    common = [
        "uv", "pip", "install", "--offline", "--no-config", "--no-deps",
        "--python", str(python), "--break-system-packages", "--link-mode", "copy",
    ]  # fmt: skip
    run([*common, "--require-hashes", "-r", str(requirements)], cwd=work)
    wheels = work / "wheel"
    run(
        ["uv", "build", "--wheel", "--offline", "--no-config", "--out-dir", str(wheels)],
        cwd=ROOT,
        capture_output=True,
    )
    (wheel,) = wheels.glob("privacy_engine-*.whl")
    run([*common, str(wheel)], cwd=work)


def trim(bundle: Path) -> None:
    python = bundle / "bin" / PYTHON
    keep = bundle / PYTHON
    python.rename(keep)
    for relative in REMOVE:
        path = bundle / relative
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
    (bundle / "bin").mkdir()
    keep.rename(bundle / "bin" / "python3")
    site = bundle / "lib" / PYTHON / "site-packages"
    for name in REMOVE_PACKAGES:
        shutil.rmtree(site / name, ignore_errors=True)
        for info in site.glob(f"{name}-*.dist-info"):
            shutil.rmtree(info)
    # Where each package was installed from (a wheel's path on this computer).
    for direct in site.glob("*.dist-info/direct_url.json"):
        direct.unlink()
    for cache in bundle.rglob("__pycache__"):
        shutil.rmtree(cache)


def compile_modules(bundle: Path) -> None:
    """Every module compiled now, with the build folder stripped from the recorded
    paths: the engine runs with -B and could not write them later."""
    run(
        [
            str(bundle / "bin" / "python3"), "-I", "-B", "-m", "compileall", "-q", "-f",
            "-j0", "-s", str(bundle), "-p", "/", str(bundle / "lib" / PYTHON),
        ],
        stdout=subprocess.DEVNULL,
    )  # fmt: skip


def patch_sysconfig(bundle: Path, root: Path) -> None:
    """uv writes its own installation path into the build configuration; the
    python-build-standalone value is put back."""
    for path in (bundle / "lib" / PYTHON).glob("_sysconfigdata_*.py"):
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace(str(root), "/install"), encoding="utf-8")


def links(bundle: Path) -> list[str]:
    return [str(p.relative_to(bundle)) for p in bundle.rglob("*") if p.is_symlink()]


def leaks(bundle: Path, needles: list[str]) -> list[str]:
    """Files that contain any of this computer's paths."""
    encoded = [n.encode() for n in needles if n]
    found = []
    for path in bundle.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if any(n in data for n in encoded):
                found.append(str(path.relative_to(bundle)))
    return found


def distributions(bundle: Path) -> list[metadata.Distribution]:
    site = bundle / "lib" / PYTHON / "site-packages"
    found = metadata.distributions(path=[str(site)])
    return sorted(found, key=lambda d: d.metadata["Name"].lower())


def licence(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return str(expression)
    classifiers = [
        c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License")
    ]
    text = (meta.get("License") or "").strip()
    if classifiers:
        return ", ".join(classifiers)
    return text.splitlines()[0][:80] if text else "see its dist-info folder"


def write_licences(bundle: Path) -> int:
    dists = distributions(bundle)
    lines = [
        "# Third-party software in the packaged engine",
        "",
        f"Python {platform.python_version()} (python-build-standalone): PSF-2.0 and the",
        f"licences in `lib/{PYTHON}/LICENSE.txt`. Each package's licence files are in its",
        "`*.dist-info` folder.",
        "",
        "| Package | Version | Licence |",
        "| --- | --- | --- |",
    ]
    for dist in dists:
        name = dist.metadata["Name"]
        if name == "privacy-engine":
            continue
        lines.append(f"| {name} | {dist.version} | {licence(dist).replace('|', '/')} |")
    (bundle / LICENSES).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(dists)


def write_manifest(bundle: Path, packages: int) -> dict[str, object]:
    engine = next(d for d in distributions(bundle) if d.metadata["Name"] == "privacy-engine")
    digest, files = bundle_digest(bundle)
    manifest: dict[str, object] = {
        "format": 1,
        "engine": engine.version,
        "python": platform.python_version(),
        "platform": f"{sys.platform}-{platform.machine()}",
        "packages": packages,
        "files": files,
        "bundle_digest": digest,
    }
    (bundle / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def doctor(bundle: Path, work: Path) -> int:
    """``doctor`` from the bundle with nothing of this computer's environment."""
    home = work / "home"
    home.mkdir(mode=0o700)

    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "PRIVACY_ENGINE_HOME": str(home),
        "PRIVACY_ENGINE_MODELS_DIR": str(models_dir()),
        "PRIVACY_ENGINE_KEY_FILE": str(home / "key"),
    }
    done = subprocess.run(  # noqa: S603 (the bundle's interpreter, fixed arguments)
        [str(bundle / "bin" / "python3"), "-I", "-B", "-m", "engine.cli.main", "doctor"],
        env=env,
        cwd=home,
        check=False,
        text=True,
        capture_output=True,
    )
    print(done.stdout, end="")
    if done.returncode not in (0, 4):  # 4: a model is not installed here
        print(done.stderr, file=sys.stderr)
    return done.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output: Path = args.output.resolve()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        print("The packaged engine is built for macOS on Apple silicon only.", file=sys.stderr)
        return 2
    root = interpreter_root()
    building = output.with_name(output.name + ".building")
    shutil.rmtree(building, ignore_errors=True)
    print(f"interpreter: {root.name}", file=sys.stderr)
    shutil.copytree(root, building, symlinks=True)
    same_version(building / "bin" / PYTHON)
    with tempfile.TemporaryDirectory(prefix="engine-bundle-") as temporary:
        work = Path(temporary)
        print("installing the locked dependencies and the engine (offline)…", file=sys.stderr)
        install(building, work)
        trim(building)
        patch_sysconfig(building, root)
        print("compiling…", file=sys.stderr)
        compile_modules(building)
        symlinks = links(building)
        if symlinks:
            print(f"links in the bundle: {', '.join(symlinks[:10])}", file=sys.stderr)
            return 1
        needles = [str(Path.home()), str(ROOT), str(root), str(building), str(work)]
        leaked = leaks(building, needles)
        if leaked:
            print(f"paths of this computer in: {', '.join(leaked[:10])}", file=sys.stderr)
            return 1
        packages = write_licences(building)
        manifest = write_manifest(building, packages)
        code = doctor(building, work)
        if code not in (0, 4):
            return 1
    shutil.rmtree(output, ignore_errors=True)
    building.rename(output)
    size = sum(p.stat().st_size for p in output.rglob("*") if p.is_file())
    print(
        f"engine bundle: {output} ({size / 1e6:.0f} MB, {manifest['files']} files, "
        f"{packages} packages)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
