# 0036. The project is under the AGPL-3.0

Status: accepted, 2026-12-28. Answers the question left open in
[ADR 0007](0007-pymupdf-redaction.md) and [ADR 0027](0027-packaging.md).

## Context

The project is to be open: anyone may set it up on their own computer and use it. Without a
licence nobody may, and PyMuPDF, which removes text from PDF files, is given either under
the AGPL-3.0 or under a paid licence of Artifex. An application that holds PyMuPDF and is
given to others under the first must be under the AGPL as a whole.

## Decision

**The project's own code is under the GNU Affero General Public License, version 3 only**
(`LICENSE`, the text of gnu.org unchanged; `AGPL-3.0-only` in the packages). That covers the
engine, the application and both SDKs. The copyright stays with the author.

`THIRD_PARTY.md` lists the packages, crates and models of others with their licences and
authors. `scripts/list_third_party.py` writes it from what is installed.

## Consequences

* Anyone may use, change and pass on the program, also for money. Who passes on a changed
  version, or lets others use one over a network, gives its source under the same licence.
* No paid licence of Artifex is needed.
* The licences of the dependencies were gone through on 2026-12-28: MIT, BSD, Apache-2.0,
  MPL-2.0, ISC, Zlib, Unicode-3.0, PSF and the like, which go with the AGPL-3.0. `regex`
  has a part from Python's own `re` module under CNRI's Python 1.6 licence, as Python itself
  has. This was no lawyer's opinion.
* The Kazakh model (CC-BY-4.0) may be passed on when its authors are named: `MODEL_CARD.md`
  in the model pack and `THIRD_PARTY.md` do.
* A built `.app` must hold the licence texts of the npm packages and Rust crates in it before
  it is given to others; it holds those of the Python packages only
  (`docs/release-checklist.md`).

## Rejected

* **No licence**: the code could be looked at and not used.
* **MIT or Apache-2.0** for the project's own code: possible, but the application as a whole
  would still be under the AGPL because of PyMuPDF, which would mislead.
* **Replacing PyMuPDF**: ADR 0007 names what the alternatives cannot do.
