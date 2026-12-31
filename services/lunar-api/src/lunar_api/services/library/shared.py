"""Authenticated shared reads over registered owners' existing document libraries."""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict, defaultdict
from contextlib import closing
from dataclasses import dataclass

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.risk_resolutions import RiskResolutionRepository
from lunar_api.repositories.documents.store import Store
from lunar_api.repositories.library.contract_index import ContractIndex
from lunar_api.repositories.library.ids import LibraryIdStore
from lunar_api.repositories.library.listing import ListingQuery
from lunar_api.runtime.tenancy import user_settings
from lunar_api.services.auth.users import can_edit_documents
from lunar_api.services.library.service import LibraryService
from lunar_api.services.risks.scanner import RULES_VERSION, RiskScanner
from lunar_api.storage.database import PostgresDatabase
from lunar_api.storage.migrations import apply_migrations
from lunar_api.storage.risk_reminders import RiskReminderEvents

_OWNER = re.compile(r"[0-9a-f]{32}\Z")
_OWNER_CACHE_SECONDS = 30.0
_ITEMS_CACHE_SECONDS = 10.0
_MAX_OWNER_LIBRARIES = 64
_MAX_ITEMS_ENTRIES = 64
_OWNER_OPEN_STRIPES = 4


def _not_found():
    return ServiceError(404, "资料不存在。")


@dataclass(frozen=True)
class _OwnerLibrary:
    prefix: str
    library: LibraryService
    owned_database: PostgresDatabase | None


