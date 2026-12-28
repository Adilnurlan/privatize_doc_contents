"""List the software and models of others that the project is made with.

    uv run python scripts/list_third_party.py [--check]

Writes ``THIRD_PARTY.md``: name, version, licence and authors of every Python package the
engine needs at run time, every npm package in the window, every Rust crate in the macOS
application, and the models. All of it is read from what is installed here (``uv sync``,
``npm ci`` in ``apps/desktop``, ``cargo fetch``); nothing is asked of the network. E-mail
addresses of authors are left out. ``--check`` writes nothing and exits with 1 when the
file is out of date.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.build_engine_bundle import licence  # noqa: E402

OUTPUT = ROOT / "THIRD_PARTY.md"
DESKTOP = ROOT / "apps" / "desktop"
MODELS = """\
| Model | Licence | Source and authors |
| --- | --- | --- |
| XLM-RoBERTa large, trained on KazNERD (Kazakh and Russian names); exported to ONNX and \
quantized to int8 here | CC-BY-4.0 | [yeshpanovrustem/xlm-roberta-large-kaznerd]\
(https://huggingface.co/yeshpanovrustem/xlm-roberta-large-kaznerd). Yeshpanov, Khassanov, \
Varol: KazNERD: Kazakh Named Entity Recognition Dataset, LREC 2022 |
| `tessdata_best` for English, Russian and Kazakh (OCR) | Apache-2.0 | \
[tesseract-ocr/tessdata_best](https://github.com/tesseract-ocr/tessdata_best) |

The spaCy pipelines `en_core_web_md` and `ru_core_news_md` are among the Python packages.
The models are not in this repository. Tesseract itself is installed separately."""

Row = tuple[str, str, str, str]


def names(text: str) -> str:
    """Authors without their e-mail addresses, on one line of a table."""
    without = re.sub(r"\s*[<(]?[^\s<>(),]+@[^\s<>(),]+[>)]?", "", text)
    without = re.sub(r"\s*\(?https?://[^\s)]+\)?", "", without)
    parts = [" ".join(p.split()).strip('" ') for p in re.split(r"[,;]", without)]
    kept = list(dict.fromkeys(p for p in parts if p))
    return ", ".join(kept[:4] + (["and others"] if len(kept) > 4 else [])).replace("|", "/")


def python_rows() -> list[Row]:
    exported = subprocess.run(
        ["uv", "export", "--no-dev", "--no-emit-project", "--no-hashes", "--offline", "-q"],  # noqa: S607
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    rows: list[Row] = []
    for line in exported.splitlines():
        found = re.match(r"([A-Za-z0-9._-]+)\s*(?:==|@)", line)
        if found is None:
            continue
        try:
            dist = metadata.distribution(found[1])
        except metadata.PackageNotFoundError:
            continue  # for another system
        meta = dist.metadata
        authors = ", ".join(meta.get_all("Author") or meta.get_all("Author-email") or [])
        rows.append((meta["Name"], dist.version, licence(dist), names(authors)))
    return rows


def npm_rows() -> list[Row]:
    lock = json.loads((DESKTOP / "package-lock.json").read_text(encoding="utf-8"))
    rows: list[Row] = []
    for path, entry in lock["packages"].items():
        if not path or entry.get("dev") or entry.get("optional"):
            continue
        package = json.loads((DESKTOP / path / "package.json").read_text(encoding="utf-8"))
        author = package.get("author") or ""
        author = author if isinstance(author, str) else author.get("name", "")
        name = path.rpartition("node_modules/")[2]
        rows.append((name, entry["version"], entry.get("license", "?"), names(author)))
    return rows


def rust_rows() -> list[Row]:
    command = ["cargo", "metadata", "--offline", "--locked", "--format-version", "1"]
    found = subprocess.run(  # noqa: S603
        [*command, "--filter-platform", "aarch64-apple-darwin"],
        cwd=DESKTOP / "src-tauri",
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [
        (p["name"], p["version"], p["license"] or "?", names(", ".join(p["authors"])))
        for p in json.loads(found)["packages"]
        if p["source"] is not None  # not the application itself
    ]


def table(title: str, rows: list[Row]) -> str:
    lines = [
        f"## {title}",
        "",
        "| Name | Version | Licence | Authors |",
        "| --- | --- | --- | --- |",
    ]
    unique = sorted(set(rows), key=lambda row: (row[0].lower(), row[1]))
    lines += [f"| {' | '.join(cell.replace('|', '/') for cell in row)} |" for row in unique]
    return "\n".join(lines)


def document() -> str:
    parts = [
        "# Software and models of others",
        "Written by `scripts/list_third_party.py`. Each stays under its own licence; the "
        "project's own\ncode is under the AGPL-3.0 (`LICENSE`, "
        "[ADR 0036](docs/adr/0036-licence.md)).",
        "## Models\n\n" + MODELS,
        table("Python packages of the engine", python_rows()),
        table("npm packages of the window", npm_rows()),
        table("Rust crates of the macOS application", rust_rows()),
    ]
    return "\n\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only say if it is out of date")
    text = document()
    if not parser.parse_args().check:
        OUTPUT.write_text(text, encoding="utf-8")
        return 0
    current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.is_file() else ""
    if current != text:
        print("THIRD_PARTY.md is out of date: run scripts/list_third_party.py")
    return int(current != text)


if __name__ == "__main__":
    raise SystemExit(main())
