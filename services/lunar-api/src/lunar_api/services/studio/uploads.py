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
        self.expiry_timer = None

    def prune(self):
        now = time.monotonic()
        for key, session in list(self.sessions.items()):
            if session["updated"] + self.ttl <= now and session["phase"] != "indexing":
                self.expire(key)

    def schedule_expiry(self):
        if self.expiry_timer is not None:
            self.expiry_timer.cancel()
            self.expiry_timer = None
        deadline = min(
            (s["updated"] + self.ttl for s in self.sessions.values() if s["phase"] != "indexing"),
            default=None,
        )
        if deadline is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self.expiry_timer = loop.call_later(max(0, deadline - time.monotonic()), self.expire_idle)

    def expire_idle(self):
        self.prune()
        self.schedule_expiry()

    def expire(self, identity):
        session = self.sessions.pop(identity)
        self.release_content(session)
        self.notify(session, None)

    def get(self, identity):
        self.prune()
        if identity not in self.sessions:
            raise self.unavailable()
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
            "received": 0,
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
        self.schedule_expiry()
        return self.snapshot(session)

    @staticmethod
    def snapshot(session):
        phase = session["phase"]
        count, total = session["received"], session["request"]["totalChunks"]
        messages = {
            "receiving": f"Received {count} of {total} chunks.",
            "indexing": "Generating embeddings and writing the staged retrieval index.",
            "complete": "The retrieval index is ready.",
            "failed": session["error"][2] if session["error"] else "The retrieval index failed.",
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
        self.notify(session, self.snapshot(session))

    @staticmethod
    def notify(session, snapshot):
        for queue in session["listeners"]:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(snapshot)

    @staticmethod
    def release_content(session):
        for key in ("chunks", "ids", "hashes", "sequence", "characters"):
            session.pop(key, None)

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
        if session["received"] + len(ids) > session["request"]["totalChunks"]:
            raise self.conflict("The upload contains more chunks than declared.")
        characters = sum(units(chunk["text"]) for chunk in request["chunks"])
        if session["characters"] + characters > 32_000_000:
            raise ServiceError(
                413,
                "retrieval-upload-too-large",
                "Staged retrieval content exceeds the upload limit.",
            )
        session["chunks"].extend(request["chunks"])
        session["received"] += len(ids)
        session["ids"].update(ids)
        session["characters"] += characters
        session["hashes"][sequence] = digest
        session["sequence"] += 1
        session["updated"] = time.monotonic()
        self.schedule_expiry()
        self.emit(session)
        return self.snapshot(session)

    async def commit(self, identity):
        session = self.get(identity)
        if session["result"] is not None:
            return session["result"]
        if session["error"] is not None:
            raise ServiceError(*session["error"])
        if session["task"] is not None:
            return await asyncio.shield(session["task"])
        if (
            session["phase"] != "receiving"
            or session["received"] != session["request"]["totalChunks"]
        ):
            raise self.conflict("The retrieval upload is incomplete or cannot be committed.")
        session["phase"] = "indexing"
        self.schedule_expiry()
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
            except ServiceError as error:
                session["error"] = error.status, error.code, error.message
                raise
            except asyncio.CancelledError:
                session["error"] = 499, "request-cancelled", "The retrieval index was cancelled."
                raise
            except Exception as error:
                session["error"] = (500, "retrieval-index-failed", "The retrieval index failed.")
                raise ServiceError(*session["error"]) from error
            finally:
                if session["phase"] == "indexing":
                    session["phase"] = "failed"
                session["task"] = None
                self.release_content(session)
                session["updated"] = time.monotonic()
                self.schedule_expiry()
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
                if snapshot is None:
                    raise self.unavailable()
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
        for identity in tuple(self.sessions):
            self.expire(identity)
        self.schedule_expiry()

    @staticmethod
    def unavailable():
        return ServiceError(
            404,
            "retrieval-upload-not-found",
            "The retrieval upload session is unavailable or expired.",
        )

    @staticmethod
    def conflict(message):
        return ServiceError(409, "retrieval-upload-conflict", message)
