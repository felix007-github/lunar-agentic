"""Literal keyword lookup for published Data Bank documents and bilateral contracts."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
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
_MAX_QA_CANDIDATES = 24
_MAX_QA_BYTES = 8 * 1024 * 1024
_MAX_QA_TERMS = 48
_MAX_QA_RECOVERY_CANDIDATES = 3
_MAX_QA_RECOVERY_BYTES = 2 * 1024 * 1024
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
_FILE_TITLE_SUFFIXES = (".html", ".htm", ".pdf")
_HAN = r"\u3400-\u9fff\U00020000-\U000323af"
_QUERY_WORDS = re.compile(rf"[{_HAN}]+|[a-z0-9]+")
_QUERY_FILLER = re.compile(
    r"综合资料库|从资料库|资料库|请问|请帮我|帮我|告诉我|有哪些|哪些|"
    r"是什么|什么|需要|怎么|如何|有关|相关|关于|以及|是否|\bdata bank\b"
)
_QUERY_STOP_WORDS = frozenset(
    "an and are at by can do does for from how in is of on or the to what when which with".split()
)
_PAYMENT_SPOKEN = re.compile(
    r"打钱|打款|给钱|付钱|(?:把钱|把款)(?:打给|转给)|"
    r"(?:钱|款)\s*(?:要|该|得)?\s*"
    r"(?:分(?:几|多少|[一二三四五六七八九十两0-9]+)(?:次|笔|期)|怎么|何时|啥时候|什么时候)\s*"
    r"(?:打款|转账|[打付转](?=$|[，。！？?!、；;\s呢吗呀吧]))"
)
_DELIVERY_SPOKEN = re.compile(r"交活|(?:干|做)完活|活(?:干|做)完|完工以后")
_PAYMENT_EVIDENCE = ("付款", "支付", "尾款", "预付款", "分期结算")
_DELIVERY_EVIDENCE = ("交付", "验收")


def _normalized(value: str) -> str:
    return normalize_company(value)


def _title_stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if name.endswith(_FILE_TITLE_SUFFIXES) else name


def _title_keys(value: str) -> tuple[str, str]:
    name = _normalized(value)
    return name, _title_stem(name)


def _search_key(value: str) -> str:
    # The project's PostgreSQL cluster uses locale C, where pg_trgm ignores
    # Chinese characters. Framed code points retain exact substring semantics
    # and generate ASCII trigrams without changing the excerpts we return.
    return "".join(f"u{ord(character):x}" for character in value) + "u"


def _question_terms(question: str, search_terms=()) -> dict[str, int]:
    """Keep short Chinese phrases as well as individual English terms."""
    text = unicodedata.normalize("NFKC", question[:640]).casefold()
    weights: dict[str, int] = {}
    for word in _QUERY_WORDS.findall(_QUERY_FILLER.sub(" ", text)):
        if len(word) < 2 or word in _QUERY_STOP_WORDS:
            continue
        if word.isascii():
            weights[word] = 4
            continue
        if len(word) <= 10:
            weights[word] = max(weights.get(word, 0), min(8, len(word)))
        for length in (2, 3):
            for start in range(len(word) - length + 1):
                term = word[start : start + length]
                weights[term] = max(weights.get(term, 0), length)
    additions = dict.fromkeys(filter(None, map(_normalized, search_terms)), 6)
    primary = dict(
        sorted(weights.items(), key=lambda item: -item[1])[: _MAX_QA_TERMS - len(additions)]
    )
    primary.update(additions)
    return primary


def _colloquial_recovery(question: str) -> tuple[dict[str, int], tuple[str, ...]]:
    """Use explicit colloquial cues to look for a small set of formal terms."""
    text = unicodedata.normalize("NFKC", question[:640])
    delivery = bool(_DELIVERY_SPOKEN.search(text))
    if _PAYMENT_SPOKEN.search(text):
        terms = dict.fromkeys(_PAYMENT_EVIDENCE, 6)
        terms.update(dict.fromkeys(("分期", "结算"), 2))
        if delivery:
            terms.update(dict.fromkeys(_DELIVERY_EVIDENCE, 3))
        return terms, _PAYMENT_EVIDENCE
    if delivery:
        return dict.fromkeys(_DELIVERY_EVIDENCE, 6), _DELIVERY_EVIDENCE
    return {}, ()


def _take_qa_rows(rows, limit: int, byte_budget: int) -> dict[tuple[str, str], int]:
    selected = {}
    for owner, item, size in rows:
        if (owner, item) in selected or size > byte_budget:
            continue
        selected[owner, item] = size
        byte_budget -= size
        if len(selected) == limit:
            break
    return selected


def _html_revision(item: dict) -> str | None:
    if item["fileType"] == "text/html":
        return item.get("htmlFileId") or item["sourceId"]
    return None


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
                target = self.catalog.resolve_identity(identifier)
                if target not in sources:
                    return "id", set()
                targets.add(target)
            return "id", targets

        keys = {
            key: set(_title_keys(source.item["title"]) + _title_keys(source.item["filename"]))
            for key, source in sources.items()
        }
        known_titles = set().union(*keys.values()) if keys else set()
        titles = {_normalized(title) for title in _QUOTED_TITLE.findall(question)}
        marked = _TITLE_LABEL.search(question)
        if marked:
            quoted = _QUOTE.search(question, marked.end())
            if quoted:
                if marked.group() == "名为" and re.match(
                    r"\s*的?\s*(?:条款|章节|段落)", question[quoted.end() :]
                ):
                    marked = None
                else:
                    titles.add(_normalized(quoted.group(1)))
        titles.update(
            title
            for match in _QUOTE.finditer(question)
            if (title := _normalized(match.group(1))) in known_titles
            or _title_stem(title) in known_titles
        )
        if titles:
            if not titles <= known_titles:
                return "title", set()
            return "title", {key for key, names in keys.items() if names & titles}
        normalized_question = _normalized(question)
        # Keep the requested format even when only another format shares the stem.
        candidate_titles = known_titles | {
            name + suffix
            for name in known_titles
            if name and _title_stem(name) == name
            for suffix in _FILE_TITLE_SUFFIXES
        }
        mentioned = {
            name for name in candidate_titles if len(name) > 4 and name in normalized_question
        }
        longest = {
            name
            for name in mentioned
            if not any(name != other and name in other for other in mentioned)
        }
        matched = {key for key, names in keys.items() if names & longest}
        if longest:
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

    def _rank_qa_rows(self, db, terms, limit, *, required=()):
        if not terms:
            return []
        patterns = [f"%{_search_key(term)}%" for term in terms]
        eligible = [f"%{_search_key(term)}%" for term in required] if required else patterns
        # The encoded empty body is "u". Keep title-only matches behind readable evidence.
        return db.execute(
            """
            WITH ranked AS MATERIALIZED (
                SELECT owner_id, local_id, modified_at, body <> 'u' AS readable,
                       (SELECT sum(term.weight * (
                            CASE WHEN names LIKE term.pattern THEN 2 ELSE 0 END +
                            CASE WHEN body LIKE term.pattern THEN 1 ELSE 0 END))
                        FROM unnest(?::text[], ?::int[]) AS term(pattern, weight)) AS score
                FROM data_bank_contracts
                WHERE body LIKE ANY(?::text[]) OR (?::boolean AND names LIKE ANY(?::text[]))
                ORDER BY readable DESC, score DESC, modified_at DESC, owner_id, local_id
                LIMIT ?
            )
            SELECT ranked.owner_id, ranked.local_id, octet_length(indexed.blocks::text)
            FROM ranked JOIN data_bank_contracts AS indexed USING (owner_id, local_id)
            ORDER BY ranked.readable DESC, ranked.score DESC, ranked.modified_at DESC,
                     ranked.owner_id, ranked.local_id
            """,
            (patterns, list(terms.values()), eligible, not required, eligible, limit),
        ).fetchall()

    def _qa_candidates(self, db, question, search_terms, recovery):
        primary = self._rank_qa_rows(
            db, _question_terms(question, search_terms), _MAX_QA_CANDIDATES * 2
        )
        selected = _take_qa_rows(primary, _MAX_QA_CANDIDATES, _MAX_QA_BYTES)
        recovery_terms, required = recovery
        if not recovery_terms:
            return list(selected)

        # Read only qualifying metadata in the second pass. Reserve a few slots
        # for new evidence, then fill the rest from the original ranked list.
        limit = min(_MAX_QA_RECOVERY_CANDIDATES, _MAX_QA_CANDIDATES)
        recovered = self._rank_qa_rows(db, recovery_terms, limit * 2, required=required)
        supplemental = _take_qa_rows(
            (row for row in recovered if row[:2] not in selected),
            limit,
            min(_MAX_QA_RECOVERY_BYTES, _MAX_QA_BYTES),
        )
        if not supplemental:
            return list(selected)
        merged = [(owner, item, size) for (owner, item), size in supplemental.items()]
        merged.extend(primary)
        return list(_take_qa_rows(merged, _MAX_QA_CANDIDATES, _MAX_QA_BYTES))

    def _snapshot_rows(self, db, keys):
        if keys is None:
            return db.execute(
                "SELECT owner_id,local_id,revision,blocks FROM data_bank_contracts "
                "ORDER BY owner_id,local_id"
            ).fetchall()
        if not keys:
            return []
        owners, items = map(list, zip(*keys, strict=True))
        return db.execute(
            """
            SELECT indexed.owner_id, indexed.local_id, indexed.revision, indexed.blocks
            FROM unnest(?::text[], ?::text[]) WITH ORDINALITY AS selected(owner_id, local_id, rank)
            JOIN data_bank_contracts AS indexed USING (owner_id, local_id)
            ORDER BY selected.rank
            """,
            (owners, items),
        ).fetchall()

    def snapshot(self, question: str = "", *, search_terms=()) -> dict:
        """Read authorized text for exact selections or ranked query candidates.

        Only library-pinned resources enter this snapshot. Private conversation
        attachments and editor history are never candidates for this snapshot.
        Existing content rows are reused; only changed content is parsed again.
        """
        with self._transaction() as db:
            sources = self._sources()
            selection = self._selected_sources(question, sources)
            prefiltered = selection is None and bool(question.strip())
            recovery = _colloquial_recovery(question) if prefiltered else ({}, ())
            self._refresh(db, sources, include_related=True)
            keys = sorted(selection[1]) if selection is not None else None
            if prefiltered:
                keys = self._qa_candidates(db, question, search_terms, recovery)
            rows = self._snapshot_rows(db, keys)
        documents, unreadable = [], []
        for owner_id, local_id, revision, blocks in rows:
            key = owner_id, local_id
            if key not in sources:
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
        scope = self._scope()
        if keys is not None:
            # Keep different shortlists in separate bounded AI cache slots.
            # Repeated questions over the same set reuse the corpus; revision
            # changes are still part of the AI's snapshot identity.
            candidate_ids = sorted(document["itemId"] for document in documents)
            scope = hashlib.sha256(json.dumps([scope, candidate_ids]).encode()).hexdigest()
        return {
            "scope": scope,
            "documents": documents,
            "unreadable": unreadable,
            "selection": selection[0] if selection is not None else None,
            "prefiltered": prefiltered,
            "recovery_terms": list(recovery[0]),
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
        try:
            return library.documents.get_library_file(source.html_id or source.item["sourceId"])[
                "retained"
            ]
        except FileNotFoundInStore:
            return False

    def validate_snapshot(self, documents) -> None:
        """Recheck the account registry and uncached current library metadata."""
        for document in documents:
            key = self.catalog.resolve_identity(document["itemId"])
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
