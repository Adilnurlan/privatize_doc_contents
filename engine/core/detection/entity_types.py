"""Entity type identifiers.

Types are plain upper-case strings rather than an Enum so that custom recognizers can add
their own without changing the engine. The constants below are the built-in types.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import StringConstraints

__all__ = [
    "BUILTIN_ENTITY_TYPES",
    "EMAIL_ADDRESS",
    "IP_ADDRESS",
    "KZ_IIN",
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

BUILTIN_ENTITY_TYPES: Final = frozenset({PERSON, PHONE_NUMBER, EMAIL_ADDRESS, IP_ADDRESS, KZ_IIN})
