# Release checklist

How a release is built and checked, and the state of 0.1.0, the MVP (2026-12-24). Each
item names its command; for 0.1.0, the result of that run.

## Before building

| Item | Command | 0.1.0 |
| --- | --- | --- |
| Tests | `uv run --no-sync pytest` | 2044 passed |
| Lint and types | `uv run --no-sync ruff check . && uv run --no-sync ruff format --check engine tests scripts packages && uv run --no-sync mypy` | clean |
| Window | `cd apps/desktop && npm run typecheck && npm test && npm run e2e` | types clean; 28 unit tests; 26 of 26 end-to-end |
| TypeScript SDK | `cd packages/typescript-sdk && npx tsc --noEmit && npm test && npm run build` | 17 passed, 5 against a real engine run from pytest |
| Rust | `cd apps/desktop/src-tauri && cargo fmt --check && cargo clippy --offline --all-targets && cargo test --offline` | 13 passed (1 needs a running engine); clippy clean |
| Models pinned | `uv run --no-sync python scripts/pin_models.py` after a model changed; `engine/models/release_models.json` committed | unchanged since step 7 |
| Detection quality | `scripts/benchmark.py`, `--generated held-out`, `benchmark_documents.py`, `benchmark_ocr.py --split held-out`, `eval_russian_ner.py` | `docs/security/mvp-security-report.md` |
| Hostile documents | `uv run --no-sync python scripts/fuzz_documents.py --cases 60` | 1 080 cases over 18 seeds, 0 failed |

## Building

| Item | Command | 0.1.0 |
| --- | --- | --- |
| The packaged engine | `uv run --no-sync python scripts/build_engine_bundle.py` | 604 MB, 13 904 files, 85 packages; `doctor` ok with an empty environment |
| The application | `cd apps/desktop && npm run release` | `.app` 585 MiB, `.dmg` 214 MiB; ad-hoc signed |
| The model pack | `uv run --no-sync privacy-engine models pack privacy-engine-models-0.1.0.tar` | 616 MB; SHA-256 below |

## On what was built

| Item | Command | 0.1.0 |
| --- | --- | --- |
| Offline, the packaged engine | `scripts/verify_offline.sh --app "apps/desktop/src-tauri/target/release/bundle/macos/Privacy Engine.app" --report …` | PASSED (`docs/security/reports/2026-12-24-offline-packaged-application.md`) |
| SDKs against the packaged engine | `PRIVACY_ENGINE_TEST_PYTHON=".../Contents/Resources/engine/bin/python3" uv run --no-sync pytest tests/sdk` | 60 of 60 |
| The bundle and the application | `uv run --no-sync pytest tests/security/test_engine_bundle.py` (the record, no pip, no paths of the build computer, the seal) | 9 of 9 |
| Signature | `codesign --verify --deep --strict "….app"` | valid (ad-hoc) |
| The pack installs | `privacy-engine models install` into an empty store with the packaged engine, then `doctor` | installed; `doctor` ok; a pack with one changed byte refused |
| The application starts | the built `.app`: the engine from `Resources`, `/health` `sandboxed: true`, the window connected, the engine stops with it | done by hand at step 7 |

## Blocking distribution

Building is not blocked by these. Giving the application to anyone else is.

- [ ] **The PyMuPDF licence.** PyMuPDF is AGPL-3.0 or commercial from Artifex
  ([ADR 0007](adr/0007-pymupdf-redaction.md)). Giving the application to others means
  either publishing its full source under the AGPL or buying Artifex's licence. The
  project owner decides.
- [ ] **Notarization.** It needs an Apple Developer account and a Developer ID
  signature. Until then, Gatekeeper refuses the first start on another Mac: System
  Settings → Privacy & Security → "Open Anyway", once.

## Known limitations of 0.1.0

* **Platform.** macOS 11 or later on Apple silicon only.
* **Models.** The model pack is a separate file, handed over by disk or shared folder;
  there is no download. Without it, analysis is refused (`model_missing`).
* **OCR** needs Tesseract from Homebrew (`brew install tesseract`). Without it, scanned
  pages and image files refuse the export.
* **Not yet supported:**
  - PPTX and ODT;
  - custom recognizers in the interface;
  - an auto-updater: a new version is a new `.dmg`.
* **Content that cannot be inspected** refuses the export unless allowed: embedded
  objects, macros, images in EMF, WMF, SVG, GIF or TIFF.
* **Detection is never complete.** Every export is verified, and review is required
  before anything is shared. Quality against the targets is in
  `docs/security/mvp-security-report.md`: deterministic identifiers meet them, names in
  news and text read by OCR do not.

## Artifacts of 0.1.0

Not in git, and not published: see "Blocking distribution".

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.1.0_aarch64.dmg` | 223 954 288 bytes | `421f4cc76d12c36d09d912ea16222d70fc5e27c0d1aa4f0d19225bdf9f5cac4e` |
| `privacy-engine-models-0.1.0.tar` (the model pack) | 616 038 400 bytes | `6d78b9a052705aba307f5a1e414ae29bfd96b539d0eb9d04e670ead0d1713a53` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 904 files | `182bd57b19fd26ef52d77ebe2b9b12e2d6eaf4ad0050f3a8c429f950515aad79` |

## Afterwards

* Tag the release commit: `git tag -a v0.1.0 -m "MVP 0.1.0"`, then `git push origin v0.1.0`.
* No GitHub release with the `.dmg` while the licence is open.
