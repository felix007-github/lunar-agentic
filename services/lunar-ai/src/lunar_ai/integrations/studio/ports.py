from typing import Protocol

from lunar_ai.schemas.studio.retrieval import Chunk, IndexRequest


class Embeddings(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorStore(Protocol):
    async def stage(
        self, storage_id: str, request: IndexRequest, vectors: list[list[float]]
    ) -> None: ...

    async def load(self, storage_id: str) -> list[Chunk]: ...

    async def search(self, storage_id: str, vector: list[float], limit: int) -> list[str]: ...
