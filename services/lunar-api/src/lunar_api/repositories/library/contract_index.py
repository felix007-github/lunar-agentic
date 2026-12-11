"""Literal keyword lookup for published Data Bank documents and bilateral contracts."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from contextlib import closing, contextmanager
from dataclasses import dataclass

from psycopg import Error, sql

from lunar_api.common.citation_html import index_html
from lunar_api.common.company_aliases import CompanyAliases, normalize_company
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import FileNotFoundInStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS data_bank_contracts (
    owner_id TEXT NOT NULL,
    local_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    body TEXT NOT NULL,
    blocks JSONB NOT NULL,
    PRIMARY KEY (owner_id, local_id)
);
ALTER TABLE data_bank_contracts ADD COLUMN IF NOT EXISTS names TEXT NOT NULL DEFAULT '';
ALTER TABLE data_bank_contracts ADD COLUMN IF NOT EXISTS is_contract BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE data_bank_contracts ADD COLUMN IF NOT EXISTS modified_at TEXT NOT NULL DEFAULT '';
"""
_MAX_CANDIDATES = 8
_MAX_RELATED = 40
_INDEX_VERSION = "ascii-v2:"
_PUBLIC_ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])", re.IGNORECASE)
_LABELED_ID = re.compile(
    r"(?:资料\s*ID|文档\s*ID|合同\s*ID|\bID)\s*(?:[:：#=]|为|是)?\s*[“\"]?([a-z0-9_:/.-]+)",
    re.IGNORECASE,
)
_QUOTED_TITLE = re.compile(r"《([^》\n]+)》")
_TITLE_LABEL = re.compile(
    r"(?:合同名称|资料名称|文档名称|合同标题|资料标题|标题)\s*(?:[:：]|[为是](?!什么|哪|否|何))|名为"
)
_QUOTE = re.compile(r'[“"「]([^”"」\n]+)[”"」]')


def _normalized(value: str) -> str:
    return normalize_company(value)


def _title_key(value: str) -> str:
    return re.sub(r"\.(?:html?|pdf)$", "", _normalized(value))


def _search_key(value: str) -> str:
    # The project's PostgreSQL cluster uses locale C, where pg_trgm ignores
    # Chinese characters. Framed code points retain exact substring semantics
    # and generate ASCII trigrams without changing the excerpts we return.
    return "".join(f"u{ord(character):x}" for character in value) + "u"


def _html_revision(item: dict) -> str | None:
    files = item.get("files", (item,))
    return next((file["sourceId"] for file in files if file["fileType"] == "text/html"), None)


@dataclass(frozen=True)
class _Source:
    owner: dict
    item: dict

    @property
    def html_id(self):
        return _html_revision(self.item)

    @property
    def revision(self):
        if self.html_id is not None:
            return _INDEX_VERSION + self.html_id
        if self.item["source"] == "reference":
            return _INDEX_VERSION + "reference:" + self.item["updatedAt"]
        return _INDEX_VERSION + "metadata"

    @property
    def metadata(self):
        names = [self.item["title"], self.item["filename"]]
        names.extend(file["filename"] for file in self.item.get("files", ()))
        return (
            _search_key("\n".join(_normalized(name) for name in names)),
            self.is_contract,
            self.item.get("lastModifiedAt") or self.item["updatedAt"],
        )

    @property
    def is_contract(self):
        return self.item.get("documentType") == "contract" and self.html_id is not None

    @property
    def snapshot_revision(self):
        # Retrieval snapshots also bind names, type and the editor's current
        # version. The underlying text cache is still keyed by content identity.
        value = (
            self.revision,
            self.item.get("htmlVersion"),
            self.item["title"],
            self.item.get("documentType"),
            self.metadata,
        )
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


