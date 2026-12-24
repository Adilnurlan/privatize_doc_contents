# 0022. Reversible mappings, encrypted on the device; encrypted analysis files

Status: accepted, 2026-12-24 (Phase 5, step 2).

## Context

People send an anonymized document to an AI service and get an answer that talks about
`[PERSON_001]` and `[KZ_IIN_001]`. To use that answer they need the originals back.
CLAUDE.md requires that:

* a reversible mapping is kept apart from the anonymized output;
* it is encrypted and stored locally;
* it is never exported with the document.

Until now nothing was kept: anonymization could not be undone. Phase 3 decided to keep
no history of documents.

The threat model ([ADR 0021](0021-threat-model.md)) counts mappings among the assets,
with documents and detected values. It also found that the CLI's analysis files hold
the originals in the clear (finding 5).

## Decision

### What a mapping is

* For each placeholder of an export, its entity type and the original text at every
  span it replaced (`engine/core/anonymization/mapping.py`). A person whose name
  appears in several forms ("Сапаров Ержан", "Сапарову Е.Б.") has one placeholder and
  several originals, in document order.
* Placeholder mode only. A blackout has nothing to reverse. A replacement typed in
  review that does not look like `[TYPE_NNN]` is left out: it cannot be found again
  reliably in an answer.

### When it is kept

* Only when the person asks for it at export:
  - `--save-mapping` on `anonymize` or `process`;
  - `"save_mapping": true` on `/redact` or `/process`;
  - the checkbox on the export screen, off by default.

  This keeps Phase 3's "no history" as the default.
* It is saved after verification has passed and before the output is written. If it
  cannot be saved (no key store), the output is not written either: the person asked
  for a way back and would otherwise not have one. If writing the output fails, the
  mapping is deleted again.
* It is never written next to the output or into it. The tests check that nothing
  appears beside the output and that the output holds no original.

### Where and how

* **Store.** `mappings.sqlite3` in the private data folder, created 0600
  (`engine/storage/mappings.py`). Settings:
  - `secure_delete=ON`: deleted records are zeroed in the file;
  - `journal_mode=DELETE`: no long-lived WAL file holds old pages.
* **What is in the clear.** Only the id, the dates and the key's id (a hash). The
  document's name and the entries are one sealed payload, because a file name often
  names a person.
* **Sealing.** AES-256-GCM (`cryptography`), with a fresh 96-bit nonce for each record.
  The associated data binds the record's id and dates (`engine/storage/sealed.py`). A
  payload moved to another record, or a record whose expiry was changed, does not open.
* **The key.** 32 random bytes in the system's key store through `keyring`, under
  service `privacy-engine`, account `storage-key` (`engine/storage/keys.py`).
  - Only the macOS Keychain, Windows Credential Manager, Secret Service and KWallet
    backends are accepted.
  - A plaintext or "fail" backend counts as no key store: nothing is saved, and the
    error says why.
  - The key is created on the first save, not when the engine starts. `doctor` and
    `/health` name the key store's kind without reading it, so no permission prompt
    appears.
* **Retention.** 30 days by default, 1 to 365 (`--keep-days`, `mapping_days`, the
  setting). Expired records are deleted each time the store is opened.
* **Deleting.**
  - One mapping: `mappings delete`, `DELETE /mappings/{id}`, the restore screen.
  - All of them: `mappings delete-all --yes`, `DELETE /mappings`, the settings. This
    also runs VACUUM and deletes the key, so a copy of the file made earlier cannot be
    opened either.
  - A record whose key is gone is listed as unreadable, and can still be deleted.

### Restoring

* `restore` replaces each of the mapping's placeholders with its first original:
  - `restore ID [FILE]`, which reads stdin by default; with `-o` it writes a 0600 file
    atomically;
  - `POST /mappings/{id}/restore`;
  - the "Восстановление" screen.
* It reports what it could not do:
  - placeholder-like tokens the mapping does not have (an AI may invent
    `[PERSON_007]`): they are left as they are and named, since placeholders reveal
    nothing;
  - how many placeholders stood for a value with several forms: the first form is put
    back, and the person should check the grammar.
* The restored text holds the originals:
  - the API answers with `Cache-Control: no-store`;
  - the window keeps it only while the screen is open;
  - the CLI prints the counts to stderr and the text to stdout or a 0600 file;
  - nothing is logged.

### Analysis files (finding 5)

* The CLI's analysis file is sealed with the same storage key (context
  `analysis file`), and is still created 0600. It is renamed `.analysis` from
  `.analysis.json`: it is no longer JSON.
* An unencrypted file (written before this step), a file sealed with another key, or
  one whose key is gone is refused with "Run analyze again". Analyses are cheap to
  redo, so there is no migration.
* Without a key store, `analyze` writes nothing and says why.

### Tests

* Tests never reach the system's keychain. A conftest fixture sets
  `PRIVACY_ENGINE_KEY_FILE`, which selects a key file (`FileKeyStore`, 0600 in a
  private folder, for tests only). It also makes `keyring.get_keyring` fail the test.
  The end-to-end tests' engine gets the same variable.
* `/health` reports `key_store: "file"` when that variable is set, so a misconfigured
  installation can be seen.
* The real Keychain was checked by hand once, under a separate service name that was
  deleted afterwards. The `keyring.backends.macOS` backend stored the key, read it back
  and opened a sealed record.

## Alternatives considered

* **A key derived from a password.** Every restore would need the password, and a weak
  one could be brute-forced from a copy of the file. The Keychain already ties the key
  to the user's login.
* **SQLCipher.** It encrypts the whole database. But it is a native build and a new
  dependency outside the Python wheel set, and per-record sealing gives the same
  protection for what is stored.
* **Saving the mapping next to the output, encrypted.** CLAUDE.md forbids exporting a
  mapping with the document, and a file next to the output gets shared along with it.
* **Restoring every form of a name in context.** The text around a placeholder in an AI
  answer does not say which grammatical case is needed. Choosing a form would be
  guessing, so the first form is put back and the person is told.

## Consequences

* New dependencies, with licenses checked:
  - `cryptography` (Apache-2.0 / BSD), with `cffi` (MIT-0) and `pycparser` (BSD-3);
  - `keyring` (MIT), with `jaraco.classes`, `jaraco.context`, `jaraco.functools` and
    `more-itertools` (MIT).
* macOS grants Keychain access to the program that created the item. A new Python
  executable (another virtual environment, the packaged sidecar of step 7) may make
  macOS ask once.
* "Delete all mappings" also makes earlier analysis files unreadable; the help of
  `mappings delete-all` says so. The desktop application keeps no analysis files.
* Losing the key loses the mappings, by design: there is no recovery.
* What is not protected: a program running as the same user while the session is
  unlocked can ask the Keychain for the key (ADR 0021 places other programs of the same
  user out of scope).
