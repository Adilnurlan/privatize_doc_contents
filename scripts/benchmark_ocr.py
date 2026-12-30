"""OCR benchmark on generated scanned pages (Phase 4, step 6; ADR 0018).

    uv run python scripts/benchmark_ocr.py [--split dev|held-out] [--count 2] [--no-detect]

Each generated document (invented values, ``engine/evaluation/generator.py``) is set on
an A4 page in one of five system fonts, rendered, and saved as a PDF whose only content
is that image, twice: clean (300 dpi) and as a poor scan (200 dpi, skewed up to 1.5°,
blurred, grey paper, noise, JPEG at quality 55). Each PDF goes through the engine's PDF
parser with the installed OCR engine, as a user's scan would. Per language and variant:

* CER: character error rate of the OCR text against the rendered text (spaces collapsed);
* Kazakh letters: share of ә ғ қ ң ө ұ ү һ і read right (by alignment);
* exact: share of values whose text appears unchanged in the OCR text;
* found: share of values the analyzer finds in the OCR text (an entity covering at least
  half of where the value landed), next to the same on the rendered text (the ceiling:
  what the analyzer finds with no OCR errors);
* unsure: share of pages that would need review (``pdf_ocr_low_confidence``);
* seconds per page (OCR only).

Fonts are the system's own, the same five on macOS and Windows. Windows' Georgia has no Kazakh
letters: a text with them is set in Times New Roman there.
"""

from __future__ import annotations

import argparse
import difflib
import os
import random
import re
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pymupdf

from engine.evaluation.generator import generate
from engine.ocr import OcrPage, default_ocr
from engine.parsers.base import SourceFile
from engine.parsers.pdf import PdfParser

FONT_DIR = Path("/System/Library/Fonts/Supplemental")
FONTS = ("Arial", "Times New Roman", "Courier New", "Georgia", "Verdana")
# The names of the same files on Windows.
WINDOWS_FONTS = {"Times New Roman": "times", "Courier New": "cour"}
KAZAKH = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
OCR_LANGS = ("ru", "kk", "en", "mixed", "kk-latn")


@dataclass
class Row:
    pages: int = 0
    seconds: float = 0.0
    edits: int = 0
    chars: int = 0
    kk_good: int = 0
    kk_total: int = 0
    values: int = 0
    exact: int = 0
    found: int = 0
    ceiling: int = 0
    unsure: int = 0


def font_file(name: str) -> Path:
    if sys.platform == "win32":
        fonts = Path(os.environ["SYSTEMROOT"], "Fonts")
        return fonts / f"{WINDOWS_FONTS.get(name, name.lower())}.ttf"
    return FONT_DIR / f"{name}.ttf"


def font_for(name: str, text: str) -> Path:
    """The font's file. On Windows another serif font of the five stands in for one that lacks
    letters of the text: the gaps on the page would count as errors of OCR."""
    path = font_file(name)
    if sys.platform == "win32":
        font = pymupdf.Font(fontfile=str(path))
        if not all(font.has_glyph(ord(c)) for c in set(text) if c.isalpha()):
            return font_file("Times New Roman")
    return path


class TimedOcr:
    """The installed engine, timed, keeping its last page."""

    def __init__(self) -> None:
        engine = default_ocr()
        if engine is None:
            raise SystemExit("no OCR engine: brew install tesseract; scripts/install_ocr_models.py")
        self.engine = engine
        self.name = engine.name
        self.seconds = 0.0

    def recognize(self, image: bytes) -> OcrPage:
        start = time.perf_counter()
        page = self.engine.recognize(image)
        self.seconds += time.perf_counter() - start
        return page


def render(text: str, font: Path, size: float) -> tuple[pymupdf.Document, str]:
    while True:
        document = pymupdf.open()
        page = document.new_page(width=595, height=842)
        page.insert_font(fontname="F0", fontfile=str(font))
        if (
            page.insert_textbox(pymupdf.Rect(60, 60, 535, 800), text, fontname="F0", fontsize=size)
            >= 0
        ):
            return document, page.get_text()
        document.close()
        size -= 0.5


def scan_pdf(document: pymupdf.Document, poor: bool, rng: random.Random) -> bytes:
    page = document[0]
    if poor:
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(200 / 72, 200 / 72).prerotate(rng.uniform(-1.5, 1.5)),
            colorspace=pymupdf.csGRAY,
        )
        image = (
            np.frombuffer(pixmap.samples, dtype=np.uint8)
            .reshape(pixmap.height, pixmap.width)
            .astype(np.float32)
        )
        padded = np.pad(image, 1, mode="edge")
        image = (
            sum(
                padded[dy : dy + image.shape[0], dx : dx + image.shape[1]]
                for dy in range(3)
                for dx in range(3)
            )
            / 9
        )
        noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, 12, image.shape)
        image = np.clip(image * 0.85 + 25 + noise, 0, 255).astype(np.uint8)
        degraded = pymupdf.Pixmap(
            pymupdf.csGRAY, pixmap.width, pixmap.height, image.tobytes(), False
        )
        data = degraded.tobytes("jpeg", jpg_quality=55)
    else:
        data = page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY).tobytes("png")
    scan = pymupdf.open()
    scan.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=data)
    out = scan.tobytes()
    scan.close()
    return out


