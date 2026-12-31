"""Literal keyword lookup for published Data Bank documents and bilateral contracts."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import zip_longest

from lunar_ai.common.search.payment import PAYMENT_EVIDENCE, has_spoken_payment
from lunar_ai.common.search.recovery import comparison_query_parts, recovery_evidence_groups
from psycopg import Error, sql

from lunar_api.common.citation_html import index_html
from lunar_api.common.company_aliases import CompanyAliases, normalize_company
from lunar_api.common.errors import ServiceError
from lunar_api.common.pdf_text import read_pdf_blocks
from lunar_api.repositories.documents.risk_scans import RiskScanRepository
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
ALTER TABLE data_bank_contracts ADD COLUMN IF NOT EXISTS pdf_blocks JSONB;
"""
_MAX_RELATED = 40
_MAX_QA_CANDIDATES = 24
_MAX_QA_BYTES = 8 * 1024 * 1024
_MAX_QA_TERMS = 48
_MAX_QA_RECOVERY_CANDIDATES = 3
_MAX_QA_RECOVERY_BYTES = 2 * 1024 * 1024
_PDF_LOCK_STRIPES = 16
_INDEX_VERSION = "ascii-v4:"
_PDF_INDEX_VERSION = "pdf-text-v2:"
_INDEX_UNAVAILABLE = "资料库全文索引不可用，请确认 PostgreSQL 已启用 pg_trgm。"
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
_ENGLISH_SOURCE = re.compile(
    r"(?:英文|英语)(?:原文|原件|原始资料|资料|文档|文件|报告|判决|案例)|"
    r"\benglish(?:[ -]language)? (?:originals?|reports?|texts?|sources?|documents?)\b"
)
_ENGLISH_REPORT = re.compile(r"(?:英文|英语)报告|\benglish(?:[ -]language)? reports?\b")
_BILINGUAL_SOURCE = re.compile(
    r"中英文|中英原文|中英双语|中英对照|中文\s*(?:和|及|与|、|/)\s*英文|"
    r"英文\s*(?:和|及|与|、|/)\s*中文|\b(?:chinese and english|english and chinese|bilingual)\b"
)
_EXCLUDED_ENGLISH = re.compile(r"(?:不要|不用|无需|不需要|排除)(?:使用|引用|查找)?\s*(?:英文|英语)")
_ENGLISH_WORD = re.compile(r"[a-z][a-z0-9]*(?:[-'][a-z0-9]+)*")
_ENGLISH_FILLER = _QUERY_STOP_WORDS | frozenset(
    "about all also any be could did english explain find give help include list locate look "
    "may me mention original please quote report reports say search show source sources tell text "
    "their them there these they this use used using was were would you".split()
)
_EVIDENCE_QUESTION = re.compile(
    r"证据|举证|证明责任|\b(?:evidence|evidentiary|proof|testimony|admissibility)\b"
)
_EVIDENCE_TERMS = (
    "evidence",
    "burden of proof",
    "standard of proof",
    "onus of proof",
    "evidentiary",
    "testimony",
    "admissibility",
    "exhibit",
)
# Require some original prose rather than a translated title or an isolated English keyword.
_ENGLISH_PROSE = r"[A-Za-z]{2,}([[:space:][:punct:]]+[A-Za-z]{2,}){2}"
_DELIVERY_SPOKEN = re.compile(r"交活|(?:干|做)完活|活(?:干|做)完|完工以后")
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


