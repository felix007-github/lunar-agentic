import asyncio
import hashlib
import time
import uuid

from lunar_api.common.studio.errors import ServiceError
from lunar_api.common.studio.text import json_text, units
from lunar_api.schemas.studio.retrieval import IndexRequest


class UploadManager:
    """Ordered, idempotent staged uploads with bounded memory and progress events."""

    def __init__(self, retrieval, ttl=900):
        self.retrieval, self.ttl = retrieval, ttl
        self.sessions = {}

    def prune(self):
        now = time.monotonic()
        for key, session in list(self.sessions.items()):
            if session["updated"] < now - self.ttl and session["phase"] != "indexing":
                del self.sessions[key]

    def get(self, identity):
        self.prune()
        if identity not in self.sessions:
            raise ServiceError(
                404,
                "retrieval-upload-not-found",
                "The retrieval upload session is unavailable or expired.",
            )
        return self.sessions[identity]

    def start(self, request):
        if self.retrieval is None:
            raise ServiceError(503, "retrieval-unavailable", "Hybrid retrieval is not configured.")
        self.prune()
        if len(self.sessions) >= 32:
            raise ServiceError(429, "retrieval-upload-limit", "Too many staged retrieval uploads.")
        identity = "upload-" + str(uuid.uuid4())
        session = {
            "id": identity,
            "request": request,
            "phase": "receiving",
            "chunks": [],
            "ids": set(),
            "sequence": 0,
            "hashes": {},
            "updated": time.monotonic(),
            "task": None,
            "result": None,
            "error": None,
            "listeners": set(),
            "characters": 0,
        }
        self.sessions[identity] = session
        return self.snapshot(session)

    @staticmethod
    def snapshot(session):
        phase = session["phase"]
        count, total = len(session["chunks"]), session["request"]["totalChunks"]
        messages = {
            "receiving": f"Received {count} of {total} chunks.",
            "indexing": "Generating embeddings and writing the staged retrieval index.",
            "complete": "The retrieval index is ready.",
            "failed": session["error"] or "The retrieval index failed.",
        }
        return {
            "protocolVersion": "lunar-ai-retrieval/v1",
            "uploadId": session["id"],
            "phase": phase,
            "receivedChunks": count,
            "totalChunks": total,
            "message": messages[phase],
        }

    def emit(self, session):
        for queue in session["listeners"]:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(self.snapshot(session))

    def append(self, identity, request):
        session = self.get(identity)
        if session["phase"] != "receiving":
            raise self.conflict("The retrieval upload is no longer accepting chunks.")
        sequence = request["sequence"]
        digest = hashlib.sha256(json_text(request["chunks"]).encode()).hexdigest()
        if sequence < session["sequence"] and session["hashes"].get(sequence) == digest:
            return self.snapshot(session)
        if sequence != session["sequence"]:
            raise self.conflict("The retrieval upload sequence is invalid or already used.")
        ids = [chunk["chunkId"] for chunk in request["chunks"]]
        if len(set(ids)) != len(ids) or session["ids"].intersection(ids):
            raise self.conflict("Duplicate retrieval chunkId.")
        if len(session["chunks"]) + len(ids) > session["request"]["totalChunks"]:
            raise self.conflict("The upload contains more chunks than declared.")
        characters = sum(units(chunk["text"]) for chunk in request["chunks"])
        if session["characters"] + characters > 32_000_000:
            raise ServiceError(
                413,
                "retrieval-upload-too-large",
                "Staged retrieval content exceeds the upload limit.",
            )
        session["chunks"].extend(request["chunks"])
        session["ids"].update(ids)
        session["characters"] += characters
        session["hashes"][sequence] = digest
        session["sequence"] += 1
        session["updated"] = time.monotonic()
        self.emit(session)
        return self.snapshot(session)

    async def commit(self, identity):
        session = self.get(identity)
        if session["result"] is not None:
            return session["result"]
        if session["task"] is not None:
            return await asyncio.shield(session["task"])
        if (
            session["phase"] != "receiving"
            or len(session["chunks"]) != session["request"]["totalChunks"]
        ):
            raise self.conflict("The retrieval upload is incomplete or cannot be committed.")
        session["phase"] = "indexing"
        self.emit(session)

        async def index():
            try:
                request = {
                    key: value for key, value in session["request"].items() if key != "totalChunks"
                }
                request["chunks"] = session["chunks"]
                result = await self.retrieval.index(IndexRequest.model_validate(request))
                session["result"], session["phase"] = result, "complete"
                return result
            except BaseException as error:
                session["phase"] = "failed"
                session["error"] = (
                    error.message
                    if isinstance(error, ServiceError)
                    else "The retrieval index failed."
                )
                raise
            finally:
                session["updated"] = time.monotonic()
                self.emit(session)

        session["task"] = asyncio.create_task(index())
        # Retrieve exceptions even if the committing browser disconnects.
        session["task"].add_done_callback(
            lambda task: task.exception() if not task.cancelled() else None
        )
        return await asyncio.shield(session["task"])

    async def events(self, identity):
        session = self.get(identity)
        queue = asyncio.Queue(maxsize=1)
        session["listeners"].add(queue)
        queue.put_nowait(self.snapshot(session))
        try:
            while True:
                try:
                    snapshot = await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    yield None
                    continue
                yield snapshot
                if snapshot["phase"] in ("complete", "failed"):
                    break
        finally:
            session["listeners"].discard(queue)

    async def close(self):
        tasks = [s["task"] for s in self.sessions.values() if s["task"] and not s["task"].done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    def conflict(message):
        return ServiceError(409, "retrieval-upload-conflict", message)
