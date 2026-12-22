# New categories: bank details, dates of birth, addresses, organizations

Status: plan approved 2026-12-22. Step 1 (bank details) built; steps 2 to 5 to do.

CLAUDE.md section 2 lists categories that Phase 1 and 2 did not detect: bank account
information, dates of birth, physical addresses and company confidential information.
This work adds them between Phase 2 and Phase 3. The scope decisions are in ADR 0012.

## Why rules first

A probe of the local models on the corpus and on invented sentences (2026-12-22) showed:

* `ru_core_news_md` has no DATE label at all; 13 of its 19 ORG spans on a synthetic CV
  were technologies (Docker, Redis, Kubernetes); it missed "ТОО «Каспий Технолоджи»".
* `en_core_web_md` tags IINs as DATE, phone numbers and e-mail addresses as ORG, and
  "Acme LLC" as GPE.
* No model has an address concept: they find a city or part of a street, never the house
  and flat numbers.
* The Kazakh XLM-R model is better on all three (and on Russian and English text too),
  but cannot tell a date of birth from any other date, and costs about 1 GB of memory.

So every new category is found by rules (structure, checksums, labels); model output
is at most a suggestion for review.

## Steps

1. **Bank details** (built): `KZ_IBAN`, `PAYMENT_CARD`, `KZ_BIN`, `BIC` (off by default).
2. **Dates of birth**: a date (numeric, or with a month name in ru/kk/en, or a year
   alone in "1998 г.р.") with a birth label nearby. XLSX date cells read as dates.
3. **Addresses**: street level only (street, house, flat; postcode next to them); a city
   or country alone is not removed.
4. **Organizations**: a legal form (ТОО, АО, ИП, ЖШС, АҚ, LLP, LLC, Ltd, JSC, …) with a
   name; model-only organizations as suggestions; propagation by the name without the
   legal form.
