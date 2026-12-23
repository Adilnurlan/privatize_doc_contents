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

## Amendment (step 3, 2026-12-23)

An address is replaced as a whole chain. When a chain of address parts has a street
level (a street and its house, a microdistrict or complex with a house or flat, a
village plot, a PO box, a building code), its postcode, city, district, region and
country next to it are part of the value: "050000, г. Алматы, ул. Абая, д. 10, кв. 5"
is one placeholder. Leaving the city and postcode beside a placeholder kept little of
the document's meaning and split one address into several values for review. A city, a
region, a country or a postcode alone is still left (approved by the project owner).
The placeholder follows the value: one street and house in two cities, or written with
its city and without it, are two values, so one placeholder never stands for two homes.

Two parts count as street level beyond the street, house and flat of the decision:
Kazpost's postcode since 2019 (`A05C9Y3`), which names one building, and a PO box
("а/я 12", "PO Box 1234"), which is one person's or one company's delivery point.

A street without its house, or a name and a number without a street type ("Абая 10"),
is an address only after an address label or under an address column header, at a
lower score and unvalidated: in running text both are too often something else.

## Amendment (step 4, 2026-12-23)

Model suggestions are **kept unless approved**, under every pending policy, and do not
stop `--pending fail`. This is a deliberate exception to the fail-closed default (a
pending detection is replaced): on the probe most model ORG spans were technologies,
products, contact strings or ministries, so replacing them would remove much text that
is no organization's name, and blocking on them would make `--pending fail` unusable.
The report counts them (`suggestions_kept`) and warns. A suggestion overlapped by a firm
detection is dropped.

Model ORG labels pass through Presidio as an internal type, `MODEL_ORGANIZATION`, and
become `ORGANIZATION` suggestions in the analyzer: Presidio otherwise merges same-type
results at one place and keeps the higher score, which dropped a rule's unquoted
organization (0.75) under the model's (0.85).

`ИП` with an unquoted name is a person's name, left to PERSON. An organization's name
spreads without its legal form; `ТОО`, `ЖШС` and `LLP` (and the full forms) are one
organization's form in three languages, as are `АО`, `АҚ` and `JSC`, so they share one
placeholder. A rule's name takes over what only a model tagged inside it.
