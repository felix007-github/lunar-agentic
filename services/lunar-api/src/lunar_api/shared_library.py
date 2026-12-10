"""Authenticated shared reads over registered owners' existing document libraries."""

from __future__ import annotations

import re
import threading
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass

from .common.errors import ServiceError
from .documents.storage import Store
from .library import LibraryService
from .storage.database import PostgresDatabase
from .storage.library_ids import LibraryIdStore
from .tenancy import user_settings

_OWNER = re.compile(r"[0-9a-f]{32}\Z")


def _not_found():
    return ServiceError(404, "资料不存在。")


@dataclass(frozen=True)
class _OwnerLibrary:
    prefix: str
    library: LibraryService
    owned_database: PostgresDatabase | None


class SharedLibraryCatalog:
    """Own only document pools; private business apps and their tasks never start here."""

    def __init__(self, settings, base_database, tools_client=None):
        self.settings = settings
        self.database = base_database
        self.tools = tools_client
        self.ids = LibraryIdStore(base_database)
        self._libraries: dict[str, _OwnerLibrary] = {}
        self._lock = threading.RLock()
        self._closed = False

    def _require_open(self):
        with self._lock:
            if self._closed:
                raise ServiceError(503, "共享资料目录已关闭。")

    def for_user(self, user, local_library):
        with self._lock:
            self._require_open()
            scoped = user_settings(self.settings, self.database, user)
            if local_library.database.schema_prefix != scoped.database_schema_prefix:
                raise ValueError("The local library does not belong to the authenticated user.")
            return SharedLibraryView(self, dict(user), local_library)

    def _owners(self, identifier=None):
        with self._lock:
            self._require_open()
            with closing(self.database.existing_connection("auth", mapping_rows=True)) as db:
                statement = "SELECT id,storage_prefix FROM users"
                rows = (
                    db.execute(statement + " ORDER BY id").fetchall()
                    if identifier is None
                    else db.execute(statement + " WHERE id=?", (identifier,)).fetchall()
                )
            return [dict(row) for row in rows]

    def _library_for(self, owner):
        """Resolve paths and namespaces exclusively from the server's account registry."""
        with self._lock:
            self._require_open()
            owner_id, prefix = owner["id"], owner["storage_prefix"]
            scoped = user_settings(
                self.settings, self.database, {"id": owner_id, "storagePrefix": prefix}
            )
            cached = self._libraries.get(owner_id)
            if cached is not None:
                if cached.prefix != prefix:
                    raise ServiceError(503, "资料存储身份已变化，请重启服务后重试。")
                return cached.library
            # Checking through an existing root schema creates neither an empty
            # user's documents schema nor a pool for every registered account.
            with closing(self.database.existing_connection("auth")) as db:
                exists = db.execute(
                    "SELECT to_regclass(?)", (prefix + "_documents.files",)
                ).fetchone()[0]
            if exists is None:
                return None
            owned = None
            database = self.database
            if prefix != self.database.schema_prefix:
                owned = database = PostgresDatabase(self.database.dsn, prefix, max_size=2)
            try:
                database.validate_file_root(scoped.paths["documents"])
                documents = Store(scoped.paths["documents"], database=database)
                library = LibraryService(documents, self.tools)
            except BaseException:
                if owned is not None:
                    owned.close()
                raise
            self._libraries[owner_id] = _OwnerLibrary(prefix, library, owned)
            return library

    def _owner_library(self, owner_id):
        if not isinstance(owner_id, str) or not _OWNER.fullmatch(owner_id):
            raise _not_found()
        owners = self._owners(owner_id)
        if not owners:
            raise _not_found()
        library = self._library_for(owners[0])
        if library is None:
            raise _not_found()
        return library

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            owned = [
                value.owned_database
                for value in self._libraries.values()
                if value.owned_database is not None
            ]
            self._libraries.clear()
        for database in owned:
            database.close()


