"""Bounded Argon2id work; plaintext passwords never leave the current operation."""

from functools import lru_cache
from threading import BoundedSemaphore

from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError

_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID)
_WORK = BoundedSemaphore(2)


def hash_password(password: str) -> str:
    with _WORK:
        return _HASHER.hash(password)


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    # This hash belongs to no account and is only used to equalize failed logins.
    return hash_password("Lunar account lookup timing equalizer")


def verify_password(encoded: str, password: str) -> bool:
    try:
        parameters = extract_parameters(encoded)
        if (
            parameters.type != Type.ID
            or not 1 <= parameters.time_cost <= 10
            or not 19456 <= parameters.memory_cost <= 65536
            or not 1 <= parameters.parallelism <= 4
            or not 16 <= parameters.hash_len <= 64
        ):
            return False
        with _WORK:
            return _HASHER.verify(encoded, password)
    except (InvalidHashError, VerificationError, ValueError, TypeError):
        return False
