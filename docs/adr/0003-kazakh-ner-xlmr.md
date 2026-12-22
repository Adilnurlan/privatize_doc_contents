# 0003. Kazakh names: XLM-RoBERTa fine-tuned on KazNERD, run with ONNX

Status: accepted, 2026-12-22 (Phase 1).

## Context

spaCy has no Kazakh pipeline. Kazakh is a required language.

## Decision

`yeshpanovrustem/xlm-roberta-large-kaznerd` (CC BY 4.0), exported to ONNX and
int8-quantized, run with ONNX Runtime. Only `model.safetensors` is downloaded, never a
pickle file. Text is split into words the way KazNERD is tokenized; long texts use
overlapping 512-token windows. Language is decided per sentence by script and Kazakh
word markers (no model), and Kazakh sentences go to this model.

## Consequences

* About 600 MB on disk after quantization; about 55 ms per text sample against 5 ms
  for spaCy md only (M1 Pro).
* Quality measured on the KazNERD test split and our corpus (`docs/architecture/
  phase-1.md`); TV-news training data may not match business documents.

## Rejected

* No Kazakh NER (identifiers and initials-style names only): Kazakh names would go
  undetected. This remains the degraded mode when the model is missing.
* Other models were not evaluated here; this one was chosen for its published KazNERD
  results and its licence.
