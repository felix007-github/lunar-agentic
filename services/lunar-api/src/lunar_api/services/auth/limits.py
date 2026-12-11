"""Small process-local limits for the single-instance authentication service."""

import hashlib
import threading
from time import monotonic

from lunar_api.common.errors import ServiceError


class AttemptLimits:
    def __init__(self, *, clock=monotonic):
        self._clock = clock
        self._entries = {}
        self._lock = threading.Lock()

    def consume(self, operation: str, client: str, username: str = "") -> None:
        now = self._clock()
        limits = [(operation + ":client", client, 30, 300)]
        if username:
            limits.append((operation + ":username", username, 10, 300))
        with self._lock:
            self._entries = {key: value for key, value in self._entries.items() if value[1] > now}
            keys = []
            for kind, identity, maximum, window in limits:
                digest = hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()
                key = (kind, digest)
                count, expires = self._entries.get(key, (0, now + window))
                if count >= maximum:
                    raise ServiceError(429, "操作过于频繁，请稍后重试。")
                keys.append((key, count + 1, expires))
            # Prevent unbounded attacker-controlled usernames in a long-lived process.
            if len(self._entries) >= 4096:
                raise ServiceError(429, "操作过于频繁，请稍后重试。")
            for key, count, expires in keys:
                self._entries[key] = (count, expires)
