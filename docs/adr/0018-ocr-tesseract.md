# 0018. OCR of scanned PDF pages: Tesseract 5, values removed from the image pixels

Status: accepted, 2026-12-24 (Phase 4, step 6). Changes 0008 for scanned pages. Extended
by 0019 (images in documents, image files, unsure words read again).

## Context

Scanned pages (an image without a text layer) blocked the export (ADR 0008): their text
could not be searched or removed. CLAUDE.md asks for OCR of scanned documents in English,
Russian and Kazakh, a warning and manual review when OCR confidence is insufficient, and
real removal (never a rectangle drawn over the content).

Two local candidates were measured, both Apache-2.0:

* **Tesseract 5.5** (Homebrew) with the `tessdata_best` models `kaz`, `rus`, `eng`
  (15 + 15 + 7.5 MB). There is an official Kazakh model.
* **RapidOCR 3.10** (PaddleOCR models on ONNX Runtime): the PP-OCRv5 detector and the
  `cyrillic` recognition model (8 MB). Its dictionary has all Kazakh letters; the
  `eslav` model lacks them; PP-OCRv6 has no Cyrillic at all.

### The comparison

Generated documents (invented values, every language and kind, 2 each, dev split) set
on A4 pages in five fonts, clean (300 dpi) and as poor scans (200 dpi, skew up to 1.5°,
blur, noise, JPEG at quality 55); 100 images. Both ran with the network denied
(`sandbox-exec`).

| | Tesseract kaz+rus+eng | RapidOCR cyrillic |
| --- | --- | --- |
| Character errors, clean / scan | 4.9 % / 6.2 % | 4.8 % / 6.6 % |
| Kazakh letters read right, clean / scan | 97.9 % / 97.2 % | 88.5 % / **41.5 %** |
| Values read exactly, Kazakh scans | 86.7 % | 44.8 % |
| Values read exactly, Russian scans | 91.2 % | 78.8 % |
| Values the analyzer still finds, scans (ceiling 90 %) | **85.2 %** | 83.1 % |
| Seconds per page (M-series CPU) | 0.9 | 0.6 |

RapidOCR drops the marks of Kazakh letters on scans (ғ→г, қ→к, ә→э, ө→е) and reads Latin
inside Cyrillic text as Cyrillic look-alikes (`example` → `ехатрlе`), which breaks
e-mail addresses. The order of Tesseract's languages hardly matters (±1 point); Kazakh
first reads Kazakh letters best.

## Decision

1. **Tesseract**, with `kaz+rus+eng`, page segmentation automatic, pages rendered at
   300 dpi in grey. It is a system program (`brew install tesseract`); the models are
   fetched once by `scripts/install_ocr_models.py` from a pinned commit of
   `tessdata_best`, checked against the repository's git hashes, and kept with a SHA-256
   manifest in the model store, checked before first use like the XLM-R model.
2. **Isolation.** The page goes to Tesseract on standard input and the words come back as
   TSV on standard output: the image is never written to disk. It gets a minimal
   environment. On macOS it runs under `sandbox-exec` with no network and no file
   writes; a process that cannot start a sandbox runs it without one and
   `privacy-engine doctor` says so. The Homebrew build has no network library.
3. **Into the IR.** Each OCR paragraph becomes a page block (`p<page>#ocr<n>`); a word's
   box is shared evenly among its characters, mapped to the unrotated page space where
   redaction areas are given (rotated pages included). Detection is unchanged.
4. **Removal from the pixels.** The exporter marks the line area of each value, grown by
   20 % of the line height on every side (OCR boxes are tight and approximate), and
   over punctuation stuck to the value in the same OCR word (`900101300123,`: the even
   split of the word's box must not cut through the last digit), with an
   applied redaction that blanks the image pixels (`PDF_REDACT_IMAGE_PIXELS`, as for text).
   The image itself changes; the old image stream does not survive the rewrite. The
   placeholder or the black bar is drawn there, as for text.
5. **Checked by OCR again.** Verification reads the output with OCR: a page whose images
   cover half of it or more is read even when it has text (the drawn placeholders).
   Results are cached by image hash, so the exporter gets exactly the reading the user
   reviewed.
6. **Review when unsure.** A page where more than 10 % of the letters and digits are in
   words with a confidence below 0.6, or where OCR found no text on a page that is not
   blank, gives a blocking warning (`pdf_ocr_low_confidence`): export waits for the user
   to confirm that they checked those pages. On the benchmark this flags most pages of
   Kazakh in the Latin alphabet (the worst OCR), the pages whose e-mail or IPv6 address
   was misread, and 1 of the 120 Russian, Cyrillic Kazakh and mixed pages of both splits. Every page read with OCR gets a
   non-blocking warning (`pdf_ocr_pages`) saying it was read by OCR and should be checked.
7. Without Tesseract or its models, scanned pages block the export as before.

## Figures (`scripts/benchmark_ocr.py`, 50 documents per split, clean and poor scan)

As measured for this decision; with unsure words read a second time (ADR 0019) the
figures barely change and a page takes about 0.4 s longer.

| | Held-out clean | Held-out scan | Dev clean | Dev scan |
| --- | --- | --- | --- | --- |
| Character errors | 5.3 % | 7.4 % | 5.2 % | 5.4 % |
| Kazakh letters read right | 99.1 % | 95.7 % | 97.9 % | 99.5 % |
| Values read exactly | 84.8 % | 78.9 % | 86.0 % | 83.7 % |
| Values the analyzer finds | 85.4 % | 81.5 % | 87.8 % | 85.8 % |
| ... on the true text (ceiling) | 88.8 % | 88.8 % | 91.1 % | 91.1 % |
| Pages flagged for review | 12 % | 12 % | 10 % | 14 % |
| Seconds per page (OCR only) | 0.87 | 1.39 | 0.87 | 1.37 |

The ceiling is below the text benchmark's figures because the page layout wraps lines
inside values and between labels and values.

## Consequences

* Scanned PDFs can be anonymized. The report and the window say which pages were read by
  OCR; detection is only as good as the reading, and the product does not claim more.
* Misreads cost detections: `+7` read as `--7`, `KZ` in an IBAN read as `К7`, the `N` of
  a Kazakh passport as `М`, `_` in an e-mail address as a space. Kazakh in the Latin
  alphabet loses á, ǵ, ń, ý, ú (no Tesseract model has them short of the 100 MB Latin
  script model), so its found share is 71–75 % against 88 % on the true text: such pages
  are mostly flagged for review.
* A processed image is stored losslessly (MuPDF re-encodes it with Flate), so a JPEG
  scan can grow.
* Verification costs a second OCR pass per scanned page (about a second each).
* A processed scan read again later is a page with text (the placeholders): its image is
  then read as an image on a page with text (ADR 0019).
* Images inside pages that have text, DOCX and XLSX images and image files: ADR 0019.