5. ADRs, README, a final check on real documents (with the owner's permission).

## Step 1: bank details (as built)

| Module | Responsibility |
|---|---|
| `engine/recognizers/kazakh/iban.py` | KZ IBAN: shape, ISO 13616 mod 97; spaced, hyphenated, wrapped in a PDF |
| `engine/recognizers/kazakh/bin.py` | BIN: IIN check digit, type digit 4/5/6, attribute 0..3, month |
| `engine/recognizers/kazakh/identifiers.py` | what IIN and BIN share: check digit, labels, a lost leading zero |
| `engine/recognizers/common/payment_card.py` | Luhn, issuer ranges, print layouts, masked forms, number cells |
| `engine/recognizers/common/bic.py` | Kazakh BICs (`….KZ..`), no checksum |

* **IBAN.** `KZ`, two check digits, a three-digit bank code, 13 digits or capitals.
  Between any two characters one or two spaces (any width), a tab, a hyphen or a line
  break are accepted; the checksum keeps chance matches at 1 in 97 of IBAN-shaped
  strings. A Cyrillic letter that looks Latin ("КZ…", typed in the Russian layout) is
  read as Latin. Valid: 0.9. Checksum wrong but an account label directly before it
  ("ИИК", "IBAN", "р/с", "ЖСК"): 0.4.
* **Payment cards.** Grouped as printed (4-4-4-4, 4-4-4-4-1..3, 4-4-4-1, 4-6-5, 4-6-4)
  with one or two spaces, a tab, a hyphen or a dash: 0.85. Contiguous 16 to 19 digits,
  or 15 for American Express: 0.5, as a random 16-digit number passes Luhn one time in
  ten; 13 and 14 contiguous digits are not read as cards (EAN-13 barcodes). The prefix
  must be an issuer range of that length (Visa 4, Mastercard 51-55 and 2221-2720, Mir
  2200-2204, JCB 3528-3589, Maestro, UnionPay and Discover 50-58 and 6, Amex 34/37,
  Diners 30/36/38/39), so a row of years is not a card. Every layout is tried at every
  digit group and overlapping valid layouts are merged: a number before the card or an
  expiry date after it can be swallowed, but can never push part of the card out of
  the match. A run over more than one line break is a column of numbers. Digits inside
  a valid IBAN are not a card. Masked forms (`4400 43** **** 1234`, `**** 1234`,
  `*1234`, also with Cyrillic `Х`) only directly after a card label, at 0.4.
* **Number cells.** A spreadsheet stores numbers, not text: a card in E-notation
  (`4.276390145283317E+15`) is read as its digits; a 16- to 19-digit cell whose digits
  past the 15th are zeros is a card that Excel rounded (the first 15 digits give the
  rest away) and becomes a candidate at 0.4. An IIN or BIN stored as a number loses its
  leading zero (born or registered in 2000..2009): a cell of exactly 11 digits that is
  valid with the zero put back is found at 0.6, and gets the same placeholder as the
  12-digit form.
* **IIN and BIN labels.** Either label covers both identifiers ("БИН/ИИН", and a sole
  entrepreneur's BIN is their IIN). A number found only through a label gets one type
  by its 5th digit: a day (0..3) in an IIN, a legal-entity type (4..6) in a BIN. A valid
  BIN is never an IIN with a typo.
* **BIC.** Off by default (`DEFAULT_ENTITY_TYPES`); `BIC` in `--entities` turns it on.
* **Placeholders.** IBAN: no whitespace or hyphens, upper case, Latin letters; card:
  digits, also from E-notation; IIN and BIN: digits, 11 digits padded to 12; BIC: `XXX`
  branch dropped. `KZ89 998K ZT00 0001 2345` and `KZ89998KZT0000012345` get one
  placeholder.
* **Verification.** The new recognizers are in the fresh scan. Cards and BINs are
  compared as digit sequences; IBANs also against the output with all whitespace and
  hyphens removed, so a copy written with other spacing is a residual.
* **Table headers.** "ИИК", "IBAN", "р/с", "ЖСК", "счёт", "БИН", "БСН", "номер карты",
  "card number", "БИК", "SWIFT" (and more, `table_hints.py`). A "ИИН/БИН" column types
  each value by its 5th digit.
* **Labels across a line wrap.** When a value starts its line, a label may end the
  previous one ("card ending in" + line break + `*9921`); not over a blank line, and not
  when other words come before the value on its line ("ИИН:" + line break +
  "Договор № …"). A phone number without `+` may wrap once if an explicit phone label
  ("тел", "phone", "моб", "whatsapp", "ұялы"; not "номер") is directly before it and it
  reads as a number of the first region. Both were found on the rotated page of the
  synthetic PDF, where lines wrap differently: without them a value stayed in the
  output and verification did not notice, as it uses the same recognizers.
* **Name filter.** Payment-document labels at the start of a line ("Счёт", "Алушы",
  "Payee") are not names; models tagged them on the new invoice samples.

### Review

An adversarial review (three reviewers, one verifier, 2026-12-22) reproduced 20
problems in the first version of this step, all fixed above. Among them: a 4-digit
number before a card shifted the match so the last group stayed in the output; "No."
or a comma right before a card hid it; a card read inside a printed IBAN; IBANs and
cards with double spaces, tabs, thin spaces, dashes or a hyphen before a line break
missed; Excel-rounded and E-notation cards and BINs without their leading zero missed
in XLSX; the phone wrap rule and the previous-line label rule creating new false
positives ("Номер заказа 2025" + line break + "100 000"); test vectors that failed for
another reason than the one they were named after.

### Corpus

* New samples: `ru-invoice-01`, `ru-card-01`, `kk-bank-01`, `en-invoice-01`, and the
  negative `neg-bank-01` (non-Luhn numbers, a 4-4-4-4 run of years, an IBAN-like code
  with no label, a BIC with BIC off).
* `ru-bank-01`: the real bank name and BIC replaced by invented ones; an IBAN added.
* `neg-finance-01` held a valid BIN, which is now a detection; replaced by КБК/КНП codes.
* All identifiers are invented, with computed check digits and invented bank codes
  (995..999).
* Synthetic DOCX, XLSX and CSV tables have an account column ("ИИК", "ЖСК", "IBAN").
* Gates: `KZ_BIN`, `KZ_IBAN` and `PAYMENT_CARD` join the 99 % deterministic gates.

Measured 2026-12-22: text corpus 141 gold values, 100 % precision and recall for every
type; documents 575 gold values in 16 files, all removed, 0 extras, text and structure
kept. The corpus is small and written alongside the rules.

### Known limits

* Russian 20-digit accounts and 9-digit BIKs are not detected.
* A contiguous 16-digit number that passes Luhn (an order number), or four 4-digit
  numbers in an issuer range that happen to pass it ("2304 2305 2306 2307", rooms), is
  read as a card and must be rejected in review.
* A number before or after a card may be replaced with it.
* A card or BIN split by a label in the neighbouring spreadsheet cell is found only by
  its own shape; the neighbouring cell's text is not used as a label.
* The BIN check digit was confirmed on public BINs, not on the text of the 2023 rules.
