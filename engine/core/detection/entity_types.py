"""Entity type identifiers.

Types are plain upper-case strings rather than an Enum so that custom recognizers can add
their own without changing the engine. The constants below are the built-in types.

``BUILTIN_ENTITY_TYPES`` is everything the engine can detect; ``DEFAULT_ENTITY_TYPES`` is
what it looks for unless told otherwise. A bank's BIC identifies the bank, not a person,
and is printed on every invoice, so it is detected only when asked for.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import StringConstraints

__all__ = [
    "ADDRESS",
    "BIC",
    "BUILTIN_ENTITY_TYPES",
    "DATE_OF_BIRTH",
    "DEFAULT_ENTITY_TYPES",
    "EMAIL_ADDRESS",
    "IP_ADDRESS",
    "KZ_BIN",
    "KZ_IBAN",
    "KZ_IIN",
    "MODEL_ORGANIZATION",
    "ORGANIZATION",
    "PAYMENT_CARD",
    "PERSON",
    "PHONE_NUMBER",
    "EntityType",
]

EntityType = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]

PERSON: Final = "PERSON"
PHONE_NUMBER: Final = "PHONE_NUMBER"
EMAIL_ADDRESS: Final = "EMAIL_ADDRESS"
IP_ADDRESS: Final = "IP_ADDRESS"
KZ_IIN: Final = "KZ_IIN"
KZ_BIN: Final = "KZ_BIN"
KZ_IBAN: Final = "KZ_IBAN"
PAYMENT_CARD: Final = "PAYMENT_CARD"
BIC: Final = "BIC"
DATE_OF_BIRTH: Final = "DATE_OF_BIRTH"
ADDRESS: Final = "ADDRESS"
ORGANIZATION: Final = "ORGANIZATION"
# Inside the analyzer only: an organization a language model found. It becomes an
# ORGANIZATION suggestion; a type of its own keeps Presidio from merging it with an
# organization a rule found at the same place.
MODEL_ORGANIZATION: Final = "MODEL_ORGANIZATION"

BUILTIN_ENTITY_TYPES: Final = frozenset(
    {
        PERSON,
        PHONE_NUMBER,
        EMAIL_ADDRESS,
        IP_ADDRESS,
        KZ_IIN,
        KZ_BIN,
        KZ_IBAN,
        PAYMENT_CARD,
        BIC,
        DATE_OF_BIRTH,
        ADDRESS,
        ORGANIZATION,
    }
)
DEFAULT_ENTITY_TYPES: Final = BUILTIN_ENTITY_TYPES - {BIC}
