# New categories: bank details, dates of birth, addresses, organizations

Status: plan approved 2026-12-22. Steps 1 to 5 built (bank details, dates of birth,
addresses, organizations, closing checks).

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
3. **Addresses** (built): street level only (street, house, flat; the postcode, city and
   region next to them are part of the value); a city or country alone is not removed.
4. **Organizations** (built): a legal form (ТОО, АО, ИП, ЖШС, АҚ, LLP, LLC, Ltd, JSC, …) with a
   name; model-only organizations as suggestions; propagation by the name without the
   legal form.
5. ADRs, README, a final check on real documents (with the owner's permission): see
   Step 5.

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
* A PDF table without lines between its columns, or on a scanned page, is read one cell
  per line (ADR 0034): under a header line "Дата приёма | ФИО | Дата рождения", the label
  "Дата рождения" ends the line before the first row's first cell, so that date (the hire
  date) is marked and the date-of-birth column is not; the warning counts the unmarked
  dates. Column hints need table cells, which only a table with lines gives.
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


## Step 3: addresses (as built)

| Module | Responsibility |
|---|---|
| `engine/recognizers/common/address.py` | components, chains, the street-level rule, labels, the placeholder key |
| `engine/core/detection/table_hints.py` | address column headers ("Адрес", "Мекенжайы", "Address", …) and street columns ("Улица", "Көше", "Street") |
| `engine/core/detection/conflicts.py` | a person's name given back from the start of an address |
| `engine/core/detection/propagation.py` | addresses spread only with a number |
| `engine/core/verification/residual.py` | the strict address scanner of the output |