def _english_question(question: str, search_terms):
    """Recognize English source requests before considering model-proposed terms."""
    text = unicodedata.normalize("NFKC", question[:640]).casefold()
    if _BILINGUAL_SOURCE.search(text) or _EXCLUDED_ENGLISH.search(text):
        return None
    words = _ENGLISH_WORD.findall(text)
    english_only = not any(char.isalpha() and not char.isascii() for char in text) and (
        len(words) > 1 or bool(_EVIDENCE_QUESTION.search(text))
    )
    if not _ENGLISH_SOURCE.search(text) and not english_only:
        return None

    terms = {}
    literal_terms = _literal_evidence_terms(text)
    evidence = bool(literal_terms) or _EVIDENCE_QUESTION.search(text) is not None
    if evidence:
        terms.update(dict.fromkeys(_EVIDENCE_TERMS, 8))
    if re.search(r"法院|法庭|法官|\b(?:court|judge|tribunal)\b", text):
        terms.update(dict.fromkeys(("court", "judge", "tribunal"), 5))
    for phrase in search_terms:
        phrase = unicodedata.normalize("NFKC", phrase).casefold()
        # A mixed-language planner phrase is not an English source constraint.
        if any(char.isalpha() and not char.isascii() for char in phrase):
            continue
        english_words = _ENGLISH_WORD.findall(phrase)
        words_in_phrase = [
            word for word in english_words if len(word) > 1 and word not in _ENGLISH_FILLER
        ]
        if words_in_phrase:
            # Preserve word separators so the later retrieval layer receives natural phrases.
            terms.setdefault(" ".join(english_words), 6)
            for word in words_in_phrase:
                terms.setdefault(word, 4)
    for word in words:
        if len(word) > 1 and word not in _ENGLISH_FILLER:
            terms.setdefault(word, 4)
    terms = dict(list(terms.items())[:_MAX_QA_TERMS])
    required = _EVIDENCE_TERMS if evidence else tuple(terms)
    lexical_evidence = (literal_terms or _EVIDENCE_TERMS) if evidence else ()
    return terms, required, bool(_ENGLISH_REPORT.search(text)), lexical_evidence


def _literal_evidence_terms(text: str):
    return tuple(
        term
        for term in _EVIDENCE_TERMS
        if re.search(rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])", text)
    )


def _colloquial_recovery(question: str) -> tuple[dict[str, int], tuple[str, ...]]:
    """Use explicit colloquial cues to look for a small set of formal terms."""
    text = unicodedata.normalize("NFKC", question[:640])
    delivery = bool(_DELIVERY_SPOKEN.search(text))
    if has_spoken_payment(text):
        terms = dict.fromkeys(PAYMENT_EVIDENCE, 6)
        terms.update(dict.fromkeys(("分期", "结算"), 2))
        if delivery:
            terms.update(dict.fromkeys(_DELIVERY_EVIDENCE, 3))
        return terms, PAYMENT_EVIDENCE
    if delivery:
        return dict.fromkeys(_DELIVERY_EVIDENCE, 6), _DELIVERY_EVIDENCE
    return {}, ()


def _supplemental_queries(question, spoken_recovery):
    queries = [spoken_recovery] if spoken_recovery[0] else []
    for part in comparison_query_parts(question):
        if not recovery_evidence_groups(part):
            terms = _question_terms(part)
            if terms:
                queries.append((terms, tuple(terms)))
    for terms in recovery_evidence_groups(question):
        queries.append((dict.fromkeys(terms, 6), terms))
    return queries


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
    def file_id(self):
        return self.html_id or self.item["sourceId"]

    @property
    def revision(self):
        if self.html_id is not None:
            return _INDEX_VERSION + self.html_id
        if self.is_pdf:
            return _PDF_INDEX_VERSION + self.item["sourceId"]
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
        return self.item.get("documentType") == "contract" and (
            self.html_id is not None or self.is_pdf
        )

    @property
    def is_pdf(self):
        return self.item["source"] == "file" and self.item["fileType"] == "application/pdf"

    @property
    def contract_review_version(self):
        if not self.is_contract:
            return None
        return self.item["pdfVersion"] if self.is_pdf else self.item["htmlVersion"]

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


@dataclass
class _CatalogScan:
    """Shared only by hot readers already waiting when the scan starts."""

    sources: dict[tuple[str, str], _Source] | None = None


class _HtmlCandidates(list):
    """Keep the server's routing hints out of the serialized candidate documents."""

    def __init__(self, documents, owner, bindings):
        super().__init__(documents)
        self.owner_id = owner["id"]
        self.prefix = owner["storage_prefix"]
        self.bindings = bindings


