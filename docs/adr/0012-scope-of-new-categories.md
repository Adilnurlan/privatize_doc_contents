# 0012. Scope of the new categories: rules first, street-level addresses

Status: accepted, 2026-12-22 (approved by the project owner).

## Context

CLAUDE.md section 2 asks for bank account information, dates of birth, physical
addresses and company confidential information. Each can be drawn wide (every date,
every place name, every company) or narrow. The local models were probed on the corpus:
none recognizes addresses or tells a date of birth from another date, and the Russian
and English models tag technologies, contact strings and abbreviations as
organizations (`docs/architecture/categories.md`).

## Decision

* Rules decide; model output is at most a suggestion for review.
* Bank details: Kazakh IBAN, payment cards, BIN on by default; BIC off by default, as
  it identifies a bank, not a person or client. Russian accounts and BIKs are out of
  scope for now.
* Dates of birth: only a date with a birth label nearby ("дата рождения", "г.р.",
  "туған күні", "DOB"). Other dates are not personal data on their own and are left.
* Addresses: street level (street, house, flat, postcode next to them). A city or a
  country alone is left.
* Organizations: a legal form with a name, on by default; organizations found only by a
  model are suggestions for review.

## Consequences

An unlabelled date of birth or a bare home city is not removed; the report says that
dates without a label were not checked. Well-known organizations (banks, telecoms) are
removed with the rest and must be rejected in review to keep them.

## Rejected

* Model DATE, ORG and LOC labels as detections: low precision on the corpus, and no
  model separates a birth date from a contract date.
* Removing every place name: too common, little gain, and documents become unreadable.

## Amendment (step 2, 2026-12-22)

Two kinds of date count as dates of birth without a label next to them, because the
document itself says whose birth date they are: the same calendar date as a labelled
date of birth elsewhere in the document (written another way), and a date equal to the
birth date encoded in a valid IIN detected in the document. A year alone, or a month
and a year, is never spread this way. Both are listed in
`docs/architecture/categories.md`, step 2.

The fresh scan of verification does not count a date of birth whose date the source
document already had: the analysis saw that date and counted it among the dates without
a birth label. Without this, an anonymized output that puts a label next to such a date
(a removed value leaving its label, a CSV header before the first record, a reviewer's
own replacement text) failed verification with a value the reviewer was never shown.
Residuals are still checked by key against every date of the output.

Two refinements after the second review. First, a replacement can itself put a label
next to a date (a name replaced by the reviewer's "[ФИО]" right after "Дата рождения"),
which the rule above would hide; so the blocks the plan changes are scanned again for
dates of birth, with the plan applied, and one found there that the reviewer did not
reject fails verification. Second, the file's own dates (creation and revision dates, a
date picker's stored value, a chart's cached dates) are read as blocks: when one is a
replaced date of birth it is removed on export, because it must stay a date and cannot
take a placeholder. Before, such a file failed verification with nothing the reviewer
could decide.

