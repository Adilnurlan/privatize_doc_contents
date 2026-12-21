"""Evaluate the installed Kazakh NER model on the KazNERD test split (exact-match F1).

    uv run python scripts/eval_kazakh_ner.py path/to/IOB2_test.txt [--limit N]

KazNERD (CC BY 4.0): https://github.com/IS2AI/KazNERD, file ``KazNERD/IOB2_test.txt``.
The gold tokens are fed to the model as words, so scores are comparable with the model
card (test F1 96.67 %, PERSON F1 98.92 % for the original fp32 model).

Runs with networking blocked: it measures the model exactly as the engine uses it.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.offline import block_network  # noqa: E402
from engine.recognizers.kazakh.xlmr_ner import KazakhNerRecognizer, decode_iob  # noqa: E402


def read_iob(path: Path) -> list[list[tuple[str, str]]]:
    sentences: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            if current:
                sentences.append(current)
                current = []
            continue
        token, _, label = line.rpartition(" ")
        current.append((token, label))
    if current:
        sentences.append(current)
    return sentences


def spans(labels: list[str]) -> set[tuple[int, int, str]]:
    from engine.recognizers.kazakh.xlmr_ner import WordPrediction

    return {(a, b, t) for a, b, t, _ in decode_iob([WordPrediction(lab, 1.0) for lab in labels])}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("test_file", type=Path)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    block_network()
    sentences = read_iob(args.test_file)[: args.limit]
    recognizer = KazakhNerRecognizer()
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    started = time.perf_counter()
    for index, sentence in enumerate(sentences, 1):
        tokens = [t for t, _ in sentence]
        text = " ".join(tokens)
        words = []
        position = 0
        for token in tokens:
            words.append((position, position + len(token)))
            position += len(token) + 1
        predicted = spans([p.label for p in recognizer.predict_words(text, words)])
        gold = spans([label for _, label in sentence])
        for span in predicted & gold:
            tp[span[2]] += 1
        for span in predicted - gold:
            fp[span[2]] += 1
        for span in gold - predicted:
            fn[span[2]] += 1
        if index % 500 == 0:
            print(f"  {index}/{len(sentences)} sentences", flush=True)
    elapsed = time.perf_counter() - started

    def prf(kinds: list[str]) -> tuple[float, float, float, int]:
        t = sum(tp[k] for k in kinds)
        p = t / max(1, t + sum(fp[k] for k in kinds))
        r = t / max(1, t + sum(fn[k] for k in kinds))
        f = 2 * p * r / max(1e-9, p + r)
        return p, r, f, t + sum(fn[k] for k in kinds)

    kinds = sorted(set(tp) | set(fp) | set(fn))
    print(
        f"\nsentences: {len(sentences)}, {elapsed:.1f} s "
        f"({1000 * elapsed / max(1, len(sentences)):.1f} ms/sentence)"
    )
    print(f"{'type':16} {'P':>7} {'R':>7} {'F1':>7} {'support':>8}")
    for kind in ["PERSON"]:
        p, r, f, n = prf([kind])
        print(f"{kind:16} {p:7.2%} {r:7.2%} {f:7.2%} {n:8}")
    p, r, f, n = prf(kinds)
    print(f"{'micro (all)':16} {p:7.2%} {r:7.2%} {f:7.2%} {n:8}")


if __name__ == "__main__":
    main()