class ContractIndex:
    def __init__(self, catalog):
        self.catalog = catalog
        self.database = catalog.database
        self._lock = threading.Lock()
        self._next_scan = _CatalogScan()
        self._pdf_locks = tuple(threading.Lock() for _ in range(_PDF_LOCK_STRIPES))
        self._initialized = False
        self._ready_catalog_generation = None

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
            library = self.catalog._library_for(owner, published_only=True)
            if library is None:
                continue
            candidates = [_Source(owner, item) for item in self.catalog._items_for(owner, library)]
            retained = library.documents.retained_file_ids(
                source.file_id for source in candidates if source.item["source"] != "reference"
            )
            for source in candidates:
                if source.item["source"] == "reference" or source.file_id in retained:
                    sources[owner["id"], source.item["id"]] = source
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

    def _blocks(self, source: _Source, *, include_table_evidence=False) -> list[dict] | None:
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
                raw.decode("utf-8-sig", errors="replace"),
                include_citations=True,
                include_table_evidence=include_table_evidence,
            )
        except ServiceError as error:
            if error.status in (400, 413):
                return []
            raise
        section = body_section = ""
        blocks = []
        for block in extracted.blocks:
            if block.heading:
                section = block.text
                if not block.supplemental:
                    body_section = section
            value = {
                "id": block.id,
                "text": block.text,
                "section": section if block.supplemental else body_section,
            }
            if block.supplemental:
                value["supplemental"] = True
            if evidence := extracted.table_evidence.get(block.id):
                value["tableEvidence"] = evidence
            blocks.append(value)
        return blocks

    @staticmethod
    def _index_metadata(db, key=None):
        statement = (
            "SELECT owner_id,local_id,revision,names,is_contract,modified_at "
            "FROM data_bank_contracts"
        )
        rows = (
            db.execute(statement)
            if key is None
            else db.execute(statement + " WHERE owner_id=? AND local_id=?", key)
        )
        return {
            (owner_id, local_id): (revision, names, is_contract, modified_at)
            for owner_id, local_id, revision, names, is_contract, modified_at in rows
        }

    def _matches_index(self, db, sources):
        current = self._index_metadata(db)
        return len(current) == len(sources) and all(
            current.get(key) == (source.revision, *source.metadata)
            for key, source in sources.items()
        )

    def _refresh(self, db, sources, *, include_related=False, complete=True):
        """Update the shared text index and return PDFs requiring unlocked extraction."""
        key = None
        if not complete:
            (key,) = sources
        current = self._index_metadata(db, key)
        removals = list(current.keys() - sources.keys())
        replacements = []
        metadata_updates = []
        pending_pdfs = []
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
            if source.is_pdf:
                # v1 cached pages for scoped QA only. Promote those same immutable
                # bytes, including an empty result for an unreadable file.
                blocks = None
                if previous and previous[0] == "pdf-text-v1:" + source.file_id:
                    (blocks,) = db.execute(
                        "SELECT pdf_blocks FROM data_bank_contracts "
                        "WHERE owner_id=? AND local_id=?",
                        key,
                    ).fetchone()
                if blocks is None:
                    pending_pdfs.append((key, source))
                    continue
            else:
                blocks = self._blocks(source, include_table_evidence=True)
            if blocks is None:
                if previous is not None:
                    removals.append(key)
                continue
            replacements.append(self._index_row(key, source, blocks))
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
        self._write_rows(db, replacements)
        return pending_pdfs

    @staticmethod
    def _index_row(key, source, blocks):
        body = "\n".join(_normalized(block["text"]) for block in blocks)
        return (*key, source.revision, _search_key(body), json.dumps(blocks), *source.metadata)

    @staticmethod
    def _write_rows(db, replacements):
        if replacements:
            db.executemany(
                "INSERT INTO data_bank_contracts "
                "(owner_id,local_id,revision,body,blocks,names,is_contract,modified_at) "
                "VALUES (?,?,?,?,?::jsonb,?,?,?) ON CONFLICT (owner_id,local_id) DO UPDATE SET "
                "revision=excluded.revision,body=excluded.body,blocks=excluded.blocks,"
                "names=excluded.names,is_contract=excluded.is_contract,"
                "modified_at=excluded.modified_at,pdf_blocks=NULL",
                replacements,
            )

    def _index_pdf(self, key, source):
        # A background job and a new question can hit the same cold PDF. Wait
        # outside the writer transaction and reuse whichever result finished first.
        with self._pdf_locks[hash(key) % _PDF_LOCK_STRIPES]:
            cached = self._read_indexed_blocks(key, source)
            if cached is not None:
                return cached
            blocks = self._pdf_blocks(source)
            row = self._index_row(key, source, blocks)
            with self._transaction() as db:
                current = self._current_source(key)
                if (
                    current is None
                    or current.snapshot_revision != source.snapshot_revision
                    or not self._published(current)
                ):
                    raise ServiceError(409, "资料在建立检索快照时已变化，请重新提问。")
                self._write_rows(db, [row])
            return blocks

    @contextmanager
    def _refreshed_index(self, *, include_related):
        # Rescan after unlocking so ranking never uses a partial or stale catalog.
        # Bound retries if uploads continue to arrive while a large batch is parsed.
        for attempt in range(3):
            with self._transaction() as db:
                generation = self.catalog.source_generation
                sources = self._sources()
                pending = self._refresh(db, sources, include_related=include_related)
                if not pending:
                    yield db, sources, generation
                    return
                if attempt == 2:
                    raise ServiceError(409, "资料库在索引期间持续更新，请稍后重新提问。")
            for key, source in pending:
                self._index_pdf(key, source)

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
            if not related and (not refreshed.is_contract or (refreshed.is_pdf and not blocks)):
                continue
            item_id = self.catalog.ids.ids_for(owner_id, [local_id])[local_id]
            for block in blocks:
                block.pop("supplemental", None)
                block.pop("tableEvidence", None)
            yield {
                **self._snapshot_metadata(owner_id, refreshed, item_id=item_id),
                "blocks": blocks,
            }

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
                raise ServiceError(503, _INDEX_UNAVAILABLE) from error

    def _aliases(self):
        settings = getattr(self.catalog, "settings", None)
        return getattr(settings, "data_bank_company_aliases", None) or CompanyAliases()

    def search(self, counterparty: str, company: str, *, question: str = "") -> list[dict]:
        aliases = self._aliases()
        counterparties, companies = aliases.variants(counterparty), aliases.variants(company)
        if not question and (not counterparties or not companies):
            return []
        with self._refreshed_index(include_related=False) as (db, all_sources, _):
            sources = {key: source for key, source in all_sources.items() if source.is_contract}
            selection = self._selected_sources(question, sources)
            selected = selection[1] if selection is not None else None
            if selected == set() or selected is None and (not counterparties or not companies):
                return []
            if selected is not None:
                clauses = " OR ".join("(owner_id=? AND local_id=?)" for _ in selected)
                parameters = tuple(value for key in sorted(selected) for value in key)
                predicate = f"({clauses})"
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
                predicate = " AND ".join(clauses)
            keys = db.execute(
                "SELECT owner_id,local_id FROM data_bank_contracts "
                f"WHERE is_contract AND body <> 'u' AND {predicate} "
                "ORDER BY modified_at DESC,owner_id,local_id",
                parameters,
            ).fetchall()
            if len(keys) > 1:
                # Disambiguation only needs identities. Never fetch every matching body.
                by_owner = defaultdict(list)
                for owner, local in keys:
                    by_owner[owner].append(local)
                ids = {
                    owner: self.catalog.ids.ids_for(owner, locals_)
                    for owner, locals_ in by_owner.items()
                }
                return [
                    self._snapshot_metadata(
                        owner, sources[(owner, local)], item_id=ids[owner][local]
                    )
                    for owner, local in keys
                ]
            hits = [
                (owner, local, blocks) for owner, local, _, blocks in self._snapshot_rows(db, keys)
            ]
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
        with self._refreshed_index(include_related=True) as (db, sources, _):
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

    def _rank_qa_rows(self, db, terms, limit, *, required=(), english=False, source_keys=None):
        if not terms or (source_keys is not None and not source_keys):
            return []
        patterns = [f"%{_search_key(_normalized(term))}%" for term in terms]
        eligible = (
            [f"%{_search_key(_normalized(term))}%" for term in required] if required else patterns
        )
        filters = ""
        parameters = [patterns, list(terms.values()), eligible, not required, eligible]
        if english:
            filters += """
                AND EXISTS (
                    SELECT 1 FROM jsonb_array_elements(blocks) AS block
                    WHERE block->>'text' ~ ?
                )
            """
            parameters.append(_ENGLISH_PROSE)
        if source_keys is not None:
            filters += """
                AND (owner_id, local_id) IN (SELECT * FROM unnest(?::text[], ?::text[]))
            """
            parameters.extend(map(list, zip(*source_keys, strict=True)))
        # The encoded empty body is "u". Keep title-only matches behind readable evidence.
        return db.execute(
            f"""
            WITH ranked AS MATERIALIZED (
                SELECT owner_id, local_id, modified_at, body <> 'u' AS readable,
                       (SELECT sum(term.weight * (
                            CASE WHEN names LIKE term.pattern THEN 2 ELSE 0 END +
                            CASE WHEN body LIKE term.pattern THEN 1 ELSE 0 END))
                        FROM unnest(?::text[], ?::int[]) AS term(pattern, weight)) AS score
                FROM data_bank_contracts
                WHERE (body LIKE ANY(?::text[]) OR (?::boolean AND names LIKE ANY(?::text[])))
                {filters}
                ORDER BY readable DESC, score DESC, modified_at DESC, owner_id, local_id
                LIMIT ?
            )
            SELECT ranked.owner_id, ranked.local_id, octet_length(indexed.blocks::text)
            FROM ranked JOIN data_bank_contracts AS indexed USING (owner_id, local_id)
            ORDER BY ranked.readable DESC, ranked.score DESC, ranked.modified_at DESC,
                     ranked.owner_id, ranked.local_id
            """,
            (*parameters, limit),
        ).fetchall()

    def _qa_candidates(self, db, terms, recovery, *, required=(), english=False, source_keys=None):
        primary = self._rank_qa_rows(
            db,
            terms,
            _MAX_QA_CANDIDATES * 2,
            required=required,
            english=english,
            source_keys=source_keys,
        )
        if not recovery:
            return list(_take_qa_rows(primary, _MAX_QA_CANDIDATES, _MAX_QA_BYTES))

        # Interleave the extra facets so one objective cannot consume every reserved slot.
        limit = min(_MAX_QA_RECOVERY_CANDIDATES, _MAX_QA_CANDIDATES)
        recovered = [
            self._rank_qa_rows(
                db,
                recovery_terms,
                limit * 2,
                required=recovery_required,
                english=english,
                source_keys=source_keys,
            )
            for recovery_terms, recovery_required in recovery
        ]
        supplemental = _take_qa_rows(
            (row for tier in zip_longest(*recovered) for row in tier if row is not None),
            limit,
            min(_MAX_QA_RECOVERY_BYTES, _MAX_QA_BYTES),
        )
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

    def _snapshot_metadata(self, owner_id, source, *, item_id=None):
        if item_id is None:
            local_id = source.item["id"]
            item_id = self.catalog.ids.ids_for(owner_id, [local_id])[local_id]
        return {
            "itemId": item_id,
            "title": source.item["title"],
            "revision": source.snapshot_revision,
            "documentType": source.item.get("documentType"),
            **({"htmlVersion": source.item["htmlVersion"]} if source.html_id is not None else {}),
            **({"pdfVersion": source.item["pdfVersion"]} if source.is_pdf else {}),
        }

    @staticmethod
    def preindex_revision(item):
        return _Source({}, item).snapshot_revision

    def _read_indexed_blocks(self, key, source):
        if not self._initialized:
            return None
        table = sql.Identifier(self.database.schema_name("search"), "data_bank_contracts")
        try:
            rows = self.database.read_rows(
                sql.SQL("""
                    SELECT blocks FROM {table}
                    WHERE owner_id=%s AND local_id=%s AND revision=%s
                        AND names=%s AND is_contract=%s AND modified_at=%s
                    """).format(table=table),
                (*key, source.revision, *source.metadata),
            )
        except Error as error:
            raise ServiceError(503, _INDEX_UNAVAILABLE) from error
        return rows[0][0] if rows else None

    def preindex_snapshot(self, owner_id, local_id):
        """Read one current published version using the same identity as QA."""
        owners = self.catalog._owners(owner_id)
        library = self.catalog._library_for(owners[0]) if owners else None
        item = library.list_item(local_id, published_only=True) if library is not None else None
        if item is None:
            return None
        source = _Source(owners[0], item)
        key = owner_id, item["id"]
        document = self._snapshot_metadata(owner_id, source)
        blocks = self._read_indexed_blocks(key, source)
        if blocks is None:
            with self._transaction() as db:
                pending = self._refresh(db, {key: source}, include_related=True, complete=False)
                if not pending:
                    rows = self._snapshot_rows(db, [key])
                    blocks = rows[0][3] if rows else []
            if pending:
                blocks = self._index_pdf(key, source)
        document["blocks"] = blocks
        self.validate_snapshot([document])
        return self._scope(), document

    def _scoped_snapshot(self, item_id, question):
        key = self.catalog.resolve_identity(item_id)
        selected = self.preindex_snapshot(*key) if key is not None else None
        if selected is None:
            raise ServiceError(404, "选中的资料已不存在或未入库。")
        library_scope, document = selected
        evidence_terms = _literal_evidence_terms(
            unicodedata.normalize("NFKC", question[:640]).casefold()
        )
        documents = [document] if document["blocks"] else []
        return {
            "scope": self._candidate_scope(library_scope, documents),
            "library_scope": library_scope,
            "documents": documents,
            "selection": "scope",
            "lexical_evidence_terms": list(evidence_terms),
        }

    @staticmethod
    def _candidate_scope(library_scope, documents):
        # Different shortlists use separate bounded AI cache slots.
        candidate_ids = sorted(document["itemId"] for document in documents)
        return hashlib.sha256(json.dumps([library_scope, candidate_ids]).encode()).hexdigest()

    def _snapshot_selection(self, question, all_sources, require_explicit_contract):
        sources = (
            {key: source for key, source in all_sources.items() if source.is_contract}
            if require_explicit_contract
            else all_sources
        )
        selection = self._selected_sources(question, sources)
        if require_explicit_contract and selection is None:
            selection = "title", set()
        return sources, selection

    def _prepare_hot_snapshot(self, generation, question, require_explicit_contract):
        scan = self._next_scan
        with self._lock:
            if (
                self.catalog.source_generation != generation
                or self._ready_catalog_generation != generation
            ):
                return None
            # Detach before reading. Later arrivals need a fresh scan even if
            # another process publishes without a local notification.
            if scan is self._next_scan:
                self._next_scan = _CatalogScan()
            if scan.sources is None:
                scan.sources = self._sources()
        sources, selection = self._snapshot_selection(
            question, scan.sources, require_explicit_contract
        )
        return scan.sources, sources, selection

    @contextmanager
    def _snapshot_index(self, question, require_explicit_contract):
        generation = self.catalog.source_generation
        if self._ready_catalog_generation == generation:
            try:
                prepared = self._prepare_hot_snapshot(
                    generation, question, require_explicit_contract
                )
                if prepared is not None and self.catalog.source_generation == generation:
                    all_sources, sources, selection = prepared
                    with closing(self.database.connect("search")) as db, db:
                        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                        # Ranking and block reads must see exactly the index this proof checked.
                        if self._matches_index(db, all_sources):
                            yield db, sources, selection
                            return
            except Error as error:
                raise ServiceError(503, _INDEX_UNAVAILABLE) from error
            if self._ready_catalog_generation == generation:
                self._ready_catalog_generation = None

        with self._refreshed_index(include_related=True) as (db, all_sources, generation):
            # The process-local generation only avoids speculative scans after a save.
            # An index miss always refreshes from a new catalog scan under the writer lock.
            sources, selection = self._snapshot_selection(
                question, all_sources, require_explicit_contract
            )
            yield db, sources, selection
        if self.catalog.source_generation == generation:
            self._ready_catalog_generation = generation

    def snapshot(
        self, question: str = "", *, search_terms=(), require_explicit_contract=False, item_id=None
    ) -> dict:
        """Read authorized text for exact selections or ranked query candidates.

        Only library-pinned resources enter this snapshot. Private conversation
        attachments and editor history are never candidates for this snapshot.
        Existing content rows are reused; only changed content is parsed again.
        """
        if item_id is not None:
            return self._scoped_snapshot(item_id, question)
        with self._snapshot_index(question, require_explicit_contract) as (db, sources, selection):
            prefiltered = selection is None and bool(question.strip())
            english = _english_question(question, search_terms) if prefiltered else None
            spoken_recovery = (
                _colloquial_recovery(question) if prefiltered and english is None else ({}, ())
            )
            recovery = (
                _supplemental_queries(question, spoken_recovery)
                if prefiltered and not (english and english[3])
                else []
            )
            keys = sorted(selection[1]) if selection is not None else None
            if english is not None:
                terms, required, reports_only, _ = english
                report_keys = (
                    [
                        key
                        for key, source in sources.items()
                        if source.item.get("documentType") == "report"
                    ]
                    if reports_only
                    else None
                )
                keys = self._qa_candidates(
                    db,
                    terms,
                    recovery,
                    required=required,
                    english=True,
                    source_keys=report_keys,
                )
            elif prefiltered:
                keys = self._qa_candidates(db, _question_terms(question, search_terms), recovery)
            rows = self._snapshot_rows(db, keys)
        html_by_owner = defaultdict(list)
        for owner_id, local_id, _, _ in rows:
            if local_id.startswith("html:") and (owner_id, local_id) in sources:
                html_by_owner[owner_id].append(local_id)
        current_html = {}
        for owner_id, local_ids in html_by_owner.items():
            library = self.catalog._library_for(sources[owner_id, local_ids[0]].owner)
            current_html[owner_id] = (
                library.list_html_items(local_ids) if library is not None else {}
            )

        verified, verified_ids = [], defaultdict(list)
        for owner_id, local_id, revision, blocks in rows:
            key = owner_id, local_id
            if key not in sources:
                continue
            source = sources[key]
            if local_id.startswith("html:"):
                current, published = current_html[owner_id].get(local_id, (None, False))
            else:
                library = self.catalog._library_for(source.owner)
                current = library.list_item(local_id) if library is not None else None
                published = current is not None and self._published(_Source(source.owner, current))
            if current is None:
                continue
            latest = _Source(source.owner, current)
            if (
                not published
                or revision != latest.revision
                or latest.snapshot_revision != source.snapshot_revision
            ):
                raise ServiceError(409, "资料在建立检索快照时已变化，请重新提问。")
            verified.append((owner_id, latest, blocks))
            verified_ids[owner_id].append(latest.item["id"])

        public_ids = {
            owner_id: self.catalog.ids.ids_for(owner_id, local_ids)
            for owner_id, local_ids in verified_ids.items()
        }
        documents, unreadable, html_bindings = [], [], {}
        for owner_id, source, blocks in verified:
            metadata = self._snapshot_metadata(
                owner_id, source, item_id=public_ids[owner_id][source.item["id"]]
            )
            if blocks:
                documents.append({**metadata, "blocks": blocks})
                if source.item["id"].startswith("html:"):
                    html_bindings[metadata["itemId"]] = source.item["id"]
            else:
                unreadable.append({**metadata, "fileType": source.item["fileType"]})
        if documents and len(public_ids) == 1 and len(html_bindings) == len(documents):
            documents = _HtmlCandidates(documents, verified[0][1].owner, html_bindings)
        library_scope = self._scope()
        scope = (
            self._candidate_scope(library_scope, documents) if keys is not None else library_scope
        )
        # Explicit document selection still carries literal terms into passage ranking.
        evidence_terms = english[3] if english else ()
        if selection is not None:
            evidence_terms = _literal_evidence_terms(
                unicodedata.normalize("NFKC", question[:640]).casefold()
            )
        return {
            "scope": scope,
            "library_scope": library_scope,
            "documents": documents,
            "unreadable": unreadable,
            "selection": selection[0] if selection is not None else None,
            "prefiltered": prefiltered,
            "recovery_terms": list(spoken_recovery[0]),
            **({"query_terms": list(english[0])} if english is not None else {}),
            **({"lexical_evidence_terms": list(evidence_terms)} if evidence_terms else {}),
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
            return library.documents.get_library_file(source.file_id)["retained"]
        except FileNotFoundInStore:
            return False

    def contract_scans(self, rules_version: int, *, history=False):
        """Read current findings and hydrate only referenced identities, never file contents."""
        documents = []
        coverage = {"scanned": 0, "unavailable": 0, "pending": 0}
        for owner in self.catalog._owners():
            library = self.catalog._library_for(owner, published_only=True)
            if library is None:
                continue
            counts, matches = RiskScanRepository(library.database, rules_version).read(
                history=history
            )
            for key, value in counts.items():
                coverage[key] += value
            if not matches:
                continue
            metadata = self.published_risk_metadata(
                owner, library, (target.local_id for target in matches)
            )
            for target, findings in matches.items():
                document = metadata[target.local_id]
                if document["version"] != target.version:
                    raise ServiceError(409, "合同版本已更新，请回到 Dashboard 刷新依据。")
                documents.append({**document, "findings": findings})
        if not coverage["pending"]:
            del coverage["pending"]
        return coverage, documents

    def published_risk_metadata(self, owner, library, local_ids):
        """Bind a batch of risk or history rows to their current public contract identities."""
        ids = self.catalog.ids.ids_for(owner["id"], local_ids)
        html = library.list_html_items(ids)
        pdfs = library.published_pdfs(ids)
        metadata = {}
        for local_id, item_id in ids.items():
            if local_id.startswith("html:"):
                item, retained = html.get(local_id, (None, False))
                if not retained:
                    item = None
            else:
                item = pdfs.get(local_id)
            source = _Source(owner, item) if item else None
            if source is None or source.contract_review_version is None:
                raise ServiceError(409, "合同版本已更新，请回到 Dashboard 刷新依据。")
            metadata[local_id] = self._contract_review_metadata(
                owner["id"], source, item_id=item_id
            )
        return metadata

    def published_contract_document(self, item_id: str, version: str) -> dict:
        key = self.catalog.resolve_identity(item_id)
        source = self._current_source(key) if key is not None else None
        if source is None or source.contract_review_version is None or not self._published(source):
            raise ServiceError(404, "找不到这份合同的风险依据。")
        if source.contract_review_version != version:
            raise ServiceError(409, "合同版本已更新，请回到 Dashboard 刷新依据。")
        return self._contract_review_snapshot(key[0], source, self._contract_review_blocks(source))

    def _contract_review_blocks(self, source):
        if not source.is_contract:
            return []
        return self._pdf_blocks(source) if source.is_pdf else self._blocks(source) or []

    def _pdf_blocks(self, source):
        library = self.catalog._library_for(source.owner)
        if library is None:
            return []
        file_id = source.item["sourceId"]
        try:
            return read_pdf_blocks(library.documents.file_path(file_id), file_id)
        except FileNotFoundInStore:
            return []

    def _contract_review_snapshot(self, owner_id, source, blocks):
        return {**self._contract_review_metadata(owner_id, source), "blocks": blocks}

    def _contract_review_metadata(self, owner_id, source, *, item_id=None):
        return {
            **self._snapshot_metadata(owner_id, source, item_id=item_id),
            "ownerId": owner_id,
            "documentId": source.item.get("htmlDocumentId") or source.item["sourceId"],
            "fileType": source.item["fileType"],
            "version": source.contract_review_version,
        }

    def _current_source(self, key):
        owner_id, local_id = key
        owners = self.catalog._owners(owner_id)
        library = self.catalog._library_for(owners[0]) if owners else None
        item = library.list_item(local_id) if library is not None else None
        return _Source(owners[0], item) if item is not None else None

    def validate_snapshot(self, documents) -> None:
        """Recheck the account registry and uncached current library metadata."""
        expected = [(document["itemId"], document["revision"]) for document in documents]
        changed = "引用资料已变化或删除，请重新提问。"
        if isinstance(documents, _HtmlCandidates):
            # The hint can select an open store, never authorize a read. The JOIN
            # proves the original bindings again at every validation boundary.
            owner_id, prefix = documents.owner_id, documents.prefix
            library = self.catalog.cached_library(owner_id, prefix)
            if library is not None:
                rows = self.catalog.ids.registered_html_documents(
                    library.documents, owner_id, documents.bindings
                )
                items = library.html_items_from_rows(rows)
                for item_id, revision in expected:
                    key = documents.bindings.get(item_id) if isinstance(item_id, str) else None
                    current, published = items.get(key, (None, False))
                    if not published or self.preindex_revision(current) != revision:
                        raise ServiceError(409, changed)
                return

        targets = self.catalog.ids.resolve_registered(item_id for item_id, _ in expected)
        by_owner = defaultdict(list)
        for item_id, revision in expected:
            target = targets.get(item_id) if isinstance(item_id, str) else None
            if target is None:
                raise ServiceError(409, changed)
            if isinstance(documents, _HtmlCandidates) and target != (
                documents.owner_id,
                documents.bindings.get(item_id),
                documents.prefix,
            ):
                # A pool eviction must not let a remapped ID pass with an identical revision.
                raise ServiceError(409, changed)
            owner_id, local_id, prefix = target
            by_owner[owner_id, prefix].append((local_id, revision))

        for (owner_id, prefix), items in by_owner.items():
            owner = {"id": owner_id, "storage_prefix": prefix}
            library = self.catalog._library_for(owner)
            if library is None:
                raise ServiceError(409, changed)
            html = library.list_html_items(local_id for local_id, _ in items)
            pdfs = library.published_pdfs(local_id for local_id, _ in items)
            for local_id, revision in items:
                if local_id in pdfs:
                    item = pdfs[local_id]
                elif local_id.startswith("html:"):
                    item, retained = html.get(local_id, (None, False))
                    if not retained:
                        raise ServiceError(409, changed)
                else:
                    item = library.list_item(local_id, published_only=True)
                if item is None or _Source(owner, item).snapshot_revision != revision:
                    raise ServiceError(409, changed)
