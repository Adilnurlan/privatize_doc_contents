# Security

## Reporting a problem

Please report it privately: on GitHub, "Security" → "Report a vulnerability". Do not open an
issue for it, and **do not attach real documents**: an invented file that shows the same
problem is enough.

The most serious problems are:

* a value that was to be hidden can still be found in the exported file, in its text, its
  metadata, its pictures or its history;
* anything of a document (its text, what was found, a mapping, a file name) leaves the
  computer or gets into a log;
* another program or a web page reads documents or mappings through the local API;
* a document that makes the engine run code, read other files or exhaust the computer.

A name or a number that was not *detected* is a limit of detection, not a security problem:
an issue with an invented example is the right place.

## Versions

Only the latest version gets corrections. This is a project of one person, with no promised
time of answer.

## What the program protects from, and what not

The threat model is in [docs/adr/0021-threat-model.md](docs/adr/0021-threat-model.md), what
was measured in
[docs/security/mvp-security-report.md](docs/security/mvp-security-report.md). Detection is
never complete: look through every document before you share it.
