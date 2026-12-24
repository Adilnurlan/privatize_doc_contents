"""Sealing bytes with the storage key: AES-256-GCM, a fresh 96-bit nonce each time.

A sealed blob is ``MAGIC + nonce + ciphertext-and-tag``. The ``context`` (what the blob
is, its id) is authenticated with it, so a blob moved to another record, or a record
whose dates were changed, does not open.
"""

from __future__ import annotations

import hashlib
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

__all__ = ["MAGIC", "SealedError", "is_sealed", "key_id", "open_sealed", "seal"]

MAGIC = b"PESEAL1\n"
_NONCE = 12


class SealedError(ValueError):
    """The blob is not sealed, was sealed with another key, or was changed."""


def seal(key: bytes, data: bytes, context: bytes) -> bytes:
    nonce = secrets.token_bytes(_NONCE)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC + context)


def open_sealed(key: bytes, blob: bytes, context: bytes) -> bytes:
    if not is_sealed(blob) or len(blob) < len(MAGIC) + _NONCE + 16:
        raise SealedError("not a sealed blob")
    nonce = blob[len(MAGIC) : len(MAGIC) + _NONCE]
    try:
        return AESGCM(key).decrypt(nonce, blob[len(MAGIC) + _NONCE :], MAGIC + context)
    except InvalidTag:
        raise SealedError("sealed with another key, or changed") from None


def is_sealed(blob: bytes) -> bool:
    return blob.startswith(MAGIC)


def key_id(key: bytes) -> str:
    """Names the key without revealing it: which records an older key sealed."""
    return hashlib.sha256(b"privacy-engine key id\n" + key).hexdigest()[:16]
