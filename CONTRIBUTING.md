# Contributing

Bug reports, ideas and pull requests are welcome.

## Never real data

Issues, pull requests and tests are public. **Do not put real documents, names, numbers or
screenshots of them there.** Make up an example of the same shape: the same layout, line
breaks and words around, with an invented name and number. `docs/manual-testing/contract.txt`
and `engine/evaluation/generator.py` show how.

A value that stays in an exported file, or anything that could send a document's content
off the computer, is a security problem: report it as [SECURITY.md](SECURITY.md) says, not
in an issue.

## Setting up

Follow "Try it" in the [README](README.md). The models are not needed for most tests: those
that need them are skipped.

```bash
uv run pytest                                      # no test may use the network
uv run ruff check . && uv run ruff format --check engine tests scripts packages && uv run mypy
cd apps/desktop && npm ci && npm run typecheck && npm test
npm run e2e                                        # needs Chrome and the models
```

## What a change needs

* **A test.** Every recognizer has unit tests, with what it must find and what it must leave
  alone. A change to a document format has a test that exports a file and looks for the
  value in all of it.
* **The benchmark**, when detection changes: `uv run python scripts/benchmark.py`, before and
  after. Do not tune rules to the held-out split.
* **No network.** The engine makes no request while it works, and has no cloud fallback. A new
  package with network code must be listed, with its reason, in
  `docs/security/network-code.toml`.
* **No values in logs, errors or reports**: counts and types only.
* **Few dependencies**, each under a licence that goes with the AGPL-3.0. After adding one,
  run `uv run python scripts/list_third_party.py`.
* **A record in `docs/adr`** when a decision shapes the engine. A record is changed by a new
  one.
* Nothing in the interface may say that a document is fully anonymized: detection is never
  complete.

## Licence of contributions

The project is under the [AGPL-3.0](LICENSE). By contributing, you agree that your
contribution is under the same licence, and that you have the right to give it.
