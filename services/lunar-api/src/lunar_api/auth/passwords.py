"""Password validation and bounded Argon2id work."""

from functools import lru_cache
from threading import BoundedSemaphore

from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError

from lunar_api.common.errors import ServiceError

LOGIN_ERROR = "账号或密码错误。"
_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID)
_WORK = BoundedSemaphore(2)


def validate_password(value, *, creating=True):
    minimum = 10 if creating else 1
    if not isinstance(value, str) or not minimum <= len(value) <= 128 or "\x00" in value:
        raise ServiceError(400, "密码需为 10—128 个字符。" if creating else LOGIN_ERROR)
    try:
        if len(value.encode("utf-8")) > 512:
            raise ValueError
    except (UnicodeEncodeError, ValueError):
        raise ServiceError(400, "密码包含不支持的字符。") from None
    return value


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
