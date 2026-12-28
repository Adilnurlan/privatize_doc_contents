"""One-off export of the Kazakh NER model to ONNX (int8). Needs network ONCE.

    uv sync --group export
    uv run --group export python scripts/export_kazakh_ner.py [--revision <commit>]

Steps:
1. Download ``yeshpanovrustem/xlm-roberta-large-kaznerd`` from Hugging Face at a pinned
   revision. Only ``model.safetensors`` is fetched, never the pickle ``pytorch_model.bin``.
2. Export to ONNX (fp32), then dynamic int8 quantization with ONNX Runtime.
3. Check that the int8 model agrees with the original PyTorch model on sample sentences.
4. Write ``model.onnx``, ``tokenizer.json``, ``labels.json`` and ``manifest.json`` (SHA-256
   of every file, source, revision, licence) to the engine model store.

After this the engine loads the model from disk only and never touches the network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.models.registry import KAZAKH_NER, MANIFEST, models_dir  # noqa: E402

# The commit this release was measured with. With the locked packages the export gives the
# files of engine/models/release_models.json, byte for byte.
REVISION = "11a9cc854f82546f5f03850178b015e344f08dc1"

SAMPLES = [
    "Қазақстан Республикасының Президенті Қасым-Жомарт Тоқаев Астанада сөз сөйледі.",
    "Нұрлан Әбдіқадыров пен Айгүл Серікқызы 2020 жылы Алматыда кездесті.",
    "Бүгін ауа райы жақсы болады.",
    "Директор Ермек Жұмабеков келісімшартқа қол қойды.",
]
DOWNLOAD = [
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "README.md",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--revision", default=REVISION, help="Hugging Face commit")
    parser.add_argument("--output", type=Path, default=models_dir() / KAZAKH_NER.directory)
    args = parser.parse_args()

    import numpy as np
    import onnxruntime as ort
    import torch
    from huggingface_hub import snapshot_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    revision = args.revision
    print(f"source: {KAZAKH_NER.source_repo}@{revision}")
    source = Path(
        snapshot_download(KAZAKH_NER.source_repo, revision=revision, allow_patterns=DOWNLOAD)
    )

    tokenizer = AutoTokenizer.from_pretrained(source)
    model = AutoModelForTokenClassification.from_pretrained(source, use_safetensors=True)
    model.eval()
    id2label = {int(k): v for k, v in model.config.id2label.items()}
    print(f"labels: {len(id2label)}")

    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        fp32 = Path(tmp) / "model-fp32.onnx"
        dummy = tokenizer("Сынақ мәтіні", return_tensors="pt")
        print("exporting fp32 ONNX ...")
        torch.onnx.export(
            model,
            (dummy["input_ids"], dummy["attention_mask"]),
            str(fp32),
            input_names=["input_ids", "attention_mask"],
            output_names=["logits"],
            dynamic_axes={
                "input_ids": {0: "batch", 1: "sequence"},
                "attention_mask": {0: "batch", 1: "sequence"},
                "logits": {0: "batch", 1: "sequence"},
            },
            opset_version=17,
            dynamo=False,
        )
        int8 = Path(tmp) / "model.onnx"
        print("quantizing to int8 ...")
        quantize_dynamic(
            str(fp32), str(int8), weight_type=QuantType.QInt8, use_external_data_format=False
        )

        session = ort.InferenceSession(str(int8), providers=["CPUExecutionProvider"])
        agree = total = 0
        for sentence in SAMPLES:
            enc = tokenizer(sentence, return_tensors="pt")
            with torch.no_grad():
                reference = model(**enc).logits.argmax(-1).numpy()[0]
            quantized = session.run(
                ["logits"],
                {k: enc[k].numpy().astype(np.int64) for k in ("input_ids", "attention_mask")},
            )[0].argmax(-1)[0]
            agree += int((reference == quantized).sum())
            total += len(reference)
            words = [id2label[int(i)] for i in quantized]
            print(" ", sentence[:40], "...", sorted({w for w in words if w != "O"}))
        agreement = agree / total
        print(f"int8 vs fp32 token agreement on samples: {agreement:.4f}")
        if agreement < 0.98:
            raise SystemExit("int8 model disagrees with the original too much; not installing")

        shutil.copy(int8, args.output / "model.onnx")

    shutil.copy(source / "tokenizer.json", args.output / "tokenizer.json")
    (args.output / "labels.json").write_text(
        json.dumps(
            {"id2label": {str(k): v for k, v in sorted(id2label.items())}},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    if (source / "README.md").exists():
        shutil.copy(source / "README.md", args.output / "MODEL_CARD.md")
    files = {
        name: sha256(args.output / name) for name in ("model.onnx", "tokenizer.json", "labels.json")
    }
    manifest = {
        "name": KAZAKH_NER.directory,
        "source": f"https://huggingface.co/{KAZAKH_NER.source_repo}",
        "revision": revision,
        "license": KAZAKH_NER.license,
        "attribution": "Yeshpanov, Khassanov, Varol. KazNERD: Kazakh Named Entity "
        "Recognition Dataset. LREC 2022.",
        "format": "onnx, dynamic int8 quantization",
        "int8_fp32_token_agreement": round(agreement, 4),
        "files": files,
    }
    (args.output / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    size = (args.output / "model.onnx").stat().st_size / 2**20
    print(f"installed to {args.output} (model.onnx {size:.0f} MiB)")


if __name__ == "__main__":
    main()