class ContractIndex:
    def __init__(self, catalog):
        self.catalog = catalog
        self.database = catalog.database
        self._lock = threading.Lock()
        self._initialized = False

    def _initialize(self):
        if self._initialized:
            return
        with closing(self.database.connect("search")) as db, db:
            # The extension is database-wide and may be installed by another schema.
            db.execute("SELECT pg_advisory_xact_lock(hashtext('lunar-data-bank-pg-trgm'))")
            available = (
                "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace "
                "WHERE e.extname='pg_trgm'"
            )
            namespace = db.execute(available).fetchone()
            if namespace is None:
                db.executescript("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;")
                namespace = db.execute(available).fetchone()
            db.executescript(
                _SCHEMA
                + sql.SQL(
                    "CREATE INDEX IF NOT EXISTS data_bank_contracts_body_trgm "
                    "ON data_bank_contracts USING gin (body {}.gin_trgm_ops);"
                    "CREATE INDEX IF NOT EXISTS data_bank_contracts_names_trgm "
                    "ON data_bank_contracts USING gin (names {}.gin_trgm_ops);"
                )
                .format(sql.Identifier(namespace[0]), sql.Identifier(namespace[0]))
                .as_string()
            )
        self._initialized = True

    def _sources(self) -> dict[tuple[str, str], _Source]:
        sources = {}
        for owner in self.catalog._owners():
            library = self.catalog._library_for(owner)
            if library is None:
                continue
            for item in self.catalog._items_for(owner, library):
                source = _Source(owner, item)
                if self._published(source):
                    sources[owner["id"], item["id"]] = source
        return sources

    def _selected_sources(self, question, sources):
        """Return selector kind and keys; None means no explicit selector."""
        if not question:
            return None
        labeled_ids = _LABELED_ID.findall(question)
        identifiers = {value.casefold().rstrip(".") for value in labeled_ids}
        for match in _PUBLIC_ID.finditer(question):
            identifier = match.group().casefold()
            # A bare invoice/date-like number is not a resource selector unless
            # it is already known. Explicit ID labels always take precedence.
            if not identifier.isdecimal() or self.catalog.ids.resolve(identifier):
                identifiers.add(identifier)
        if identifiers:
            targets = set()
            for identifier in identifiers:
                if re.fullmatch(r"[0-9a-f]{12}", identifier) is None:
                    return "id", set()
                target = self.catalog.ids.resolve(identifier)
                if target not in sources:
                    return "id", set()
                targets.add(target)
            return "id", targets

        keys = {
            key: {_title_key(source.item["title"]), _title_key(source.item["filename"])}
            for key, source in sources.items()
        }
        known_titles = set().union(*keys.values()) if keys else set()
        titles = {_title_key(title) for title in _QUOTED_TITLE.findall(question)}
        marked = _TITLE_LABEL.search(question)
        if marked:
            quoted = _QUOTE.search(question, marked.end())
            if quoted:
                if marked.group() == "名为" and re.match(
                    r"\s*的?\s*(?:条款|章节|段落)", question[quoted.end() :]
                ):
                    marked = None
                else:
                    titles.add(_title_key(quoted.group(1)))
        titles.update(
            title
            for match in _QUOTE.finditer(question)
            if (title := _title_key(match.group(1))) in known_titles
        )
        if titles:
            if not titles <= known_titles:
                return "title", set()
            return "title", {key for key, names in keys.items() if names & titles}
        normalized_question = _normalized(question)
        mentioned = {name for name in known_titles if len(name) > 4 and name in normalized_question}
        longest = {
            name
            for name in mentioned
            if not any(name != other and name in other for other in mentioned)
        }
        matched = {key for key, names in keys.items() if names & longest}
        if matched:
            return "title", matched
        # Quotes around a clause/company do not select a document. A marked
        # but unknown title does: never substitute an unrelated contract.
        return ("title", set()) if marked else None

    def _blocks(self, source: _Source) -> list[dict] | None:
        if (
            source.html_id is None
            and source.item["source"] != "reference"
            and source.item.get("fileType") != "text/plain"
        ):
            return []
        library = self.catalog._library_for(source.owner)
        if library is None:
            return None
        try:
            if source.html_id is None:
                _, raw = library.resolve(source.item["id"])
                return [
                    {"id": f"b{number:06}", "text": text, "section": ""}
                    for number, text in enumerate(raw.decode("utf-8").splitlines(), 1)
                    if text.strip()
                ]
            raw = library.documents.file_path(source.html_id).read_bytes()
        except (FileNotFoundError, FileNotFoundInStore):
            # A document can be moved or deleted while its previous revision is indexed.
            return None
        except ServiceError as error:
            if error.status == 404:
                return None
            raise
        try:
            extracted = index_html(
                raw.decode("utf-8-sig", errors="replace"), include_citations=True
            )
        except ServiceError as error:
            if error.status in (400, 413):
                return []
            raise
        section = ""
        blocks = []
        for block in extracted.blocks:
            if block.heading:
                section = block.text
            blocks.append({"id": block.id, "text": block.text, "section": section})
        return blocks

    def _refresh(self, db, sources, *, include_related=False):
        current = {
            (owner_id, local_id): (revision, names, is_contract, modified_at)
            for owner_id, local_id, revision, names, is_contract, modified_at in db.execute(
                "SELECT owner_id,local_id,revision,names,is_contract,modified_at "
                "FROM data_bank_contracts"
            )
        }
        removals = list(current.keys() - sources.keys())
        replacements = []
        metadata_updates = []
        for key, source in sources.items():
            previous = current.get(key)
            # Defer indexing ordinary documents until the broader lookup asks for them.
            if not include_related and not source.is_contract and not (previous and previous[2]):
                continue
            revision, metadata = source.revision, source.metadata
            if previous is not None and previous[0] == revision:
                if previous[1:] != metadata:
                    metadata_updates.append((*metadata, *key))
                continue
            blocks = self._blocks(source)
            if blocks is None:
                if previous is not None:
                    removals.append(key)
                continue
            body = "\n".join(_normalized(block["text"]) for block in blocks)
            replacements.append((*key, revision, _search_key(body), json.dumps(blocks), *metadata))
        if removals:
            db.executemany(
                "DELETE FROM data_bank_contracts WHERE owner_id=? AND local_id=?", removals
            )
        if metadata_updates:
            db.executemany(
                "UPDATE data_bank_contracts SET names=?,is_contract=?,modified_at=? "
                "WHERE owner_id=? AND local_id=?",
                metadata_updates,
            )
        if replacements:
            db.executemany(
                "INSERT INTO data_bank_contracts "
                "(owner_id,local_id,revision,body,blocks,names,is_contract,modified_at) "
                "VALUES (?,?,?,?,?::jsonb,?,?,?) ON CONFLICT (owner_id,local_id) DO UPDATE SET "
                "revision=excluded.revision,body=excluded.body,blocks=excluded.blocks,"
                "names=excluded.names,is_contract=excluded.is_contract,"
                "modified_at=excluded.modified_at",
                replacements,
            )

    def _read_hits(self, hits, sources, *, related=False):
        for owner_id, local_id, blocks in hits:
            source = sources[(owner_id, local_id)]
            library = self.catalog._library_for(source.owner)
            current = library.list_item(local_id) if library is not None else None
            if current is None:
                continue
            refreshed = _Source(source.owner, current)
            if not self._published(refreshed) or refreshed.revision != source.revision:
                continue
            if related and refreshed.metadata != source.metadata:
                continue
            if not related and not refreshed.is_contract:
                continue
            item_id = self.catalog.ids.ids_for(owner_id, [local_id])[local_id]
            item = {"itemId": item_id, "title": current["title"], "blocks": blocks}
            if related:
                item["documentType"] = current.get("documentType")
            yield item

    @contextmanager
    def _transaction(self):
        with self._lock:
            try:
                self._initialize()
                with closing(self.database.connect("search")) as db, db:
                    db.execute(
                        "SELECT pg_advisory_xact_lock("
                        "hashtext(current_schema() || ':contract-index'))"
                    )
                    yield db
            except Error as error:
                raise ServiceError(
                    503, "资料库全文索引不可用，请确认 PostgreSQL 已启用 pg_trgm。"
                ) from error

    def _aliases(self):
        settings = getattr(self.catalog, "settings", None)
        return getattr(settings, "data_bank_company_aliases", None) or CompanyAliases()

    def search(self, counterparty: str, company: str, *, question: str = "") -> list[dict]:
        aliases = self._aliases()
        counterparties, companies = aliases.variants(counterparty), aliases.variants(company)
        if not question and (not counterparties or not companies):
            return []
        with self._transaction() as db:
            all_sources = self._sources()
            sources = {key: source for key, source in all_sources.items() if source.is_contract}
            selection = self._selected_sources(question, sources)
            selected = selection[1] if selection is not None else None
            if selected == set() or selected is None and (not counterparties or not companies):
                return []
            self._refresh(db, all_sources)
            if selected is not None:
                clauses = " OR ".join("(owner_id=? AND local_id=?)" for _ in selected)
                parameters = tuple(value for key in sorted(selected) for value in key)
                hits = db.execute(
                    "SELECT owner_id,local_id,blocks FROM data_bank_contracts "
                    f"WHERE {clauses} ORDER BY owner_id,local_id",
                    parameters,
                ).fetchall()
            else:
                clauses = [
                    "(" + " OR ".join("body LIKE ?" for _ in values) + ")"
                    for values in (counterparties, companies)
                ]
                parameters = [
                    f"%{_search_key(value)}%"
                    for values in (counterparties, companies)
                    for value in values
                ]
                hits = db.execute(
                    "SELECT owner_id,local_id,blocks FROM data_bank_contracts "
                    "WHERE is_contract AND "
                    + " AND ".join(clauses)
                    + " ORDER BY owner_id,local_id LIMIT ?",
                    (*parameters, _MAX_CANDIDATES),
                ).fetchall()
        matches = list(self._read_hits(hits, sources))
        if selection is not None:
            for match in matches:
                match["selectionKind"] = selection[0]
        return matches

    def search_related(self, term: str) -> dict:
        terms = self._aliases().variants(term)
        if not terms:
            return {"items": [], "total": 0}
        patterns = tuple(f"%{_search_key(value)}%" for value in terms)
        clauses = [" OR ".join(f"{field} LIKE ?" for _ in terms) for field in ("body", "names")]
        with self._transaction() as db:
            sources = self._sources()
            self._refresh(db, sources, include_related=True)
            rows = db.execute(
                "WITH matches AS (SELECT owner_id,local_id,count(*) OVER () AS total "
                "FROM data_bank_contracts WHERE "
                + " OR ".join(clauses)
                + " ORDER BY modified_at DESC,owner_id,local_id LIMIT ?) "
                "SELECT matches.owner_id,matches.local_id,indexed.blocks,matches.total "
                "FROM matches JOIN data_bank_contracts AS indexed USING (owner_id,local_id) "
                "ORDER BY indexed.modified_at DESC,matches.owner_id,matches.local_id",
                (*patterns, *patterns, _MAX_RELATED),
            ).fetchall()
        items = list(self._read_hits((row[:3] for row in rows), sources, related=True))
        for item in items:
            item["matchedBlock"] = None
            for index, block in enumerate(item["blocks"]):
                key = _normalized(block["text"])
                matched = next((value for value in terms if value in key), None)
                if matched is not None:
                    item.update(matchedBlock=index, matchedTerm=matched)
                    break
        total = rows[0][3] - (len(rows) - len(items)) if rows else 0
        return {"items": items, "total": total}

    def snapshot(self, question: str = "") -> dict:
        """Read all current, shared library text without the legacy hit limits.

        Only library-pinned resources enter this snapshot. Private conversation
        attachments and editor history are never candidates for this snapshot.
        Existing content rows are reused; only changed content is parsed again.
        """
        with self._transaction() as db:
            sources = self._sources()
            selection = self._selected_sources(question, sources)
            self._refresh(db, sources, include_related=True)
            rows = db.execute(
                "SELECT owner_id,local_id,revision,blocks FROM data_bank_contracts "
                "ORDER BY owner_id,local_id"
            ).fetchall()
        selected = selection[1] if selection is not None else None
        documents, unreadable = [], []
        for owner_id, local_id, revision, blocks in rows:
            key = owner_id, local_id
            if key not in sources or (selected is not None and key not in selected):
                continue
            source = sources[key]
            library = self.catalog._library_for(source.owner)
            current = library.list_item(local_id) if library is not None else None
            if current is None:
                continue
            latest = _Source(source.owner, current)
            if (
                not self._published(latest)
                or revision != latest.revision
                or latest.snapshot_revision != source.snapshot_revision
            ):
                raise ServiceError(409, "资料在建立检索快照时已变化，请重新提问。")
            public_id = self.catalog.ids.ids_for(owner_id, [local_id])[local_id]
            metadata = {
                "itemId": public_id,
                "title": current["title"],
                "revision": latest.snapshot_revision,
                "documentType": current.get("documentType"),
            }
            if blocks:
                documents.append({**metadata, "blocks": blocks})
            else:
                unreadable.append({**metadata, "fileType": current["fileType"]})
        return {
            "scope": self._scope(),
            "documents": documents,
            "unreadable": unreadable,
            "selection": selection[0] if selection is not None else None,
        }

    def _scope(self):
        # File-root binding is validated by the catalog. Never transmit a DSN,
        # account storage prefix or filesystem path to the inference service.
        root = self.catalog.settings.paths["documents"].resolve()
        identity = f"{self.database.schema_prefix}\0{root}"
        return hashlib.sha256(identity.encode()).hexdigest()

    def _published(self, source):
        if source.item["source"] == "reference":
            return True
        library = self.catalog._library_for(source.owner)
        if library is None:
            return False
        files = source.item.get("files", (source.item,))
        for file in files:
            try:
                if library.documents.get_library_file(file["sourceId"])["retained"]:
                    return True
            except FileNotFoundInStore:
                continue
        return False

    def validate_snapshot(self, documents) -> None:
        """Recheck the account registry and uncached current library metadata."""
        for document in documents:
            key = self.catalog.ids.resolve(document["itemId"])
            if key is None:
                raise ServiceError(409, "引用资料已变化或删除，请重新提问。")
            owner_id, local_id = key
            owners = self.catalog._owners(owner_id)
            library = self.catalog._library_for(owners[0]) if owners else None
            item = library.list_item(local_id) if library is not None else None
            if item is None:
                raise ServiceError(409, "引用资料已变化或删除，请重新提问。")
            source = _Source(owners[0], item)
            if not self._published(source) or source.snapshot_revision != document["revision"]:
                raise ServiceError(409, "引用资料已变化或删除，请重新提问。")
