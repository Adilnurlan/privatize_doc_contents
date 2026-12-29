# 0017. Identity documents of Kazakhstan, Russian identifiers: separate types, checksums, labels

Status: accepted, 2026-12-23 (Phase 4, step 5). Extends 0012.

## Context

Kazakh documents often carry identity document numbers next to the IIN, and documents of
Russian employees, counterparties and clients carry Russian identifiers. None of them
were detected. On generated personnel forms (a new kind, "ids", in every language;
held-out, 25 per language and kind) the engine before this step found:

| | Found exactly (recall) | Characters removed |
| --- | --- | --- |
| Kazakh ID card, Kazakh passport | 0 % | 0 % |
| Russian passport, ИНН, СНИЛС, ОГРН, account | 0 % | 0 to 16.5 % (as phones) |
| IIN, all documents (groups `900101 300126` missed) | 85.4 % | 83.7 % |
| Phone numbers: precision (passports read as phones) | 97.4 % | |

## Decision

Seven new types, all on by default. They are personal or identify a business, like the
IIN and BIN:

| Type | Shape | Evidence |
| --- | --- | --- |
| `KZ_ID_CARD` | 9 digits | an ID card label directly before it (no check digit); more since 0040 |
| `KZ_PASSPORT` | `N` + 8 digits | the shape; a label raises the score |
| `RU_PASSPORT` | series 4 + number 6, travel passport 2 + 7 | a passport or series label (no check digit) |
| `RU_INN` | 10 or 12 digits | check digits; 10 digits only with the label |
| `RU_SNILS` | `XXX-XXX-XXX YY` or 11 digits | check number; 11 bare digits only with the label |
| `RU_OGRN` | 13 (ОГРН) or 15 (ОГРНИП) digits | record kind, year, check digit |
| `RU_BANK_ACCOUNT` | 20 digits | the key agrees with a БИК of the text, or an account label |

The Russian БИК (9 digits from `04`, after a "БИК" label) and a bank's correspondent
account (`30101…`) are the bank's, not the client's: they are reported as `BIC`, which
stays off by default.

Rules where two identifiers share a shape:

* **12 digits: IIN, BIN or ИНН.** The closer label decides ("ИНН" or "ИИН"/"БИН";
  "Идентификационный номер налогоплательщика" is a ИНН). Without a label a valid IIN or
  BIN keeps its type; a ИНН needs both its check digits and no valid IIN or BIN reading.
* **Phones.** A number without `+` directly after the label of another identifier
  ("Паспорт:", "ИНН", "р/с", "Удостоверение личности №") is not a phone: "4506 123456"
  is a valid Russian phone number.
* **"N" for "№".** Russian texts write "Договор N12345678": after the name of another
  document (contract, invoice, order, …) an `N`-number is not a passport, and with a
  space after the `N` only a passport label makes it one.
* **Tables.** Headers "ИНН", "СНИЛС", "ОГРН", "Серия и номер паспорта", "Номер
  удостоверения" make their cells candidates. An account column ("Счёт", "Р/с",
  "Account") holds either kind of account: each value is typed by its shape.

The check digits are the published algorithms (Federal Tax Service, Pension Fund,
Central Bank regulation on the account key). They were checked on public values of a
bank (its ИНН, ОГРН, БИК and correspondent account, not stored in the repository) and on
the Pension Fund's documented example СНИЛС; the tests use computed, invented values.

Kazakh labels have their Latin forms (2021 and 2018), written by the transliteration of
ADR 0016: an identifier in Kazakh Latin text is read as written.

## Measured

Held-out, 625 documents, the same generator before and after:

| | Before (F1) | After (F1) |
| --- | --- | --- |
| `KZ_ID_CARD` (72), `KZ_PASSPORT` (50) | 0 % | 100 % |
| `RU_PASSPORT` (53), `RU_INN` (68), `RU_SNILS` (53), `RU_OGRN` (22), `RU_BANK_ACCOUNT` (31) | 0 % | 100 % |
| `KZ_IIN` (322) | 92.1 % | 100 % |
| `PHONE_NUMBER` (750) | 98.7 % | 100 % |
| All types | 94.6 % | 98.0 % |

Names, placeholders (2.3 % split, 0 % merged) and the other types are unchanged; 124 ms
per document (127 before). The templates were written with the recognizers, so this
says that the phrasings of the templates are covered, with values not seen before; the
hand-written corpus adds samples and a negative of the same shapes without labels.

False positives on random numbers of each shape, without a label, in a neutral sentence
("Номер заказа … от 12.03.2025", 5 000 per shape):

| Shape | Detected as |
| --- | --- |
| 12 digits (also 6 6 and 4 4 4) | ИНН 0.9 to 1.1 %, IIN or BIN 0.2 to 0.5 % |
| 13 / 15 digits | ОГРН 0.5 % / 0.2 % |
| `XXX-XXX-XXX YY` | СНИЛС 0.9 % |
| 9, 10, 11, 20 digits | none of the new types |
| 20 digits and a БИК in the text | account 10 % (one in ten keys agrees) |
| `N` + 8 digits | passport, when no other document is named before it |

Unchanged by this step and measured with it: the phone recognizer reads 48 % of random
10-digit numbers and 10 % of 11-digit ones as phone numbers.

## Consequences

* A valid IIN in a table column titled "ИНН" is reported as an IIN: the recognizer's
  detection beats the column's hint. It is replaced either way.
* An account's key is checked with a БИК of the same text block; in a table whose БИК is
  in another cell, the account column's header gives the candidate.
* Without a label a Russian passport, a 10-digit ИНН or a Kazakh ID card number is not
  found: a number of that shape alone is too often something else.
* Not covered: driving licences, birth certificates, military IDs, residence permits,
  passports of other countries, the old Kazakh РНН, the КПП of Russian organizations
  (not personal).
