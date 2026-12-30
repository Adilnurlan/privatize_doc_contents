"""Spans an NER model calls a person that cannot be a person's name.

NER models tag capitalised words outside ordinary sentences as names: technology names
in a skills list ("Docker", "Node.js"), a month in a date ("Март 2023"), a label with
its value ("Гражданство: Казахстан"), two layout items read as one ("Docker     React").
Found on a real CV; a synthetic CV in the corpus keeps it covered.

Recall comes first: a rule drops a span only when no person's name has that form or
context. Every rule but the last is about the span's form; the last is a short
dictionary (CLAUDE.md layer 3) of technology names that are not also given names, and
of payment-document labels and the names of identifiers ("ИИН", a table's title).
Only NER results are filtered: patterns, context hints and manual additions are not.
"""

from __future__ import annotations

import regex

__all__ = ["DOCUMENT_LABELS", "IDENTIFIER_LABELS", "NOT_PERSON_TERMS", "is_plausible_person"]

# Characters a written name never contains. Hyphen, apostrophe and dots (initials,
# "Jr.") are allowed; "&" is not a name either.
_NOT_IN_NAMES = regex.compile(r"[\d:;/\\@#+=()\[\]{}«»\"_|<>&%№*]")
# A dot inside a word, after two letters or more: "Node.js", "Vue.js"; not "А.В.".
_DOT_IN_WORD = regex.compile(r"\p{L}{2,}\.\p{L}")
# Three spaces or more, or a tab: two layout items (tags, columns), not one name.
_LAYOUT_GAP = regex.compile(r"[ \u00a0]{3,}|\t")

_MONTH = regex.compile(
    r"(?:"
    # ru, all case forms
    r"январ[ьяеюё]|феврал[ьяеюё]|март[аеуом]?|апрел[ьяеюё]|ма[йяею]|июн[ьяеюё]|"
    r"июл[ьяеюё]|август[аеуом]?|сентябр[ьяеюё]|октябр[ьяеюё]|ноябр[ьяеюё]|"
    r"декабр[ьяеюё]|"
    # kk, with case endings; "Наурыз" is also a given name, the number context decides
    r"(?:қаңтар|ақпан|наурыз|сәуір|мамыр|маусым|шілде|тамыз|қыркүйек|қазан|қараша|"
    r"желтоқсан)\p{L}{0,4}|"
    # en, names and abbreviations
    r"january|february|march|april|may|june|july|august|september|october|november|"
    r"december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
    r")\.?",
    regex.IGNORECASE,
)
# A day before the month or a year after it: the month is part of a date.
_NUMBER_BEFORE = regex.compile(r"\d{1,2}\s*$")
_NUMBER_AFTER = regex.compile(r"^\s*[,.]?\s*\d{1,4}(?!\d)")

# Technology and product names that NER models tag as people in CVs and specs. Words
# that are also people's names (Ruby, Julia, Ada, Swift, Rust) are left out on purpose.
# Compared case-insensitively, word by word.
NOT_PERSON_TERMS: frozenset[str] = frozenset(
    term.lower()
    for term in (
        "Airflow", "Angular", "Ansible", "Apache", "AWS", "Azure", "Babel", "Bitbucket",
        "Bootstrap", "Cassandra", "ClickHouse", "Confluence", "Cypress", "Dart", "Debian",
        "Django", "Docker", "Elasticsearch", "Express", "FastAPI", "Figma", "Firebase",
        "Flask", "Flutter", "Git", "GitHub", "GitLab", "Golang", "Grafana", "GraphQL",
        "Hadoop", "Heroku", "Hibernate", "Jenkins", "Jira", "Kafka", "Keras", "Kibana",
        "Kotlin", "Kubernetes", "Laravel", "Linux", "Material", "MongoDB", "MySQL",
        "Native", "Nest", "NestJS", "Next", "Nginx", "Node", "NumPy", "Nuxt", "Pandas",
        "Photoshop", "Pinia", "PostgreSQL", "Postgres", "Postman", "Prometheus", "PyTorch",
        "RabbitMQ", "React", "Redis", "Redux", "Sass", "Selenium", "Spark", "Supabase",
        "Svelte", "Swagger", "Symfony", "Tailwind", "TensorFlow", "Terraform", "Trello",
        "TypeScript", "Ubuntu", "Vercel", "Vite", "Vue", "VueJS", "Webpack", "Zustand",
    )
)  # fmt: skip
# Labels of payment documents, addresses and minutes that models tag as people at the
# start of a line ("Счёт на оплату", "Алушы: …", "Слушали: …"). None is a name. Compared
# like the terms above, with "ё" read as "е".
DOCUMENT_LABELS: frozenset[str] = frozenset(
    {
        # ru
        "счет",
        "плательщик",
        "получатель",
        "поставщик",
        "покупатель",
        "отправитель",
        "контрагент",
        "реквизиты",
        # address labels: "Фактический адрес: …", "Юридический адрес: …"
        "адрес",
        "фактический",
        "юридический",
        "почтовый",
        "домашний",
        # headings of meeting minutes: "Слушали: …", "Постановили: …"
        "слушали",
        "постановили",
        "решили",
        "присутствовали",
        "выступили",
        "голосовали",
        # kk
        "алушы",
        "төлеуші",
        "жеткізуші",
        "жіберуші",
        "шот",
        "мекенжай",
        "мекенжайы",
        # en
        "invoice",
        "payee",
        "payer",
        "recipient",
        "supplier",
        "address",
    }
)
_NOT_NAMES = NOT_PERSON_TERMS | DOCUMENT_LABELS
# Names of identifiers, titles of a table's columns. Only in capitals: "Бин" and "Bin" are
# names.
IDENTIFIER_LABELS: frozenset[str] = frozenset(
    {"ИИН", "БИН", "ИИК", "ИНН", "КПП", "ОГРН", "ОГРНИП", "СНИЛС", "БИК", "ФИО"}
    | {"ЖСН", "БСН", "ЖСК", "IIN", "BIN", "IBAN"}
)
# An invoice's field: "Bill to:", "Ship to:", "Sold to:". "Bill" is a name, "Bill to:"
# is not.
_FIELD_AFTER = regex.compile(r"\s+(?:to|from)\s*:", regex.IGNORECASE)
_TERM_SEPARATORS = regex.compile(r"[\s,/]+")
# "№" as OCR often reads it on a scan: "Удостоверение личности Мо 012345678". Cyrillic
# only, and only right before the number: "Mo" in Latin letters is a name.
_MISREAD_NUMERO = "Мо"
_NUMBER_NEXT = regex.compile(r"[ \u00a0]+\d")


def is_plausible_person(text: str, start: int, end: int) -> bool:
    """Whether ``text[start:end]``, tagged PERSON by an NER model, can be a name."""
    span = text[start:end]
    if _NOT_IN_NAMES.search(span) or _DOT_IN_WORD.search(span) or _LAYOUT_GAP.search(span):
        return False
    words = [w for w in _TERM_SEPARATORS.split(span.strip()) if w]
    if not words:
        return False
    if len(words) == 1 and _FIELD_AFTER.match(text, end):
        return False
    if words == [_MISREAD_NUMERO] and _NUMBER_NEXT.match(text, end):
        return False
    if len(words) == 1 and _MONTH.fullmatch(words[0]):
        before, after = text[max(0, start - 4) : start], text[end : end + 8]
        if _NUMBER_BEFORE.search(before) or _NUMBER_AFTER.search(after):
            return False
    return not all(
        w in IDENTIFIER_LABELS or w.lower().replace("ё", "е") in _NOT_NAMES for w in words
    )
