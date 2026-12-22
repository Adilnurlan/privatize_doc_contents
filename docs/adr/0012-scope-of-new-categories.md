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