class SharedLibraryCatalog:
    """Own only document pools; private business apps and their tasks never start here."""

    def __init__(self, settings, base_database):
        self.settings = settings
        self.database = base_database
        self.ids = LibraryIdStore(base_database)
        self.contract_index = ContractIndex(self)
        self.risk_scanner = RiskScanner(self)
        self.risk_reminders = RiskReminderEvents(base_database)
        self.preindex = None
        self._libraries: OrderedDict[str, _OwnerLibrary] = OrderedDict()
        self._owners_cache: tuple[float, list[dict]] | None = None
        self._items_cache: OrderedDict[str, tuple[int, float, list[dict]]] = OrderedDict()
        self._source_generation = 0
        self._lock = threading.RLock()
        self._owner_open_locks = tuple(threading.Lock() for _ in range(_OWNER_OPEN_STRIPES))
        self._closed = False

    def _require_open(self):
        with self._lock:
            if self._closed:
                raise ServiceError(503, "共享资料目录已关闭。")

    def search_contracts(
        self, counterparty: str, company: str, *, question: str = ""
    ) -> list[dict]:
        self._require_open()
        return self.contract_index.search(counterparty, company, question=question)

    def search_related(self, term: str) -> dict:
        self._require_open()
        return self.contract_index.search_related(term)

    def retrieval_snapshot(
        self,
        question: str = "",
        *,
        search_terms=(),
        require_explicit_contract=False,
        item_id=None,
    ) -> dict:
        self._require_open()
        return self.contract_index.snapshot(
            question,
            search_terms=search_terms,
            require_explicit_contract=require_explicit_contract,
            item_id=item_id,
        )

    def validate_retrieval_snapshot(self, documents) -> None:
        self._require_open()
        self.contract_index.validate_snapshot(documents)

    def for_user(self, user, local_library):
        with self._lock:
            self._require_open()
            scoped = user_settings(self.settings, self.database, user)
            if local_library.database.schema_prefix != scoped.database_schema_prefix:
                raise ValueError("The local library does not belong to the authenticated user.")
            return SharedLibraryView(self, dict(user), local_library)

    def migrate_existing_documents(self):
        """Upgrade registered document schemas at startup, before shared reads."""
        with closing(self.database.existing_connection("auth", mapping_rows=True)) as db:
            owners = db.execute("SELECT id,storage_prefix FROM users ORDER BY id").fetchall()
        for owner in owners:
            scoped = user_settings(
                self.settings,
                self.database,
                {"id": owner["id"], "storagePrefix": owner["storage_prefix"]},
            )
            prefix = scoped.database_schema_prefix
            with closing(self.database.existing_connection("auth")) as db:
                exists = db.execute(
                    "SELECT to_regclass(?)", (prefix + "_documents.files",)
                ).fetchone()[0]
            if exists is None:
                self.ids.rekey_html_aliases(owner["id"], {})
                continue
            owned = prefix != self.database.schema_prefix
            database = (
                PostgresDatabase(self.database.dsn, prefix, max_size=1) if owned else self.database
            )
            try:
                database.validate_file_root(scoped.paths["documents"])
                apply_migrations(database, "documents")
                documents = Store(scoped.paths["documents"], database=database, initialize=False)
                self._migrate_file_links(owner["id"], documents)
            finally:
                if owned:
                    database.close()

    def _migrate_file_links(self, owner_id, documents):
        published = self.ids.unmigrated_file_ids(owner_id)
        if published is None:
            return
        if not published:
            self.ids.rekey_html_aliases(owner_id, {})
            return
        aliases = documents.legacy_html_aliases()
        unmapped = published - aliases.keys()
        if unmapped:
            for file in documents.list_files():
                file_id = file["id"]
                if file["file_type"] == "text/html" and file_id in unmapped:
                    if document := documents.ensure_legacy_html_document(file_id):
                        aliases[file_id] = document["id"]
        self.ids.rekey_html_aliases(
            owner_id, {key: aliases[key] for key in published & aliases.keys()}
        )

    def _owners(self, identifier=None):
        with self._lock:
            self._require_open()
            now = time.monotonic()
            if identifier is None and self._owners_cache is not None:
                cached_at, rows = self._owners_cache
                if now - cached_at < _OWNER_CACHE_SECONDS:
                    return list(rows)
            with closing(self.database.existing_connection("auth", mapping_rows=True)) as db:
                statement = "SELECT id,storage_prefix FROM users"
                rows = (
                    db.execute(statement + " ORDER BY id").fetchall()
                    if identifier is None
                    else db.execute(statement + " WHERE id=?", (identifier,)).fetchall()
                )
            owners = [dict(row) for row in rows]
            if identifier is None:
                # A startup scan can precede the first registration. There may
                # be no upload notification before the first catalog read.
                self._owners_cache = (now, owners) if owners else None
            return list(owners)

    def _library_for(self, owner, *, published_only=False):
        """Resolve paths and namespaces exclusively from the server's account registry."""
        owner_id, prefix = owner["id"], owner["storage_prefix"]
        scoped = user_settings(
            self.settings, self.database, {"id": owner_id, "storagePrefix": prefix}
        )
        cached = self.cached_library(owner_id, prefix)
        if cached is not None:
            return cached

        # Bound concurrent cold opens and serialize opens for the same owner.
        # A pool checkout must never hold the shared catalog cache lock.
        with self._owner_open_locks[hash(owner_id) % len(self._owner_open_locks)]:
            cached = self.cached_library(owner_id, prefix)
            if cached is not None:
                return cached

            opened = self._open_library(scoped, published_only=published_only)
            evicted = None
            try:
                with self._lock:
                    self._require_open()
                    if opened is None:
                        return None
                    self._libraries[owner_id] = opened
                    if len(self._libraries) > _MAX_OWNER_LIBRARIES:
                        _, evicted = self._libraries.popitem(last=False)
            except BaseException:
                if opened is not None and opened.owned_database is not None:
                    opened.owned_database.close()
                raise
            if evicted is not None and evicted.owned_database is not None:
                evicted.owned_database.close()
            self._require_open()
            return opened.library

    def cached_library(self, owner_id, prefix):
        """Only reuse an already opened store for a candidate's routing hint."""
        with self._lock:
            self._require_open()
            cached = self._libraries.get(owner_id)
            if cached is None:
                return None
            if cached.prefix != prefix:
                raise ServiceError(503, "资料存储身份已变化，请重启服务后重试。")
            self._libraries.move_to_end(owner_id)
            return cached.library

    def _open_library(self, scoped, *, published_only):
        prefix, directory = scoped.database_schema_prefix, scoped.paths["documents"]
        # Checking through the root registry pool avoids creating a schema or
        # pool for an account without document storage.
        if not self.database.has_owner_documents(prefix, directory, published_only=published_only):
            return None
        owned = None
        database = self.database
        if prefix != database.schema_prefix:
            owned = database = PostgresDatabase(database.dsn, prefix, max_size=2)
        try:
            database.validate_file_root(directory)
            documents = Store(directory, database=database, initialize=False)
            return _OwnerLibrary(prefix, LibraryService(documents, initialize=False), owned)
        except BaseException:
            if owned is not None:
                owned.close()
            raise

    def _items_for(self, owner, library):
        owner_id = owner["id"]
        generation = library.database.write_generation
        with self._lock:
            self._require_open()
            cached = self._items_cache.get(owner_id)
            if (
                cached is not None
                and cached[0] == generation
                and time.monotonic() - cached[1] < _ITEMS_CACHE_SECONDS
            ):
                self._items_cache.move_to_end(owner_id)
                return list(cached[2])
        items = library.list(size=2**31 - 1, include_uploader_names=False)["items"]
        with self._lock:
            self._require_open()
            # A write during the scan invalidates this snapshot immediately.
            self._items_cache[owner_id] = (generation, time.monotonic(), items)
            self._items_cache.move_to_end(owner_id)
            while len(self._items_cache) > _MAX_ITEMS_ENTRIES:
                self._items_cache.popitem(last=False)
        return list(items)

    @property
    def source_generation(self):
        with self._lock:
            return self._source_generation

    def invalidate(self, owner_id=None):
        with self._lock:
            if self._closed:
                return
            self._source_generation += 1
            if owner_id is None:
                self._items_cache.clear()
                self._owners_cache = None
            else:
                self._items_cache.pop(owner_id, None)
                # Startup discovery may have cached the registry before this owner joined.
                if self._owners_cache is not None and not any(
                    owner["id"] == owner_id for owner in self._owners_cache[1]
                ):
                    self._owners_cache = None

    def record_change(self, owner_id, local_ids):
        self.invalidate(owner_id)
        self.risk_scanner.schedule(owner_id, local_ids)
        if self.preindex is not None:
            self.preindex.schedule(owner_id, local_ids)

    def preindex_items(self, owner_id):
        owners = self._owners(owner_id)
        library = self._library_for(owners[0]) if owners else None
        return (
            [item["id"] for item in self._items_for(owners[0], library)]
            if library is not None
            else []
        )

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

    def resolve_identity(self, identifier):
        target = self.ids.resolve(identifier)
        if target is None:
            return None
        owner_id, local_id = target
        if local_id.startswith(("file:", "review:")):
            try:
                local_id = self._owner_library(owner_id).canonical_identifier(local_id)
            except ServiceError as exc:
                if exc.status != 404:
                    raise
                return None
        return owner_id, local_id

    def risk_resolutions(self, owner_id):
        return RiskResolutionRepository(
            self._owner_library(owner_id).database, platform_prefix=self.database.schema_prefix
        )

    def risk_assignees(self, identifier: str | None = None) -> list[dict]:
        """Only expose the public identity needed to select an active document editor."""
        query = """
            SELECT id, username, display_name AS "displayName"
            FROM users
            WHERE NOT disabled AND (role='admin' OR document_permission='edit')
        """
        with closing(self.database.existing_connection("auth", mapping_rows=True)) as db:
            if identifier is not None:
                rows = db.execute(query + " AND id=?", (identifier,))
            else:
                rows = db.execute(query + " ORDER BY display_name, username")
            return [dict(row) for row in rows]

    def risk_assignee_issues(self, identifiers) -> dict[str, str]:
        """Check live account permissions without exposing the account directory."""
        requested = set(identifiers)
        if not requested:
            return {}
        issues = dict.fromkeys(requested, "unavailable")
        with closing(self.database.existing_connection("auth")) as db:
            for identifier, disabled, role, permission in db.execute(
                "SELECT id, disabled, role, document_permission FROM users WHERE id=ANY(?::text[])",
                (list(requested),),
            ):
                if disabled:
                    issues[identifier] = "disabled"
                elif can_edit_documents({"role": role, "documentPermission": permission}):
                    del issues[identifier]
                else:
                    issues[identifier] = "read_only"
        return issues

    def expiry_reminders(self, assignee_id, through, *, include_reassignments):
        count = 0
        assigned = []
        for owner in self._owners():
            library = self._library_for(owner, published_only=True)
            if library is not None:
                repository = RiskResolutionRepository(library.database)
                count += repository.expiry_reminder_count(
                    assignee_id, through, rules_version=RULES_VERSION
                )
                if include_reassignments:
                    assigned.extend(
                        repository.pending_expiry_assignees(rules_version=RULES_VERSION)
                    )
        issues = self.risk_assignee_issues(assigned)
        return count, sum(identifier in issues for identifier in assigned)

    def risk_actor_names(self, actor_ids):
        if not actor_ids:
            return {}
        with closing(self.database.existing_connection("auth")) as db:
            return dict(
                db.execute(
                    "SELECT id, display_name FROM users WHERE id = ANY(?::text[])",
                    (list(actor_ids),),
                )
            )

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
            self._items_cache.clear()
            self._owners_cache = None
        # Openers stop at the closed check and dispose of any unpublished pool.
        for lock in self._owner_open_locks:
            with lock:
                pass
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
            if key not in {"source", "sourceId", "htmlDocumentId", "htmlFileId"}
        }
        local_id = item["id"]
        own = owner_id == self.owner_id
        manage = self._manage(owner_id)
        html_document = local_id.startswith("html:")
        result.update(
            id=identifiers[local_id],
            canRename=manage,
            canDelete=bool(item["canDelete"]) and manage,
            canEdit=html_document and can_edit_documents(self.user),
            canOpenPrivateWorkspace=own and html_document,
        )
        if item["source"] == "reference":
            result["sourceId"] = item["sourceId"]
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
        if identifier := item_id.strip():
            result = self.local.exact_listing(
                self._list_item(identifier), ListingQuery(include_uploader_names=False, **params)
            )
        else:
            schemas = []
            for owner in self.catalog._owners():
                owner_id = owner["id"]
                library = (
                    self.local if owner_id == self.owner_id else self.catalog._library_for(owner)
                )
                if library is not None:
                    schemas.append((owner_id, library.database.schema_name("documents")))
            result = self.local.list_catalog(schemas, ListingQuery(**params))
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

    def index_statuses(self, identifiers):
        preindex = self.catalog.preindex
        if preindex is None:
            return {}
        by_owner = defaultdict(list)
        for identifier, (owner_id, local_id) in self.catalog.ids.resolve_many(identifiers).items():
            by_owner[owner_id].append((identifier, local_id))

        versions, keys, result = {}, {}, {}
        for owner_id, entries in by_owner.items():
            try:
                library = (
                    self.local
                    if owner_id == self.owner_id
                    else self.catalog._owner_library(owner_id)
                )
            except ServiceError as error:
                if error.status != 404:
                    raise
                continue
            for identifier, local_id in entries:
                item = library.list_item(local_id, published_only=True)
                if item is not None:
                    key = owner_id, item["id"]
                    keys[identifier] = key
                    versions[key] = self.catalog.contract_index.preindex_revision(item)
                elif library.list_item(local_id) is not None:
                    result[identifier] = "unpublished"
        statuses = preindex.statuses(versions)
        result.update(
            {identifier: statuses[key] for identifier, key in keys.items() if key in statuses}
        )
        return result

    def retry_index(self, identifier):
        owner_id, local_id, library = self._writable(identifier, require_content=False)
        item = library.list_item(local_id, published_only=True)
        if item is None:
            raise _not_found()
        preindex = self.catalog.preindex
        if preindex is None:
            raise ServiceError(503, "索引服务暂不可用。")
        revision = self.catalog.contract_index.preindex_revision(item)
        if not preindex.retry_failed(owner_id, item["id"], revision):
            raise ServiceError(409, "资料索引状态已变化，请刷新后重试。")

    def require_published_item(self, identifier):
        _, local_id, library = self._route(identifier)
        if library.list_item(local_id, published_only=True) is None:
            raise ServiceError(404, "选中的资料已不存在或尚未同步至 Data Bank。")

    def detail(self, identifier, *, for_answer=False):
        owner_id, local_id, library = self._route(identifier)
        detail = library.detail(local_id)
        item = self._publish(owner_id, detail["item"])
        if for_answer:
            item["revision"] = self.catalog.contract_index.preindex_revision(detail["item"])
        if item["canOpenPrivateWorkspace"]:
            item["htmlDocumentId"] = detail["item"]["htmlDocumentId"]
        return {**detail, "item": item}

    def _html_editor(self, identifier):
        owner_id, local_id, library = self._route(identifier)
        if not can_edit_documents(self.user):
            raise ServiceError(403, "您的账号暂无文档修改权限。")
        return owner_id, local_id, library

    def html_edit_watch(self, identifier):
        _, local_id, library = self._route(identifier)
        return library.html_edit_watch(local_id)

    def edit_lease(self, identifier, *, actor, lease_id, acquire, renew_only=False):
        resolver = self._html_editor if acquire else self._route
        _, local_id, library = resolver(identifier)
        return library.edit_lease(
            local_id, actor=self.user, lease_id=lease_id, acquire=acquire, renew_only=renew_only
        )

    def release_edit_lease(self, identifier, *, actor, lease_id):
        _, local_id, library = self._route(identifier)
        library.release_edit_lease(local_id, actor=self.user, lease_id=lease_id)

    def update_html(self, identifier, html, *, expected_version, lease_id=None, actor_id=None):
        owner_id, local_id, library = self._html_editor(identifier)
        result = library.update_html(
            local_id,
            html,
            expected_version=expected_version,
            lease_id=lease_id,
            actor_id=self.owner_id,
            modifier_username=self.user.get("username"),
        )
        item = self._publish(owner_id, result["item"])
        self.catalog.record_change(owner_id, [local_id])
        return {**result, "item": item}

    def resolve(self, identifier, *, for_download=False):
        owner_id, local_id, library = self._route(identifier)
        item, content = library.resolve(local_id, for_download=for_download)
        return self._publish(owner_id, item), content

    def _writable(self, identifier, *, require_content=True):
        owner_id, local_id, library = self._route(identifier)
        can_manage = self._manage(owner_id)
        if require_content or not can_manage:
            library.detail(local_id)
        if not can_manage:
            raise ServiceError(403, "仅资料所有者或管理员可以管理此资料。")
        return owner_id, local_id, library

    def rename(self, identifier, title):
        owner_id, local_id, library = self._writable(identifier)
        renamed = library.rename(local_id, title, modifier_username=self.user.get("username"))
        item = self._publish(owner_id, renamed)
        self.catalog.record_change(owner_id, [local_id])
        return item

    def delete(self, identifier):
        owner_id, local_id, library = self._writable(identifier, require_content=False)
        library.delete(local_id)
        self.catalog.record_change(owner_id, [local_id])

    def upload(self, uploads, document_type, *, uploader=None):
        self.catalog._require_open()
        result = self.local.upload(uploads, document_type, uploader=self.user)
        items = self._publish_items((self.owner_id, item) for item in result["items"])
        self.catalog.record_change(self.owner_id, [item["id"] for item in result["items"]])
        return {
            "skipped": result["skipped"],
            "items": items,
        }

    async def import_existing(self):
        self.catalog._require_open()
        result = await self.local.import_existing()
        await run_blocking(self.catalog.record_change, self.owner_id, [""])
        return result
