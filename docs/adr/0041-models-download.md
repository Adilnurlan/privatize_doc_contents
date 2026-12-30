# 0041. The models can be downloaded from a release of the project

Status: accepted, 2026-12-30. Adds the step that 0027 left for later.

## Context

Whoever takes the project from GitHub needs two models that are not in it: the one for names
(551 MB) and those for OCR (37 MB). There were two ways to them:

* make them from their sources: 2.3 GB from Hugging Face, PyTorch and about 8 GB of disk for
  one export;
* a model pack from a computer that has them, which a stranger does not know.

ADR 0027 did not have a download, as there was no place of ours for the pack and it would bring
network code into the application.

## Decision

* **The pack is a file of a GitHub release**, `privacy-engine-models.tar` under the tag
  `models-1`. It is the file `privacy-engine models pack` writes, byte for byte the same on
  every run. The tag is that of the models, not of a version: the models change rarely, and an
  older engine keeps asking for its own. A test ties the tag to `release_models.json`.
* **A script fetches it**, `scripts/download_models.py`, and a person starts it. The engine has
  no such command: the packaged application holds no code that downloads, and the engine's
  guard and sandbox (ADR 0024) stay as they are, without an exception for one command.
* **The file is trusted for its hashes only.** The script gives it to the same `install_pack`:
  every file must have the SHA-256 fixed in the engine, or nothing in the store changes. HTTPS
  is asked for and kept over redirects, but nothing rests on it.
* **A download that broke off goes on** where it stopped, with a `Range` request. What the
  installation refuses is deleted.
* **What GitHub sees**: the address of the computer and that it asked for this file, as with any
  download. The script sends no version, no name and nothing about documents.

The licences allow it: CC-BY-4.0 for the names' model, with its authors in `MODEL_CARD.md` and
the manifest inside the pack, Apache-2.0 for the OCR models.

## Consequences

* The download works for others once the release is published and the repository is public. In
  a private one, its members take the file from the release's page and use `models install`.
* A person with the packaged application downloads the file in a browser and installs it in
  "Настройки → Модели". The window has no button for the download: its engine has no network.
* New models need a new pack, a new tag and a new release.

## Rejected

* **A command of the engine**, `privacy-engine models download`. Every command starts with the
  network blocked; this one would need a way around that, in the package that reads documents.
* **Downloading at the first start.** Nothing of this kind happens without the person's word.
* **The export on Hugging Face.** Another account and place to look after, for the same file.
