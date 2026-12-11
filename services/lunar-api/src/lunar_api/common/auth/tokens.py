"""Validation and hashing for opaque session tokens."""

import hashlib
import re

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def session_token_digest(token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()
