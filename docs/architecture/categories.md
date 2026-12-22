# New categories: bank details, dates of birth, addresses, organizations

Status: plan approved 2026-12-22. Steps 1 (bank details) and 2 (dates of birth) built;
steps 3 to 5 to do.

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
2. **Dates of birth** (built): a date (numeric, or with a month name in ru/kk/en, or a
   year alone in "1998 г.р.") with a birth label nearby. XLSX date cells read as dates.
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

## Step 2: dates of birth (as built)

| Module | Responsibility |
|---|---|
| `engine/recognizers/common/dates.py` | calendar dates in ru/kk/en forms, their ISO key |
| `engine/recognizers/common/date_of_birth.py` | `DATE_OF_BIRTH`: a date or a year with a birth label |
| `engine/core/detection/birth_dates.py` | the same date elsewhere, the date inside an IIN, the count of unlabelled dates |
| `engine/parsers/ooxml/model.py` (`Syntax.DATE_SERIAL`, `Syntax.ISO_DATE`) | XLSX numbers in a date format and `t="d"` cells read as ISO dates |
| `engine/parsers/ooxml/model.py` (`BlockKind.TIMESTAMP`, `Slot.removable`) | the file's own dates and chart caches: removed when they hold a replaced date |
| `engine/core/detection/table_hints.py` | birth columns, and form rows ("Дата рождения" \| "13.03.1998") |
| `engine/exporters/xlsx.py` (`_check_formula`) | refuses a formula that would calculate a replaced value again |
| `engine/core/verification/residual.py` | dates compared by key; source dates kept out of the fresh scan; changed blocks scanned again; copies within kept values found by position |

* **Dates.** Numeric day first (`13.03.1998`, `/`, `-`, a two-digit year only with a
  two-digit day and month, so `1.2.34` stays a section number); month first when the
  first number cannot be a month (`03/13/1998`); year first (`1998-03-13`); with a month
  name: `13 марта 1998`, `«13» марта 1998`, `"13" марта 1998`, `13 наурыз 1998`,
  `4-мамыр 1995`, `1998 жылғы 13 наурыз`, `1995 жылы 4 мамырда`, `1995 жылдың 4
  мамырында`, `13 March 1998`, `March 13th, 1998`, `the 13th of March, 1998`,
  `13-Mar-1998`, `1998-Mar-13`, abbreviations. Only real dates from 1900 to 2100. A
  date's key is its ISO form: `12.08.1992` and `12 августа 1992` are one value, with
  one placeholder. A date with slashes whose numbers could both be months (`05/06/1979`)
  has two readings, 5 June and May 6; it is the same date as either. A month and a year
  without a day (`март 1998`, `1998 жылы наурызда`) is read too, with the key `1998-03`.
  A month word is its stem with one of its endings ("марта", "наурызда"), so surnames
  that start with a month ("Мартынов", "Майоров", "Наурызбаев") are no months.
* **Boundaries.** A date stands between separators: a comma, a semicolon, a tab, a
  hyphen after a letter (`Ким,07.02.1983,830207350400`, `Дата рождения-13.03.1998`);
  not inside a longer number (`1-13.03.1998`, `13.03.1998.5`, `13.03.1998-5`). A
  hyphen between two dates is a range (`01.02.2015-15.03.2015`).
