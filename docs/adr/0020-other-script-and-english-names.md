# 0020. Words of the other script inside a sentence; English name forms by rules

Status: accepted, 2026-12-24 (Phase 4, step 8). Extends 0003 and 0014.

## Context

The analyzer gives each sentence one language. It forms runs of sentences in one
language and reads each run with that language's NER model (spaCy for English, XLM-R for
Russian and Kazakh). Step 8 measured documents whose languages change inside a sentence
(a new `switch` language of the generator, with its own held-out templates). Such text:

* a Russian contract with English terms;
* a Kazakh form with Russian clauses;
* chat lines such as "Please send the NDA to Сергеева Анна".

Two problems showed up:

* **A Cyrillic name inside an English sentence** goes to the English model. That model
  calls "Сергеева Анна" an organization, and the engine only suggests organizations that
  come from a model. The name was kept unless the reviewer noticed it.
* **English name forms the English model misses** (dev; held-out PERSON recall in English
  was 77.7 %):
  - "Last, First" in a list of references;
  - a middle initial ("Sophie B. Martin");
  - an initial before the name ("E. Williams");
  - a first name alone after a greeting ("Hi Andrew,");
  - Kazakh and Russian names in Latin letters ("Marat Kasymov");
  - the possessive ("Turner's").

Two more causes were found in the sentence splitter, not in the models:

* it was case-insensitive as a whole, so `\p{Lu}` matched small letters too, and
  "Acme Holdings Inc. as the Supplier" was cut after "Inc.";
* it cut after initials written together ("Ж.Б. Сулейменовой").

## Decision

1. **The other script inside a run** (`other_script`, `Analyzer._with_other_script`).
   A capitalised word or an initial in the other script marks a stretch. Each stretch is
   read with the other script's recognizers as well. Then:
   - *Cyrillic stretches in an English run* are read as Russian or Kazakh (the script
     detector decides). The English model's results inside them are dropped. The names
     found there carry the language they were read in.
   - *Latin stretches in a Russian or Kazakh run* are read as English. The English reading
     only **widens** a name the run's own model found ("Clark" to "M. Clark"). It adds no
     names of its own. Without that limit, on FactRuEval-2016 the English model called
     brands and titles inside Russian sentences names ("Depeche Mode", "Skoda Octavia",
     "La Rascasse"). That cost 4.4 points of precision (94.2 % → 89.8 %) and found no
     name the Russian model had missed (recall 92.0 % both ways).
   - Kazakh in Latin letters is already read through Cyrillic (ADR 0016) and is left out.
2. **English name forms by rules.** These are recognizers for English text only, scored
   below the models (0.6 to 0.7) and pending review like every detection:
   - a middle initial (`MiddleInitialRecognizer`), with a list of words that label parts
     of documents ("Section B. Terms", "Appendix A. Rates");
   - a name after a greeting at the start of a line (`GreetingNameRecognizer`), with a
     list of group and role greetings ("Dear Sir", "Hi team"). Case is ignored in the
     greeting only, so "hi thanks for the update," names nobody;
   - a capitalised given name and a surname with a Kazakh or Russian ending
     (`LatinSurnameRecognizer`): -ov, -ova, -ev, -enko, -uly, -kyzy and others. The
     -in / -ina endings were left out because English words end so ("Internet Domain",
     "North Carolina").

   The spaCy results are also widened by `latin_name_forms`:
   - an initial before the name;
   - a middle initial and surname after a one-word name;
   - "Surname, " before a one-word name at the start of a line.

   A possessive "'s" is trimmed from the name.
3. **Sentence splitting**: case is ignored only in the list of abbreviations, and a
   letter after a dot ("Ж.Б.") counts as an initial.
4. **Phones**: a match that is a date with dots ("13.10.1964") is not a phone number.
   libphonenumber accepts some such dates as numbers of some region.
5. **Corpus convention**: when an organization's form ends a sentence or a line
   ("… Brightpath Media Inc."), the final dot belongs to the sentence, not to the gold
   span (`tests/fixtures/corpus/README.md`). The engine did this already. The generator's
   gold did not, so English organizations scored 81 % exact while the whole value was
   removed.

No new dependency.

## Consequences

Held-out, 25 documents per language and kind, before and after (exact span match).
The `switch` templates of held-out are never looked at; its errors are not printed.

| | before | after |
| --- | --- | --- |
| PERSON, en, P / R | 84.0 % / 77.7 % | 98.8 % / 96.6 % |
| PERSON, mixed, P / R | 98.6 % / 91.4 % | 100 % / 99.8 % |
| PERSON, switch, P / R | 100 % / 100 % | 100 % / 100 % |
| ORGANIZATION, en, F1 | 81.3 % | 100 % (gold convention, item 5, and the splitter) |
| all types, F1 | 97.9 % | 99.5 % |

* FactRuEval-2016 test: unchanged (94.2 % / 92.0 %).
* The hand-written corpus and the document benchmark are unchanged.
* Analysis time: 108 ms per generated held-out sample against 104 ms (dev: 115 against
  110). A run with stretches of the other script is analysed once more; FactRuEval
  documents take 528 ms against 518.

Limits:

* Some forms are left to the English model and are still missed (dev):
  - "Last, First" when the model finds neither part;
  - a name in an e-mail subject the model calls an organization ("Sophie Walker's
    report");
  - an initial and surname alone ("D. Morgan").
* The Latin-surname rule can take a capitalised word and a city ("Visit Rostov"). Its
  detections are pending review.
* In a Russian or Kazakh sentence, a Latin name the run's model does not find at all is
  still missed. Precision was kept over it.
