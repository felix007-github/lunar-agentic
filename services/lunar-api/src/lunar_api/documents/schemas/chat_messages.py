"""Persisted display messages; never executable editor proposals."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

ChatMessageStatus = Literal[
    "complete", "error", "stopped", "pending", "accepted", "rejected", "obsolete"
]


class ChatMessageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=200_000)
    status: ChatMessageStatus = "complete"
    metadata_json: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("metadata_json")
    @classmethod
    def bound_metadata(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(value, ensure_ascii=False)) > 100_000:
            raise ValueError("Message metadata exceeds 100000 characters")
        return value


class ChatMessage(ChatMessageWrite):
    id: str
    review_case_id: str
    sequence: int
    created_at: str


class ChatMessageList(BaseModel):
    items: list[ChatMessage]
    has_more: bool