* **Labels.** Whole words or phrases, so "о рождении" (a birth certificate's issue
  date), "first-born" and "туған-туыстар" (relatives) are not labels. Before the date,
  within 20 characters with no digit or redaction mark between: "дата рождения", "дата
  и место рождения", "год рождения", "год рожд.", "число, месяц, год рождения", "д.р.",
  "туған жылы", "туылған күні", "туған күні, айы, жылы", "туған күні мен жері", "туған
  жері мен күні", "date of birth", "year of birth", "DOB", and more; a verb within 30: "родился", "родилась",
  "born". After the date, within 8: "г.р.", "г/р", "г. рожд.", "года рождения", "ж.т."
  (not "г. р/с", a bank account, nor "г.р.н.", a vehicle number); the Kazakh verbs
  "туған", "туылған", "туылдым", "дүниеге келген", "дүниеге келдім" within 30 ("1995
  жылы 4 мамырда Шымкент қаласында туған"), as Kazakh puts the verb last, and only
  inside the clause: a `.`, `;`, `:` or another date between ends it. For the same
  reason "туған" before a date is not a label, nor before a noun ("туған жері", "туған
  күні" as a field, "туған жерге оралды"). Score 0.85, validated.
* **Day labels.** "день рождения", "birthday" and "туған күні" label only the date right
  after them, past a colon or a dash, "is (on)" or a line break ("Birthday: 13.03.1998",
  "my birthday is on 13 March 1998"): not "The birthday campaign ran from 01.03.2024",
  "Happy birthday! Sent 12.05.2024", "День рождения компании — 13.03.2010". They never
  label a year alone ("Birthday party 2024").
* **Lists.** A plural label ("даты рождения детей", "годы рождения", "dates of birth",
  "birth dates", "туған күндері", "туған жылдары") labels every date, month and year of
  the list after it: `13.03.2010, 14.04.2012 и 01.06.2015`, also with a year word or a
  note in brackets before the separator (`13.03.2010 г., 14.04.2012 г.`, `13 марта 2010
  года, …`, `13.03.2010 (son), 14.04.2012 (daughter)`). A label after a list labels it
  backwards: "Дети 13.03.2010 и 14.04.2012 г.р." marks both. A singular label labels one
  date.
* **Where a label may be.** On the date's line; or ending the line before when the
  date starts its own line (a wrapped PDF line, "Дата рождения:\n13.03.1998"); and a
  label may itself wrap ("Дата\nрождения: …"). A blank line separates, and so do words
  before the date on its line. Labels match with any whitespace, no-break spaces
  included. A format hint in brackets does not count towards the distance: "Дата
  рождения (дд.мм.гггг):", "Дата рождения заявителя (полностью):"; "(не указана)" is
  not a hint.
* **A label paragraph.** A DOCX or XLSX paragraph that is only a birth label ("Год
  рождения:") labels the date, month or year that starts the next paragraph of the same
  kind, part and table cell (method `context`): Word forms put the answer in its own
  paragraph, and the recognizer reads one block at a time.
* **A year alone, or a month and a year,** needs its label right next to it, on the
  same line: "1998 г.р.", "Иванов,1998 г.р.", "год рождения: 1998", "born in 1998",
  "born in March 1998", "родился в марте 1998 года", "1998 жылы туған", "1998 ж.
  туған"; not "born out of a 2019 merger". Score 0.6, pattern only.
* **Never a date of birth:** a date after today (with two readings, both after today).
  A two-digit year is the latest year that keeps the date not after today: on
  2026-12-22, `25.12.26` is 1926.
* **The same date written another way.** A full date of birth is spread over the
  document by its key, either reading of an ambiguous date included (method
  `propagated`, with the propagation setting); a year alone, or a month and a year, is
  never spread. The generic text propagation skips dates of birth. A detection with more
  than the date in it (a table cell "13.03.1998 г.") is keyed by the one date inside.
  An ambiguous date shares the placeholder of the date it was linked with when exactly
  one of its readings is another date of birth of the document ("03/04/2015" and "4
  March 2015" are `[DATE_OF_BIRTH_001]`); when both readings are (two people's dates, or
  "03.04.2015" saying which reading is meant), it keeps its first reading's, so two
  different dates never share one. Decisions do not follow this: the reviewer decides
  the linked date by itself.
* **The date inside an IIN.** An IIN's first six digits are its holder's date of birth.
  A date equal to the birth date of a valid IIN detected in the same document is a date
  of birth with no label (method `context`, 0.6): the list "Ким Виталий, 07.02.1983,
  ИИН 830207350400". This goes beyond "a birth label nearby" of ADR 0012; the IIN is the
  evidence (see the amendment there).
* **Unlabelled dates** are counted, never shown: the warning `dates_without_birth_label`
  (kind "limited") says how many dates and months with a year no detection covers (a
  date inside a phone number is not one; the file's own timestamps are not counted), so
  a list of birth dates without a label is not taken for checked.
* **Table headers.** The recognizer's labels are the column titles ("Дата рождения",
  "Дата и место рождения", "Д.р.", "Г.р.", "Год рожд.", "Туған күні", "Туылған күні",
  "Туған күні мен жері", "Date and place of birth", "DOB", "Birthday", ...), also with a
  format hint in brackets or an owner noun ("Дата рождения сотрудника", "… ребенка"): a
  cell under them that holds a date, a month and a year, or a year 1900..2099 (also with
  "г.", "года", "ж."), is a candidate. The candidate covers the dates of the cell
  (`13.03.1998` of `13.03.1998, г. Алматы`, `1998` of `1998 г.`), or the whole cell when
  only a time or punctuation is next to its date.
* **Which row is the header.** Of the first 10 rows, the one with the most titles. A
  title is a keyword that is not a form label, not in a column of labels and has no data
  above it; a row of one cell (a caption) and a row with labels ("Ответственный:" \|
  name) are not headers. A repeated header row further down is skipped, not taken for
  data.
* **Forms.** A value is labelled by its label cell: the nearest non-empty cell to its
  left, so a label merged over two columns (DOCX `gridSpan`, an XLSX merge) reaches its
  value. A cell is all its paragraphs ("Дата рождения" + "(дд.мм.гггг)", "Дата" +
  "рождения", a value with "г. Алматы" under it). A keyword is a label when it ends with
  a colon before a value, or when it is in a column of labels: one with confirmed labels
  of at least two types (a label with a plausible value on its right), so "ФИО" \|
  name, "Должность" \| …, "Дата рождения" \| date is a form even when the other labels
  are unknown. Keywords among data ("Клиент" in a category column, "Телефон" in an
  inventory, "Birthday" as an event) are values, and a surname equal to a keyword
  ("Swift", "Card" under "Last name") is still a name.
* **The file's own dates.** Creation, save and print dates (`docProps/core.xml`) and the
  dates of revisions and comments (DOCX `w:date`, Microsoft 365's `w16du:dateUtc`,
  `w16cex:dateUtc`, in every WordprocessingML part, as styles and numbering keep
  formatting revisions; XLSX threaded comments' `dT`) are `timestamp` blocks: the date of
  birth is linked there like anywhere else (a newborn's record made on the day). They
  lend no label and are left out of `dates_without_birth_label`: they say when the file
  was worked on, not whose dates it holds. A timestamp is no text, so one that gets a
  replacement is removed (an optional attribute or element), reported as
  `docx_values_removed` / `xlsx_values_removed`; the others stay.
* **Stored dates.** The date a Word date picker stores (`w:sdtPr/w:date/@w:fullDate`) is
  the document's content, an `other_text` block: it is linked to the date of birth
  beside it, removed the same way when it gets a replacement, and counted in the
  warning when its shown text hides the year ("13 марта"). A custom document property's
  name labels its value ("Дата рождения" = "13.03.1998"); its items are read too, in
  lists (`vt:vector`, `vt:array`). One of type date (`vt:filetime`, `vt:date`, also in a
  list) is removed with its property when it holds a replaced value, as a date must
  stay a date.
* **XLSX date cells.** A number in a date format is read as the date it shows
  (`1998-03-13`, with the time when there is one; the 1904 date system too), so dates
  of birth in spreadsheets are found like the rest. Serials before 1900-03-01 (Excel's
  fictional 1900-02-29) and times of day stay numbers. A replaced date cell is written
  back as text (`xlsx_numbers_to_text`); other date cells are untouched. A cell of type
  `d` (ISO 8601, `1998-03-13T00:00:00`) is read the same way. The old warning
  `xlsx_date_cells` is gone. Durations (`[h]:mm`, `[mm]:ss`) are numbers: 62.5 in
  `[h]:mm` is 1500 hours, not 1900-03-02.
* **XLSX formulas.** Excel calculates a formula again when the file is opened, so a
  replaced cell (any result type, text results included) whose formula holds the value
  refuses the export with the cell's address: a constant formula (`=35867`, `=1+1`); a
  number, or a number in a text literal, equal to the cached result or to the replaced
  value (`=IF(A1,35867)`, `=VALUE("35867")`, `=TEXT(900101300126,"0")`); for a date of
  birth, a number that is its date serial (`=TEXT(35867,"dd.mm.yyyy")`) or `DATE(…)` with
  constant arguments that is the date (`=DATE(1998,1+2,13)`, `=DATE(98,3,13)`, months
  and days carried over as Excel does). Another `DATE(…)` is not the value
  (`=IF(C2="",DATE(1900,1,1),C2)`), and a formula that refers to other cells (`=C2`,
  `=E2`, `=[@DOB]`) is kept: those cells are anonymized themselves. A date in a text literal
  (`=DATEVALUE("1998-03-13")`) is replaced like any text.
* **XLSX formulas without a value.** Programs that write workbooks (openpyxl, scripts)
  store formulas without a calculated result; their results are not read, and the
  warning `xlsx_formulas_without_values` (kind "limited") says how many there are. An
  empty text result (`t="str"`, `<v></v>`) is a result.
* **XLSX chart caches.** A chart keeps a copy of the cells it shows. A number cache in
  a date format (`<c:formatCode>dd\.mm\.yyyy</c:formatCode>`, and an Excel 2016 chart's
  `cx:lvl formatCode`) is read as dates, in the chart's own date system or else the
  workbook's, so the copies of a date of birth are found; a point that gets a
  replacement is removed from the cache (Excel reads the cells again), reported as
  `xlsx_values_removed`.
* **XLSX pivot caches.** Their dates (`<d v="1998-03-13T00:00:00"/>`, `minDate`,
  `maxDate`, date grouping) are read, so the copies of a date of birth are shown; they
  must stay dates for Excel to open the file, so replacing one refuses the export, as
  for sheet names. The cache keeps every column of the source range, used in the
  pivot table or not, so the advice is: leave the column out of the source range and
  refresh, or delete the pivot tables, or keep those copies.
* **Verification.** The recognizer is in the fresh scan. A replaced full date is also
  compared by key with every date in the output (either reading, and a formula's
  `DATE(y,m,d)`), so the same date written another way is a residual. A year alone, or a
  month and a year, is checked by the fresh scan only: "1960" elsewhere in the output
  is not that person's birth year. The output can put a label next to a date the
  analysis saw without one: a removed value leaves "Дата рождения:" at the end of a PDF
  line, a CSV header ends the line before the first record, the shared-string table
  puts a header before a cell's text, a reviewer's own replacement ("[скрыто]") has no
  digit to stop the label. So a date of birth the fresh scan finds among the dates,
  months and years of the source document is not an unreviewed finding: the analysis
  looked at that date, and it is counted in `dates_without_birth_label`. That leaves one
  gap, closed separately: a replacement can itself bring a label next to a date ("Дата
  рождения Сапаровой Айгерим: 13.03.1998" with the name replaced by "[ФИО]"). So every
  changed block, with the plan applied and a replaced date of birth standing as a
  redaction mark, is scanned again for dates of birth; one found there that the
  reviewer did not reject is unreviewed. A replaced year or month of birth still in the
  output is found by the fresh scan, because its own year is not taken for a known date.
  A replaced value found in the output only inside values the reviewer kept counts as
  kept: "+7 727 250 00 00" (or "8 (727) 250-00-00", the same digits) inside the kept
  "+7 727 250 00 00 доб. 100", or an ambiguous "03/04/2015" through a reading of the
  kept "4 March 2015". Every copy of the replaced value is looked at, in each way it is
  compared (text, digits, IBAN characters, a date's readings, `DATE(…)`): a copy that is
  not within a kept value of the same type, at word boundaries, is a residual. So
  another copy ("4 марта 2015" elsewhere) is still one, and so is "Ли" in "Ли Минжан"
  beside the kept "Ли Мин" (a name is compared case-sensitively there). A kept value
  split between DOCX runs or XLSX rich-text runs is still that value. The fresh scan
  leaves findings within kept values of their type alone too.
* **Name filter.** Headings of minutes ("Слушали", "Постановили", "Решили",
  "Присутствовали") are not names; spaCy tagged "Слушали" in a synthetic DOCX.

### Review

* One decision covers every spelling: approving, rejecting or renaming a date of birth
  "everywhere" (and `--reject-text`) applies to every pending detection of the same
  date, however written, as they share one placeholder. The same holds for the other
  types compared by a normalized value (phones, IINs, BINs, IBANs, cards, e-mail, IP
  addresses, BICs).
* A date of birth added by hand is marked wherever the same date is written, so
  "13.03.1998" as Excel shows it also marks the date cell the document holds as
  `1998-03-13`.
* A phone number's extension is part of it: "+7 727 250 00 00 доб. 100" and "… доб.
  345" of one office line reach two people, so they get two placeholders and two
  decisions. The digit check of verification leaves a number with an extension to the
  text match and the fresh scan.

### Corpus

* `ru-medical-01`: the date before "г.р." is now gold, and it is the date the patient's
  IIN encodes (15.08.1992).
* New samples: `ru-hr-01` (date and place of birth, a spouse's "1985 г.р.", a
  daughter's "14 мая 2012 года рождения", an order date), `ru-list-01` (dates of birth
  without a label next to IINs that encode them), `kk-cv-01` (`1995 жылғы 4 мамыр`, the
  same date as `1995 жылы 4 мамырда ... туған`, "2019 жылы туған", a "2017 жылдан"
  trap), `en-hr-02` (`17 September 1979`, the same date as `09/17/1979`, "born in
  1981", a start date). Negatives: `neg-dates-01` (contract and invoice dates, "о
  рождении"), `neg-dates-02` (US dates, a version number, "born out of", "first-born"),
  `neg-dates-03` (Kazakh contract dates, "туған-туыстар").
* Synthetic DOCX, XLSX and CSV tables have a date-of-birth column ("Дата рождения",
  "Туған күні", "Date of birth"): the row's date of birth, or the one its IIN encodes.
  In XLSX a date in `dd.mm.yyyy` is stored as a real date cell: the new trap
  `date-cell`. The document benchmark reads date cells with openpyxl.
* The PDF reader of the benchmark skips fonts' ToUnicode maps: they list glyph codes in
  hex (`<2019>`), not document text, and a year matched one.
* Gates: `DATE_OF_BIRTH` joins the 99 % deterministic gates.

Measured 2026-12-22, after the fixes of both reviews: text corpus 164 gold values (12 dates of
birth), 100 % precision and recall for every type; documents 685 gold values in 16
files (3 date cells), all removed, 0 extras, 16 of 16 verified, text and structure kept.
The corpus is small and written alongside the rules. The test suite has every reviewed
case as a test (`tests/detection/test_dates.py`, `test_date_of_birth.py`,
`test_birth_dates.py`, `test_table_hints.py`, and the verification, review and XLSX
tests).

### Known limits

* A date of birth without a label, not in a labelled column and not encoded in an IIN
  of the document ("Иванов Иван, 12.03.1990" alone) is not found; the warning counts it.
* A label within reach of another date is taken for its label: "Дата рождения: нет, от
  12.05.2020" marks the second date. The reviewer rejects it.
* A date that happens to equal an IIN's birth date (a contract signed on the holder's
  birthday) is marked.
* Month names are ru, kk and en only; Roman-numeral months (`13.III.1998`) and dates
  without a year are not read.
* Two-digit years are read as the latest year not after today (`27` is 1927).
* Over-redaction by the verbs and day labels: "Our company was born in 2015", "The idea
  was born in 2019", "Компанияның туған күні 2024 жылғы 1 маусымда тойланады" mark the
  year or date. The reviewer rejects them.
* PDF tables are read one cell per line: under a header line "Дата приёма | ФИО | Дата
  рождения", the label "Дата рождения" ends the line before the first row's first cell,
  so that date (the hire date) is marked and the date-of-birth column is not; the
  warning counts the unmarked dates. Column hints need table cells, which PDF does not
  give.
* A date of birth stored in a General-format cell as its serial number (`35867`), or
  copied there by a formula, is a number to every reader and is not found; nor is a
  serial in another sheet's formula constants. A cell in a date format is found.
* A label in the cell above its value, below a table's first rows, is not read
  (forms label to the left).
* The fresh scan does not report a date of birth that the source document already had
  (see Verification): if the output shows a label next to such a date that the analysis
  missed, verification does not catch it unless a replacement in that block put it
  there. The analysis looks at the same text, so this happens only when a label and a
  date are in different blocks (two cells, two lines of a PDF table), which the hints
  above and the warning cover.
* A blank line separates a label from a date, also inside one Word paragraph ("Дата
  рождения:" + two line breaks + "13.03.1998"); the warning counts the date.
* A formula cell saved without its value (see above) is not read; a shared formula's
  other cells are not checked for constants (only the first cell holds the formula's
  text).
* A date of birth assembled by a formula from cells that hold its parts
  (`=DATE(C2,D2,E2)` over 1998, 3 and 13) keeps those parts: they are plain numbers,
  found only when their column's header says what they are.
* A date in an attribute of a part the parser has no model for is no block (its text
  nodes are): a date of birth there fails verification, and only rejecting the date of
  birth itself resolves it.
* A kept XLSX date cell whose formula writes the same date (`=DATE(2015,3,4)` showing
  the kept "4 March 2015") while an ambiguous "03/04/2015" is replaced: the formula's
  `DATE(…)` is not within the kept cell's text, so verification fails though nothing
  leaks. Rejecting the ambiguous date too, or replacing the formula by its value in
  Excel, resolves it.
* A chart's number cache in the General format (no date format code, as when the chart
  is not linked to the source's format) holds a date of birth as its serial number
  (`35867`) and is not read as a date, like a General-format cell.
* A timestamp is compared by its UTC day: a revision made on 13 March at 01:00 in
  Almaty is `1998-03-12T19:00:00Z` and is not linked to "13.03.1998".

