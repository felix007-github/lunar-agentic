"""Immutable text snapshots exchanged between document readers and their consumers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentBlock:
    id: str
    text: str
    heading: bool


@dataclass(frozen=True)
class DocumentContent:
    id: str
    filename: str
    revision: int | str
    blocks: tuple[DocumentBlock, ...]
