"""Stable identity shared by risk detection, dispositions, and reminders."""

from hashlib import sha256


def evidence_id(kind: str, block_id: str, quote: str) -> str:
    key = "\0".join((kind, block_id, quote))
    return sha256(key.encode()).hexdigest()[:32]
