from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic.alias_generators import to_camel

PROTOCOL = "lunar-ai-retrieval/v1"
MAX_SAFE_INTEGER = 2**53 - 1
TAG_NAME_LIMIT = 128


def wire_string(limit: int):
    def validate(value: str) -> str:
        # JS wire limits count UTF-16 code units, including two units for an emoji.
        try:
            value.encode("utf-8")
            length = len(value.encode("utf-16-le")) // 2
        except UnicodeError as exc:
            raise ValueError("String contains an invalid Unicode surrogate") from exc
        if length > limit:
            raise ValueError(f"String exceeds {limit} UTF-16 code units")
        return value

    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1), AfterValidator(validate)
    ]


BoundedId = wire_string(256)
TagName = wire_string(TAG_NAME_LIMIT)
ChunkText = wire_string(250000)
Instruction = wire_string(20000)


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, alias_generator=to_camel)


class DocumentVersion(WireModel):
    generation: int = Field(ge=0, le=MAX_SAFE_INTEGER)
    revision: int = Field(ge=0, le=MAX_SAFE_INTEGER)


class Chunk(WireModel):
    chunk_id: BoundedId
    tag_name: TagName
    text: ChunkText


class IndexIdentity(WireModel):
    protocol_version: Literal[PROTOCOL]
    conversation_id: BoundedId
    document_id: BoundedId
    base_version: DocumentVersion


class IndexRequest(IndexIdentity):
    chunks: list[Chunk] = Field(min_length=1, max_length=100000)

    @model_validator(mode="after")
    def unique_chunks(self) -> Self:
        if len({chunk.chunk_id for chunk in self.chunks}) != len(self.chunks):
            raise ValueError("chunkId must be unique inside one retrieval index")
        return self


class SearchRequest(IndexIdentity):
    instruction: Instruction
    limit: int = Field(default=30, ge=1, le=100)


class IndexResponse(WireModel):
    protocol_version: Literal[PROTOCOL]
    index_id: BoundedId
    base_version: DocumentVersion
    chunk_count: int = Field(ge=0)


class Hit(WireModel):
    chunk_id: BoundedId
    rank: int = Field(ge=1)
    score: float = Field(ge=0, allow_inf_nan=False)
    dense_rank: int | None = Field(default=None, ge=1)
    lexical_rank: int | None = Field(default=None, ge=1)


class SearchResponse(WireModel):
    protocol_version: Literal[PROTOCOL]
    index_id: BoundedId
    base_version: DocumentVersion
    hits: list[Hit] = Field(max_length=100)