class SharedLibraryView:
    """A fresh request's actor permissions over shared reads and owner-scoped writes."""

    def __init__(self, catalog, user, local_library):
        self.catalog = catalog
        self.user = user
        self.local = local_library
        self.owner_id = user["id"]

    def _manage(self, owner_id):
        return owner_id == self.owner_id or self.user.get("role") == "admin"

    def _publish_items(self, entries):
        entries = list(entries)
        local_ids = defaultdict(set)
        for owner_id, item in entries:
            local_ids[owner_id].add(item["id"])
            local_ids[owner_id].update(file["id"] for file in item.get("files", []))
        identifiers = {
            owner_id: self.catalog.ids.ids_for(owner_id, ids) for owner_id, ids in local_ids.items()
        }
        return [self._decorate(item, owner_id, identifiers[owner_id]) for owner_id, item in entries]

    def _publish(self, owner_id, item):
        return self._publish_items([(owner_id, item)])[0]

    def _decorate(self, item, owner_id, identifiers):
        result = {
            key: value
            for key, value in item.items()
            if key not in {"source", "sourceId", "reviewCaseId", "files"}
        }
        local_id = item["id"]
        own = owner_id == self.owner_id
        manage = self._manage(owner_id)
        is_file = local_id.startswith("file:")
        linked_file = is_file and bool(item.get("reviewCaseId"))
        editable_html = item["contentType"] in ("text/html", "application/vnd.lunar.review")
        result.update(
            id=identifiers[local_id],
            canRename=manage and not linked_file,
            canDelete=bool(item["canDelete"]) and manage,
            canDeleteReview=manage and local_id.startswith("review:"),
            canEdit=manage and editable_html,
            canOpenPrivateWorkspace=own and editable_html,
            requiresReview=manage and editable_html and is_file,
        )
        if item["source"] == "reference":
            result["sourceId"] = item["sourceId"]
        if "files" in item:
            result["files"] = [
                {
                    "id": identifiers[file["id"]],
                    "filename": file["filename"],
                    "contentType": file["contentType"],
                    "size": file["size"],
                }
                for file in item["files"]
            ]
        return result

    def _route(self, identifier):
        self.catalog._require_open()
        target = self.catalog.ids.resolve(identifier)
        if target is None:
            raise _not_found()
        owner_id, local_id = target
        library = self.local if owner_id == self.owner_id else self.catalog._owner_library(owner_id)
        return owner_id, local_id, library

    def list(self, *, item_id: str = "", **params):
        self.catalog._require_open()
        items = []
        if identifier := item_id.strip():
            item = self._list_item(identifier)
            if item is not None:
                items.append(item)
        else:
            for owner in self.catalog._owners():
                owner_id = owner["id"]
                library = (
                    self.local if owner_id == self.owner_id else self.catalog._library_for(owner)
                )
                if library is not None:
                    items.extend(
                        {**item, "ownerId": owner_id}
                        for item in library.list(size=2**31 - 1, include_uploader_names=False)[
                            "items"
                        ]
                    )
        result = LibraryService.project(items, include_uploader_names=not identifier, **params)
        result["items"] = self._publish_items(
            (item.pop("ownerId"), item) for item in result["items"]
        )
        return result

    def _list_item(self, identifier):
        try:
            owner_id, local_id, library = self._route(identifier)
        except ServiceError as exc:
            if exc.status != 404:
                raise
            return None
        item = library.list_item(local_id)
        return {**item, "ownerId": owner_id} if item is not None else None

    def detail(self, identifier):
        owner_id, local_id, library = self._route(identifier)
        detail = library.detail(local_id)
        item = self._publish(owner_id, detail["item"])
        if item["canOpenPrivateWorkspace"] and (case_id := detail["item"].get("reviewCaseId")):
            item["reviewCaseId"] = case_id
        return {**detail, "item": item}

    def _html_editor(self, identifier):
        owner_id, local_id, library = self._route(identifier)
        if not self._manage(owner_id):
            raise ServiceError(403, "仅资料所有者或管理员可以编辑此 HTML。")
        return owner_id, local_id, library

    def open_html_review(self, identifier):
        owner_id, local_id, library = self._html_editor(identifier)
        result = library.open_html_review(local_id)
        local_review_id = result["itemId"]
        return {"itemId": self.catalog.ids.ids_for(owner_id, [local_review_id])[local_review_id]}

    def update_review_html(self, identifier, html):
        owner_id, local_id, library = self._html_editor(identifier)
        return self._publish(owner_id, library.update_review_html(local_id, html))

    def resolve(self, identifier, *, for_download=False):
        owner_id, local_id, library = self._route(identifier)
        item, content = library.resolve(local_id, for_download=for_download)
        return self._publish(owner_id, item), content

    def _writable(self, identifier):
        owner_id, local_id, library = self._route(identifier)
        library.detail(local_id)
        if not self._manage(owner_id):
            raise ServiceError(403, "仅资料所有者或管理员可以管理此资料。")
        return owner_id, local_id, library

    def rename(self, identifier, title):
        owner_id, local_id, library = self._writable(identifier)
        return self._publish(owner_id, library.rename(local_id, title))

    def delete(self, identifier):
        _owner_id, local_id, library = self._writable(identifier)
        library.delete(local_id)

    def delete_review(self, identifier):
        _owner_id, local_id, library = self._writable(identifier)
        if not local_id.startswith("review:"):
            raise _not_found()
        library.delete_review(local_id.split(":", 1)[1])

    def upload(self, uploads, document_type, *, uploader=None):
        self.catalog._require_open()
        result = self.local.upload(uploads, document_type, uploader=self.user)
        return {
            "skipped": result["skipped"],
            "items": self._publish_items((self.owner_id, item) for item in result["items"]),
        }

    async def import_existing(self):
        self.catalog._require_open()
        return await self.local.import_existing()