* **Components.** Each part of an address is found by its own marker, in Russian,
  Kazakh and English, with the abbreviations of everyday writing, of registry extracts
  and of transliteration (`ul.`, `d.`, `kv.`):
  * street with its type: before the name (`ул. Абая`, `пр-т Достык`, `ул. 8 Марта`,
    `пр. аль-Фараби`, `наб. реки Фонтанки`, `Via Roma`), after it (`Сәтбаев көшесі`,
    `Абай даңғылы`, `Азаттық д-лы`, `Невский пр.`, `Кутузовский проспект`, `Baker
    Street`, `Abay ave.`, `Friedrichstr.`), with initials before the name (`пр. Н.
    Назарбаева`) and the lower-case words of Kazakh names (`Төле би`, `Қабанбай батыр`,
    `Жибек жолы`); Russian full words also in oblique cases (`на улице`, `в доме`),
    Kazakh types with their case endings (`көшесіндегі`, `15-үйде`, `пәтерінде`); a
    marker glued to its value (`г.Алматы, ул.Абая, д.10`); a line may wrap after a
    marker or inside a name (`ул.` + line break + `Абая`); after `ул.`, `улица`,
    `проспект`, `мкр.` a name in lower case before its house (`ул. абая, д. 10`); the
    lines of Vasilyevsky Island (`6-я линия В.О.`), not a hotline ("Горячая линия
    1414");
  * microdistrict (`мкр. Самал-2`, `4 мкр.`, `Ақсай-4 ш.а.`, `ж/м`, `ЖМ «Лесная
    поляна»`), residential complex, business centre, garden or garage cooperative (`ЖК
    «Хайвил»`, `ЖК Esentai City`, `«Хайвил» ТҮК`, `СНТ «Ромашка»`; `СТ` only with a quoted
    name, `ГК` only before its row or box: "ГК «Альфа»" is a group of companies and "ГК
    РК" the Civil Code);
  * house, building, flat, office, room, floor, entrance, plot, PO box (`д. 10`, `доме №
    12`, `10-үй`, `12 «А»`, `б/н`, `вл. 3`, `корп. 2`, `3 блок`, `С блогы`, `кв. 5`,
    `5-пәтер`, `пом. 1-Н`, `ВП-5`, `2 подъезд`, `Apt 4B`, `Unit #3`, `ряд 3`, `бокс 15`,
    `а/я 12`), also as a form's field (`дом: 22`, `кв.: 5`) and in the upper case of
    registry extracts (`Д. 7`, `ПОМЕЩ. 1/1`); `стр. 1` is a building only after a house
    (after a street it is a page: "Невский проспект, стр. 45");
  * city, village, district, rural district (`с/о`, `ауылдық округі`), region (also
    `ВКО`, `СҚО`), country; a postcode: six digits, a UK postcode, a US state with its
    ZIP, a Canadian province with its code, five digits before a European city (`10115
    Berlin`); Kazpost's building code (`A05C9Y3`, also `Z05 X1Y2` and with Cyrillic
    look-alikes `Х12Т4М8`, not after "Артикул", "SKU", "Model").
* **Chains and the street level.** Components next to each other (spaces, a comma, a
  dash, a preposition "по", "в", "на", at most one line break) form a chain. A chain is
  an address when it has a street level of its own: a street and its house (a number,
  a house or a building right after the street, or an English or French house number
  before it: `221B Baker Street`, `12 rue de Rivoli`), a street and its plot, a
  microdistrict or complex with a house, flat, building or plot, a village with a house
  or plot after it, a rural district with a plot, a building code with another street
  level part or a city, a PO box with a postcode or city. A spaced Kazakh house ("12
  үй") counts only after its street, microdistrict or complex or before its flat. A
  second street after a complete street and house starts a new address (a list),
  unless a corner or a conjunction joins the two (`уг.`, `угол`, `и`, `мен`, `/`, a
  bracket: "ул. Розыбакиева (уг. ул. Тимирязева), 247"). A bracket the address opened
  is closed in its span.
* **The span is the whole chain.** "050000, г. Алматы, ул. Абая, д. 10, кв. 5" is one
  value and one placeholder: removing the street level and leaving the postcode and city
  next to a placeholder gave no privacy and two placeholders for one address. A city, a
  region, a country or a postcode alone is not an address and is left.
* **Labels.** After an address label ("Адрес регистрации", "проживающий по адресу",
  "прописка", "место проживания", "Мекенжайы", "мекен-жай", "тұрғылықты жері",
  "Registered office", "residing at", …; also a Kazakh label after the address, "…
  мекенжайында тұратын"), less is enough: a street without its house, a name and a
  number without a street type ("Адрес: Алматы, Абая 10-5"), Aktau's `14-5-12`, and a
  building code alone after a postcode label ("Индекс: Z05X1Y2"). These are found at
  0.6 without validation; a chain with its own street level at 0.85 (higher with a
  label). Words that are labels and common words ("адрес", "мекенжай", "address",
  "located at", "проживает") are such a label only before a colon or a dash, also with
  one word or a bracket between ("Адрес объекта:", "Адрес (улица, дом, кв.):"); "в
  адрес Ответчика" and "will address Issue 42" are none. A label must be in the
  chain's sentence. A label of an e-mail, web or IP address ("E-mail address", "адрес
  электронной почты", "электрондық пошта мекенжайы") is no address label. Without a
  label a name and a number is part of an address only when a flat or an office
  follows it ("Абая 150, кв. 5"), not a room ("Абая 150, комн. 5").
* **Not house numbers.** A year with "г.", "года" or "жылы" after it ("ремонт ул.
  Абая, 2024 г."), a year after a street without a flat or building after it ("Wall
  Street 2024 outlook"), a year after "in", "since", "by" before an English street ("In
  2023 Wall Street"), a number after a reference word ("Section 5 Park Lane", "Lesson 4
  Great Silk Road", "ст. 15", "п. 3"), a number with a measure, also after its value in
  words or in thousands ("Площадь Помещения 54 (пятьдесят четыре) кв. м", "1 250 кв.
  м"), a count (a bare number before a word in lower case that is no address marker:
  "Сәтбаев көшесі 2 жыл бұрын", "Oxford Street 5 stores", "Площадь Республики 10 тысяч
  человек"), the first digits of a phone ("ул. Абая 8 701 555 12 34"), a quarter of a
  year ("за 3 кв. 2024", "2024, кв. 3").
* **Not street names.** A capitalised word that starts a sentence ("Ол", "В", "The",
  "In"), a party or an object of a contract ("Арендатор", "Компания", "Помещения",
  "Сатушы", "Tenant", "Bank"), a Kazakh "our" or "your" ("Кеңсеміз Абай даңғылы"), a
  title ("Mr", "Dr"), a month or a weekday, a unit of storage ("15 GB Google Drive"),
  "Выпуска" after "Проспект" (a prospectus), "Общая" or "Торговая" before "площадь" (the
  full word after a name is not read as a square; `пл.` is).
* **A person before a street.** A capitalised name before a type that follows it is
  read as part of the street's name ("Нұрланова Айгүл Сәтбаев көшесі 22-үйде"). When
  NER finds the person and the rest after the name is an address of its own, conflict
  resolution gives the name back: the person "Нұрланова Айгүл" and the address
  "Сәтбаев көшесі 22-үйде". A street named after a person stays whole ("Мұхтар Әуезов
  көшесі 22": "көшесі 22" is no address).
* **Placeholders.** The key is the whole chain, its postcode and city too, part by
  part: case-folded, `ё` read as `е`, the types and markers in one spelling (`улица`,
  `улице` → `ул`; `проспект`, `пр-кт` → `пр`; `квартира` → `кв`; `street`, `str` →
  `st`; `#`, `unit`, `suite` → `apt`), a type or marker that ends a part put first
  ("Абая ул." is "ул. Абая", "3 этаж" is "этаж 3"), house markers dropped from a house
  only, a house letter joined to its number ("10 А", "10 «А»" → `10а`), "10к2" read as
  house 10, building 2. So "г. Алматы, ул. Абая, д. 10, кв. 5" and "г. Алматы, улица
  Абая, 10, квартира 5" get one placeholder; flats 5 and 6, the same street and house in
  Almaty and in Astana, and an address with its city and the same without it get two:
  one placeholder never stands for two homes. One review decision covers every spelling,
  as for the other keyed types.
* **Table headers.** "Адрес", "Адрес регистрации", "Прописка", "Место нахождения",
  "Мекенжайы", "Тұрғылықты жері", "Address", "Shipping address" (and more, in
  `table_hints.py`) make a cell's address a candidate with the labelled rule ("Сәтбаев
  22"); a city alone in such a column is not. A street column ("Улица", "Көше", "Street
  name") makes each name in it a candidate: a table "Город | Улица | Дом" gives the
  street, and the house number alone does not locate a home.
* **Propagation.** An address is spread to its other occurrences only when it has a
  number: a street's name from a "Улица" cell ("Абая") is no address elsewhere.
* **Verification.** The fresh scan of the output uses only addresses with their own
  street level, each within one line, its parts joined by spaces or by a comma with a
  space after it: the output joins text nodes, lines and the cells of a CSV row (a bare
  comma, a tab), where a street of one cell and a number of the next would read as an
  address.
* **Sentences.** Address abbreviations (`мкр.`, `корп.`, `оф.`, `пр-т`, `көш.`, `даңғ.`,
  `ave.`, `apt.`, …) do not end a sentence, so the language of an address is the
  language of its sentence.
* **Name filter.** Address labels ("Фактический", "Юридический", "Адрес", "Мекенжайы")
  and an invoice's fields ("Bill to:", "Ship to:") are not names; spaCy tagged them at
  the start of a line.
* **Time.** The name patterns are atomic and bounded (at most four hyphenated parts, a
  lower-case name of at most 31 letters), the chains are built in one pass: a block of
  3000 addresses, a list of 4000 streets, a DNA sequence or a run of 4000 hyphenated
  words in one cell take linear time (about a second or less each on the test machine).

The rules were checked against 199 examples written by two research passes (Kazakh
formats and the 2026 addressing rules; Russian, English and other foreign formats with
traps); the six disagreements left are the decisions above and the limits below.

### Review

An adversarial review on 2026-12-23 had three agents attack the recognizer from three
sides (missed addresses and wrong spans, false positives, integration with the
pipeline). They reproduced about 40 problems with invented inputs, among them:

* missed or cut addresses: a marker glued to its value ("ул.Абая"), a line wrapped after
  a marker or inside a name, a lower-case name, "12 «А»", "ВП-5", a street and its plot,
  a rural district and its plot, "наб. реки Фонтанки", "Washington" before a ZIP code
  read as "Ave NW Washington", a bracket left open after "(уг. ул. Байзакова";
* false positives: counts and measures after a street ("2 жыл бұрын", "54 (пятьдесят
  четыре) кв. м", "10 тысяч человек"), a phone after a street, "Общая площадь 54",
  "Трасса Формулы 1", "пр. Минфина № 5" (an order), "ГК «Альфа», офис 5", "Проспект
  Выпуска 3", "Горячая линия 1414", "в адрес Ответчика" and "will address" as labels,
  a party of a contract or "Mr" taken into a street's name, a room after a name and a
  number;
* integration: one key for one street and house in two cities (now two placeholders), a
  name before a street that NER found as a person overlapping the address, a street
  column ("Улица") without a hint, a street's name spread through the document, a CSV
  row's cells read as one address by verification, and catastrophic backtracking (141 s
  on "A-T-G-C-" repeated 1000 times; 21 s on 5000 hyphenated words).

All are fixed, each with a test, except those listed under Known limits.

### Corpus

* New samples: `ru-requisites-01` (an organisation's legal and actual address),
  `ru-hr-address-01` (registration and residence in an HR form), `ru-claim-02` (a
  claim: a street with its house and flat, a village street, a PO box), `kk-address-01`
  and `kk-letter-02` (Kazakh forms, microdistrict, house and flat with endings),
  `en-invoice-02` (US and UK addresses in an invoice, "Bill to:"), `mixed-address-01`.
  Negatives: `neg-address-01` to `neg-address-03` (cities and regions alone, quarters,
  square metres, articles and clauses, "Supreme Court", "Wall Street", years).
* `kk-letter-01` and `ru-claim-01` were already ids of older samples: the new ones were
  renamed to `-02` (the uniqueness test is a model test and had not run); `ru-claim-02`
  has an IIN so that the XLSX number-cell trap keeps three values.
* Synthetic DOCX, XLSX and CSV tables have an address column ("Адрес", "Мекенжайы",
  "Address").
* Gates: `ADDRESS` joins the 99 % deterministic gates.

Measured 2026-12-23, after the fixes of the review: text corpus 190 gold values (17
addresses), 100 % precision and recall for every type; documents 794 gold values in 16
files, all removed, 0 extras, 16 of 16 verified, text and structure kept. The corpus is
small and written alongside the rules. The test suite has the reviewed cases as tests
(`tests/detection/test_address.py`, `test_table_hints.py`, `test_conflicts.py`,
`test_propagation.py`, `test_name_filter.py`, and the anonymizer test of one address
written two ways).

### Known limits

* An address without a street level of its own and without a label is not found: "д. 5,
  кв. 7" in a form split into fields, "Абая 150" in running text, a street without a
  house ("живёт на ул. Абая"), "Broadway" or "Абая" alone, "Абая 150, 2 этаж",
  "Общежитие № 3, комн. 305". Under an address label or column header most of them are
  found.
* An address split over table cells is found cell by cell: the "Улица" column and an
  address column are hints, a "Дом" or "Кв." column alone is not one.
* Latin-script Kazakh (the 2017, 2018 and 2021 alphabets: `Abai dañğyly, 10-üi`) is not
  read; Cyrillic Kazakh is.
* Foreign formats beyond Russian, Kazakh, English, US, UK, Canadian and a few German,
  French, Italian and Spanish forms are not read (Turkish, Dutch). A foreign city that
  is not among the known cities and has no marker ("Auckland", "Sydney NSW 2000" after
  an English street) is left next to the placeholder: a city is no street level. An
  English house number before its street with a comma between ("38, Dostyk Ave.") and
  a house number in words ("One Canada Square") are not read.
* A numbered street ("ул. 5"), a microdistrict whose name has a lower-case word and no
  quotes ("ж/м Лесная поляна"), a square written in full after its name ("Красная
  площадь, 1"), a business centre written after its name in English ("Nurly Tau BC")
  and a decimal office number ("офис 3.2") are not read; the rest of the chain is.
* A capitalised name before a street type that NER does not find as a person stays in
  the address ("Tenant Mr Smith Baker Street 221B": "Smith Baker Street 221B"); one
  after a street under a label too ("Адрес: ул. Абая Иванов Петр"). Both are replaced
  with the address, so nothing leaks; the type is wrong.
* Organisation addresses (a bank's, a court's, a counterparty's office, a meeting's
  venue) are found like home addresses and must be rejected in review to keep them.
* The same address in Russian and in Kazakh ("ул. Сатпаева, д. 22, кв. 5" and
  "Сәтбаев көшесі, 22-үй, 5-пәтер") gets two placeholders; a partial mention
  ("на Тверской, 7") is not linked to the full address; one address written with its
  city and without it gets two (see Placeholders).
* The registration code of an address (РКА) and cadastral numbers locate a home as
  precisely as its address and are not detected.
* A street column hints every name in it: a table of streets for road repairs is marked
  too and must be rejected in review.

## Step 4: organizations (as built)

| Module | Responsibility |
|---|---|
| `engine/recognizers/common/organization.py` | legal forms, the five patterns, the placeholder key, `is_legal_form` |
| `engine/recognizers/ner/spacy_ner.py`, `kazakh/xlmr_ner.py` | model ORG labels as `MODEL_ORGANIZATION`; party roles dropped from PERSON |
| `engine/core/detection/analyzer.py` | `MODEL_ORGANIZATION` asked per language, turned into `ORGANIZATION` suggestions |
| `engine/core/detection/conflicts.py` | a suggestion that overlaps a firm detection is dropped |
| `engine/core/detection/propagation.py` | the name spread without its form; firm values first; a model tag inside a name taken over |
| `engine/core/anonymization/` | suggestions kept unless approved; one placeholder for the forms of one organization |
| `engine/core/detection/table_hints.py` | organization columns ("Контрагент", "Работодатель", "Ұйым", "Company", …) |
| `engine/core/verification/residual.py` | quoted organizations in the output scan; names matched case-sensitively |

* **Rules.** An organization is a legal form with a name, in five shapes:
  1. a form, then a quoted name: `ТОО «Каспий Технолоджи»`, `ООО "Северный Ветер"`,
     `АО «НК «Жолдас Газ»»` (one level of nested quotes), `ГКП на ПХВ «Алматы Су»`, `ИП
     «Айгерим Флора»`, and the full forms in any case and inflection (`Товарищество с
     ограниченной ответственностью «…»`, `акционерного общества «…»`, `жауапкершілігі
     шектеулі серіктестігі`, `Limited Liability Partnership`);
  2. a quoted name, then a Kazakh or English form: `«Алтын Дала» ЖШС`, `«Сарыарқа
     Энерго» АҚ-мен`, `«Gamma» LLP`, `«Көктем Құрылыс» жауапкершілігі шектеулі
     серіктестігі`;
  3. a form that is never anything else (ТОО, ЖШС, АО, АҚ, ООО, ПАО, НАО, LLP, JSC, …),
     then one to four capitalised words: `ТОО Нурлы Сервис`, `АО Казтест`; it stops
     before an identifier (`БИН`, `ИИН`, `IBAN`) and before another legal form (`ТОО
     Альфа и ТОО «Бета»` are two);
  4. one to five capitalised words, then an English or European form: `Acme Ltd`,
     `Globex Corporation`, `Acme, LLC`, `Müller Werke GmbH`; a party of a contract, an
     article or a preposition does not start the name (`The Contractor Acme Ltd`,
     `between Acme Ltd and Beta Inc.`), and the dot of a sentence is no part of `Ltd.`.
  5. a line that is a name, a comma and a strong form, as job sites and registries
     write it: `Центр цифровых решений, ТОО` (added in step 5).
  A quoted name is `pattern_validated` (0.85); an unquoted one `pattern` (0.75). A
  quoted placeholder or redaction mark (`ТОО «[PERSON_001]»`) is no name.
* **ИП with an unquoted name** is a person's name (`ИП Иванов И.И.`) and is left to
  PERSON.
* **Model organizations are suggestions.** spaCy (`ORG`) and the Kazakh XLM-R model
  (`ORGANISATION`) label organizations, but on the probe most of them were
  technologies, products or contacts (see Why rules first). Their spans go through
  Presidio as the internal type `MODEL_ORGANIZATION`, so Presidio does not merge them
  with a rule's organization at the same place, and the analyzer turns them into
  `ORGANIZATION` with `suggestion: true`. A suggestion:
  * is not replaced while pending, under any pending policy, and does not stop
    `--pending fail`; approved, it is replaced like any other value;
  * is dropped where it overlaps a detection that is not a suggestion;
  * spreads as a suggestion and covers no text a firm value could claim;
  * is counted in the report (`suggestions_kept`) with a warning of kind LIMITED, and
    does not count as a value left for human review in the report's verdict.
  A model's span that is only a legal form ("Участник ТОО вправе") is dropped.
* **Spreading by the name.** After `ТОО «Каспий Технолоджи»`, every other `Каспий
  Технолоджи` is an organization (`propagated-part`), case-sensitively. A one-word name
  spreads only with four letters or more and when it is not a city or country (`ТОО
  «Казахстан»` does not take the country). Firm values spread before suggestions, so a
  rule's name claims the text of a suggestion of the same name. Where only a model
  tagged something inside such a name (spaCy's person `Трейд` in `Медеу Трейд`), the
  name takes it over: the whole name is replaced, so nothing in it leaks.
* **Placeholders.** One placeholder for one organization in every language and
  spelling: `ТОО`, `ЖШС`, `LLP` and the full forms are one family (`llp`), as are `АО`,
  `АҚ`, `JSC` (`jsc`), and so on; the name is compared case- and space-insensitively. A
  name without its form shares the placeholder of the one organization of that name;
  with two (`ТОО «Альфа»` and `АО «Альфа»`) it gets its own. One review decision covers
  every spelling.
* **Tables.** An organization column ("Организация", "Контрагент", "Работодатель",
  "Место работы", "Ұйым", "Жұмыс беруші", "Company", "Employer", "Counterparty", …)
  hints its cells as `context` (0.6): the rule's organization inside a cell when there
  is one, otherwise the whole cell. Cells that say there is no value ("н/д", "нет",
  "n/a", "жоқ", "-") are no hints for any type; that was already promised for PERSON
  and now holds.
* **Party roles.** A single word that names a party ("Исполнитель", "Заказчика",
  "Сторонами", "Party", "Орындаушы") is no longer a person's name from a model: in
  contracts these defined terms are capitalised and spaCy tagged them PERSON.
* **Verification.** The fresh scan of the output looks for organizations with a quoted
  name (the output's text nodes may be joined, so unquoted names are left to the check
  of replaced values). Names of persons and organizations are matched case-sensitively
  in the output: `роза` after `ТОО «Роза»` is no residual.
* **Speed.** The patterns use possessive quantifiers and a name does not start inside a
  chain of words joined by hyphens or dots; long runs of capitalised words, hyphens,
  digits, quotes or legal forms take linear time (under 0.2 s for 100 000 characters on
  the test machine; a run of 50 000 digits took 19 s before the fix).

### Corpus

* Gold `ORGANIZATION` added where the rules find organizations in existing samples
  (`ru-contract-01`, `ru-bank-01`, `ru-invoice-01`, `ru-requisites-01`, `kk-bank-01`,
  `kk-contract-01`, `mixed-contract-01`, `en-contract-01`).
* New samples: `ru-org-01` (a full Russian form, `ИП «…»`, a bare name repeated),
  `kk-org-01` (the full Kazakh form, `«…» АҚ-мен`, a bare name), `en-org-01` (`LLC`,
  `Ltd` at the end of a sentence, a bare name). Negatives: `neg-org-01` (`ТОО` and `АО`
  as words of a law, a ministry, `Заказчик` and `Исполнитель`), `neg-org-02` (`The LLC`,
  a supreme court, `Party`).
* Model-only suggestions are not gold and are not scored: they are not replaced.
* Gates: `ORGANIZATION` joins the 99 % gates of rule-found types.

Measured 2026-12-23: text corpus 213 gold values (20 organizations), 100 % precision
and recall for every type; documents 876 gold values in 16 files, all removed, 0
extras, 16 of 16 verified, text and structure kept. The corpus is small and written
alongside the rules. No adversarial review was run for this step; the checks were the
corpus, the tests in `tests/detection/test_organization.py`, `test_table_hints.py` and
`tests/anonymization/test_anonymizer.py`, and a probe of sentences through the full
models.

### Known limits

* An organization without a legal form (`Kaspi Bank`, `Сбербанк`, `Министерство
  финансов`, `Microsoft`) is at most a model suggestion and is kept unless approved; a
  name after `компании` or `фирмы` alone is not found by rules. Model suggestions
  include technologies and products; models also tag organizations as persons, and
  those are replaced as persons.
* A name in lower case after a form without quotes (`ТОО альфа`), a name longer than
  four words after a form or five before an English one, and forms that are not in the
  lists (`ГК` as a group of companies, `ПКСК`, `ТД` as a trading house) are not read.
* `ИП Иванов` is found only when the model finds the person.
* An organization's name is public in most documents: a bank's, a counterparty's, a
  court's name is replaced like any other and must be rejected in review to keep it.
* A bare name shared by two organizations gets a placeholder of its own; in review it
  is an occurrence of both.
* A rule's name spreads into every capitalised occurrence: `Альфа` as a word elsewhere
  is replaced too.

## Step 5: closing checks

* **Documentation.** ADR 0012 has an amendment per step; the README lists every type
  with its rule and says which are on by default; the corpus README says what is gold
  for each new type.
* **Speed.** Two costs that grew with the square of the values in one block were
  removed (2026-12-23):
  * conflict resolution compared every pair of a block's detections, and merging
    restarted after every merge; it now sweeps the detections by start and compares only
    those that overlap;
  * the search for repetitions looked a value up by its first word, and 3,000 phone
    numbers "+7 701 …" all start with "7"; it now uses the value's rarest word (any word
    of a value is a whole word of the text where the value occurs at word boundaries);
  * the phone recognizer checks its found numbers and the line breaks by bisection.
  One block with 4,000 phone numbers, deterministic recognizers: 21.4 s -> 2.3 s (1,000:
  1.7 s -> 0.5 s). Tests hold 5,000 values in one block under two seconds for each part.
* **Real documents.** One real document, with the owner's permission (2026-12-23): a
  two-page CV exported from a job site as PDF, with the full models. Outputs went to a
  temporary folder; no value of it is in the repository. Only counts and kinds:
  * found and replaced: the name (both occurrences), the date of birth, the phone, the
    e-mail; verification passed; one image was reported as not inspected;
  * missed, now fixed: the employer written as a line "<name>, ТОО" (a new pattern: a
    line of a name, a comma and a strong legal form; the name may have lower-case
    words), and the city after "Проживает:" taken for a person (cities and countries
    are now dropped from a model's person spans, except those that are names too:
    Georgia, Paris, London, Орал, …);
  * left: a field of study taken for a person (replaced, nothing leaks; the text is
    wrong), employers without a legal form, the employer's web site, a university's
    name (public);
  * 60 model suggestions of organizations, of 24 distinct values: 22 technologies or
    products (Docker, PostgreSQL, App Store, …), one university, one employer that the
    rule now finds. They were kept, as ADR 0012 decides; the count confirms that
    replacing model organizations by default would remove mostly technologies.
  A sample written like it (`ru-cv-org-01`, invented) is in the corpus.

## QR codes (2026-12-28)

`QR_CODE`, on by default: a QR code on a PDF page, in an image file or in a picture inside
a DOCX or XLSX, hidden whole whatever it says. It is found in the picture, not in the text,
so no recognizer is behind it and it is not spread to other places. How, and what is
missed: ADR 0033.

## Vehicles (2026-12-29)

`VEHICLE_PLATE`, `VIN` (also body and chassis numbers) and `VEHICLE_CERTIFICATE`, all on by
default, in `engine/recognizers/common/vehicle.py`. A copy in another spelling (Latin or
Cyrillic letters, spaces, dashes) is the same value. Shapes, labels, what is missed: ADR 0038.