def clean(text: str) -> str:
    text = "".join(c for c in text if c in "\n\t" or c >= " ")
    return re.sub(r"[ \t]+", " ", text).strip()


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def locate(text: str, value: str) -> tuple[int, int] | None:
    pattern = r"\s+".join(re.escape(part) for part in value.split())
    match = re.search(pattern, text)
    return (match.start(), match.end()) if match else None


def detected(analyzer: object, text: str) -> list[tuple[int, int]]:
    from engine.parsers.text import TextParser

    document = TextParser().parse(SourceFile("page.txt", text.encode("utf-8"))).document
    result = analyzer.analyze(document)  # type: ignore[attr-defined]
    offsets = {block.id: block.offset or 0 for block in document.blocks}
    return [(offsets[e.block_id] + e.start, offsets[e.block_id] + e.end) for e in result.entities]


def covered(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    start, end = span
    best = max((min(end, e) - max(start, s) for s, e in spans), default=0)
    return end > start and best >= 0.5 * (end - start)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", default="dev", choices=("dev", "held-out"))
    parser.add_argument("--count", type=int, default=2, help="documents per language and kind")
    parser.add_argument("--no-detect", action="store_true", help="skip the analyzer columns")
    args = parser.parse_args()

    ocr = TimedOcr()
    pdf = PdfParser(lambda: ocr)
    analyzer = None
    if not args.no_detect:
        from engine.config import EngineSettings
        from engine.core.detection.analyzer import Analyzer

        analyzer = Analyzer(EngineSettings())
    rows: dict[tuple[str, str], Row] = defaultdict(Row)
    # The languages of ADR 0018's figures, so that later runs compare with them.
    for sample in generate(args.split, count=args.count, langs=OCR_LANGS):
        rng = random.Random(sample.id)  # noqa: S311 (reproducible test data)
        font = font_for(rng.choice(FONTS), sample.text)
        document, rendered = render(sample.text, font, rng.choice((10, 11, 12)))
        truth = clean(rendered)
        ceiling = detected(analyzer, truth) if analyzer else []
        for variant in ("clean", "scan"):
            data = scan_pdf(document, variant == "scan", rng)
            before = ocr.seconds
            parsed = pdf.parse(SourceFile("scan.pdf", data))
            row = rows[(sample.lang, variant)]
            row.pages += 1
            row.seconds += ocr.seconds - before
            row.unsure += any(w.code == "pdf_ocr_low_confidence" for w in parsed.warnings)
            text = clean("\n".join(b.text for b in parsed.document.blocks))
            row.edits += levenshtein(flat(truth), flat(text))
            row.chars += len(flat(truth))
            matcher = difflib.SequenceMatcher(None, truth, text, autojunk=False)
            mapping: dict[int, int] = {}
            for block in matcher.get_matching_blocks():
                for i in range(block.size):
                    mapping[block.a + i] = block.b + i
            row.kk_total += sum(c in KAZAKH for c in truth)
            row.kk_good += sum(truth[i] in KAZAKH for i in mapping)
            spans = detected(analyzer, text) if analyzer else []
            for start, end, _ in sample.gold:
                value = flat(sample.text[start:end])
                row.values += 1
                row.exact += value in flat(text)
                where = locate(truth, value)
                if where is None or analyzer is None:
                    continue
                row.ceiling += covered(where, ceiling)
                landed = [mapping[i] for i in range(*where) if i in mapping]
                row.found += bool(landed) and covered((min(landed), max(landed) + 1), spans)
        document.close()

    print(f"{ocr.name}; {args.split}, {args.count} per language and kind")
    print(
        f"{'lang':8}{'variant':8}{'CER %':>7}{'kk %':>7}{'exact %':>9}{'found %':>9}"
        f"{'ceiling %':>11}{'unsure %':>10}{'s/page':>8}"
    )
    for variant in ("clean", "scan"):
        total = Row()
        for (lang, var), row in sorted(rows.items()):
            if var != variant:
                continue
            for name in vars(total):
                setattr(total, name, getattr(total, name) + getattr(row, name))
            print_row(lang, variant, row, analyzer is not None)
        print_row("ALL", variant, total, analyzer is not None)


def print_row(lang: str, variant: str, row: Row, detect: bool) -> None:
    def pct(a: float, b: float) -> str:
        return f"{100 * a / b:.1f}" if b else "-"

    found = pct(row.found, row.values) if detect else "-"
    ceiling = pct(row.ceiling, row.values) if detect else "-"
    print(
        f"{lang:8}{variant:8}{pct(row.edits, row.chars):>7}{pct(row.kk_good, row.kk_total):>7}"
        f"{pct(row.exact, row.values):>9}{found:>9}{ceiling:>11}"
        f"{pct(row.unsure, row.pages):>10}{row.seconds / max(row.pages, 1):>8.2f}"
    )


if __name__ == "__main__":
    main()
