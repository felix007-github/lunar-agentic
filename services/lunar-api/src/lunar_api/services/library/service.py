"""User-owned Data Bank pairs review files and keeps real reference sources distinct."""

from __future__ import annotations

import json
import re
import unicodedata
from contextlib import closing
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Literal, get_args

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import (
    FileNotFoundInStore,
    InvalidHtml,
    ReviewCaseNotFound,
)
from lunar_api.storage.database import table_columns
from lunar_api.storage.migrations import apply_migrations, register

_SCHEMA = """
CREATE TABLE IF NOT EXISTS library_references (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    intake_source TEXT
);
ALTER TABLE library_references
    ADD COLUMN IF NOT EXISTS display_name TEXT,
    ADD COLUMN IF NOT EXISTS intake_source TEXT;
"""

register("documents", 3, _SCHEMA)
_LAST_MODIFIED_SCHEMA = """
ALTER TABLE library_references
    ADD COLUMN IF NOT EXISTS last_modified_at TEXT,
    ADD COLUMN IF NOT EXISTS last_modified_by TEXT;
"""
register("documents", 8, _LAST_MODIFIED_SCHEMA)
_IDENTIFIER = re.compile(r"(file|review|reference):([0-9a-f]{32}|[0-9a-f]{64})\Z")
DocumentType = Literal["law", "case", "contract", "report", "business", "other"]
DocumentTypeFilter = DocumentType | Literal["uncategorized"]
IntakeSource = Literal["manual_upload", "existing_sync", "search_import"]
IntakeSourceFilter = IntakeSource | Literal["unrecorded"]


def _now():
    return datetime.now(UTC).isoformat()


def _not_found():
    return ServiceError(404, "资料不存在。")


def _provenance(row):
    row = dict(row)
    return {
        "uploaderName": (row.get("uploader_name") or "").strip() or "原始文档",
        "documentType": row.get("document_type"),
        "intakeSource": row.get("intake_source"),
        "lastModifiedAt": row.get("last_modified_at"),
        "lastModifiedBy": row.get("last_modified_by"),
    }


def _rename_title(value):
    if not isinstance(value, str):
        raise ServiceError(422, "资料名称必须是文字。")
    if any(unicodedata.category(character) == "Cc" for character in value):
        raise ServiceError(422, "资料名称不能包含控制字符。")
    title = value.strip()
    if not 1 <= len(title) <= 180 or title in {".", ".."} or "/" in title or "\\" in title:
        raise ServiceError(422, "请输入 1–180 个字符的资料名称，不能包含路径分隔符。")
    return title


def _download_name(title, original):
    suffix = PurePath(original).suffix
    stem = re.sub(r"\.(?:pdf|html?|txt)$", "", title, flags=re.IGNORECASE)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", stem).strip().rstrip(". ")
    return (stem or "document") + suffix


class LibraryService:
    def __init__(self, documents, *, initialize: bool = True):
        self.documents = documents
        self.database = documents.database
        if initialize:
            apply_migrations(self.database, "documents")
            with closing(self._connect()) as db, db:
                columns = table_columns(db, "library_references")
                if not {"display_name", "intake_source"} <= columns:
                    db.executescript(_SCHEMA)
                if not {"last_modified_at", "last_modified_by"} <= columns:
                    db.executescript(_LAST_MODIFIED_SCHEMA)

    def _connect(self):
        return self.database.connect("documents", mapping_rows=True)

    @staticmethod
    def _file_item(row):
        item = {
            "id": "file:" + row["id"],
            "source": "file",
            "sourceId": row["id"],
            "title": row.get("display_name") or row["filename"],
            "filename": row["filename"],
            "fileType": row["file_type"],
            "size": row["size"],
            "createdAt": row["created_at"],
            "updatedAt": row.get("update_at") or row["created_at"],
            "canDelete": not bool(row.get("review_case_id")),
        } | _provenance(row)
        if row.get("review_case_id"):
            item["reviewCaseId"] = row["review_case_id"]
        return item

    @staticmethod
    def _review_file_ids(case):
        return tuple(file_id for file_id in (case["pdf_file_id"], case["html_file_id"]) if file_id)

    @staticmethod
    def _format_review_item(case, files):
        pdf = case["pdf_file_id"] is not None
        html = files[-1]
        default_title = files[0]["filename"].rsplit(".", 1)[0] if pdf else html["title"]
        return {
            "id": "review:" + case["id"],
            "source": "file",
            "sourceId": case["id"],
            "title": case.get("display_name") or default_title,
            "filename": html["filename"],
            "fileType": "application/vnd.lunar.review" if pdf else "text/html",
            "size": sum(file["size"] for file in files),
            "createdAt": case["created_at"],
            "updatedAt": case["update_at"] or case["created_at"],
            "canDelete": False,
            "reviewCaseId": case["id"],
            "htmlVersion": case["html_version"],
            "files": [
                {key: file[key] for key in ("id", "sourceId", "filename", "fileType", "size")}
                for file in files
            ],
        } | _provenance(case)

    def _file_items(self):
        rows = self.documents.list_files()
        by_id = {row["id"]: row for row in rows}
        items, grouped = [], set()
        page = 1
        while True:
            cases, total = self.documents.list_review_cases(page=page, size=100)
            for case in cases:
                identifiers = self._review_file_ids(case)
                if not all(identifier in by_id for identifier in identifiers):
                    continue
                files = [self._file_item(by_id[identifier]) for identifier in identifiers]
                items.append(self._format_review_item(case, files))
                grouped.update(identifiers)
                if case.get("original_html_file_id"):
                    grouped.add(case["original_html_file_id"])
            if page * 100 >= total:
                break
            page += 1
        items.extend(self._file_item(row) for row in rows if row["id"] not in grouped)
        return items

    @staticmethod
    def _reference_item(row, *, size=None):
        metadata = json.loads(row["metadata_json"])
        return {
            "id": "reference:" + row["id"],
            "source": "reference",
            "sourceId": row["source_id"],
            "title": row["display_name"] or row["title"],
            "filename": row["source_id"] + ".txt",
            "fileType": "text/plain",
            "size": len(row["content"].encode("utf-8")) if size is None else size,
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "synthetic": metadata["synthetic"],
            "sources": [
                {"sourceId": row["source_id"], "title": row["title"]}
                | {key: metadata[key] for key in ("jurisdiction", "year", "topic", "synthetic")}
            ],
            "canDelete": True,
        } | _provenance(row)

    def _reference_items(self):
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM library_references ORDER BY created_at,id").fetchall()
        return [
            self._reference_item(row)
            for row in rows
            if json.loads(row["metadata_json"])["synthetic"] is False
        ]

    @staticmethod
    def _searchable(item):
        fields = [item["title"], item["sourceId"], item["filename"]]
        for file in item.get("files", []):
            fields.extend((file["filename"], file["sourceId"]))
        for origin in item.get("sources", []):
            fields.extend(str(origin[key]) for key in ("title", "sourceId", "jurisdiction", "year"))
        return " ".join(fields).casefold()

    def list(self, *, item_id: str = "", **query):
        if identifier := item_id.strip():
            item = self.list_item(identifier)
            return self.project(
                [item] if item is not None else [], include_uploader_names=False, **query
            )
        return self.project(self._file_items() + self._reference_items(), **query)

    def list_item(self, identifier):
        """Look up metadata for one visible listing row by its exact local identifier."""
        try:
            source, local_id = self._identity(identifier, allow_alias=False)
            if source == "file":
                row = self.documents.get_library_file(local_id)
                return None if row.get("review_case_id") else self._file_item(row)
            if source == "review":
                return self._review_item(local_id)
        except FileNotFoundInStore:
            return None
        except ServiceError as exc:
            if exc.status != 404:
                raise
            return None
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, source_id, title, display_name, metadata_json, created_at, updated_at, "
                "intake_source, last_modified_at, last_modified_by, "
                "octet_length(content) AS content_size "
                "FROM library_references WHERE id=?",
                (local_id,),
            ).fetchone()
        if row is None or json.loads(row["metadata_json"])["synthetic"] is not False:
            return None
        return self._reference_item(row, size=row["content_size"])

    @classmethod
    def project(
        cls,
        items,
        *,
        page=1,
        size=10,
        q="",
        source="all",
        title="",
        uploader="",
        uploader_name: str | list[str] | None = None,
        document_type: DocumentTypeFilter | list[DocumentTypeFilter] | None = None,
        intake_source: list[IntakeSourceFilter] | None = None,
        include_uploader_names=True,
    ):
        counts = {
            kind: sum(item["source"] == kind for item in items) for kind in ("file", "reference")
        }
        query = q.strip().casefold()
        title_query = title.strip().casefold()
        uploader_query = uploader.strip().casefold()
        uploader_filters = (
            (uploader_name,) if isinstance(uploader_name, str) else uploader_name or ()
        )
        selected_uploaders = {name.strip() for name in uploader_filters} - {""}
        type_filters = (document_type,) if isinstance(document_type, str) else document_type or ()
        selected_types = {None if value == "uncategorized" else value for value in type_filters}
        selected_intakes = {
            None if value == "unrecorded" else value for value in intake_source or ()
        }
        selected = [
            item
            for item in items
            if (source == "all" or item["source"] == source)
            and (not query or query in cls._searchable(item))
            and (not title_query or title_query in (item["title"] or item["filename"]).casefold())
            and (not uploader_query or uploader_query in item["uploaderName"].casefold())
            and (not selected_uploaders or item["uploaderName"] in selected_uploaders)
            and (not selected_types or item["documentType"] in selected_types)
            and (not selected_intakes or item["intakeSource"] in selected_intakes)
        ]
        selected.sort(
            key=lambda item: (item.get("lastModifiedAt") or item["updatedAt"], item["id"]),
            reverse=True,
        )
        offset = (page - 1) * size
        result = {
            "items": selected[offset : offset + size],
            "total": len(selected),
            "page": page,
            "size": size,
            "counts": counts,
        }
        if include_uploader_names:
            result["uploaderNames"] = sorted(
                {item["uploaderName"] for item in items}, key=lambda name: (name.casefold(), name)
            )
        return result

    def _identity(self, identifier, *, allow_alias=True):
        match = _IDENTIFIER.fullmatch(identifier)
        if not match:
            raise _not_found()
        source, local_id = match.groups()
        if len(local_id) != (32 if source == "review" else 64):
            raise _not_found()
        if (
            allow_alias
            and source == "file"
            and (case_id := self.documents.missing_html_alias(local_id))
        ):
            return "review", case_id
        return source, local_id

    def resolve(self, identifier, *, for_download=False):
        source, local_id = self._identity(identifier)
        if source == "file":
            row = next((row for row in self.documents.list_files() if row["id"] == local_id), None)
            if row is None:
                raise _not_found()
            try:
                content = self.documents.file_path(local_id).read_bytes()
            except (FileNotFoundInStore, FileNotFoundError):
                raise _not_found() from None
            item = self._file_item(row)
            if for_download and row.get("display_name"):
                item["filename"] = _download_name(row["display_name"], row["filename"])
            return item, content
        if source == "review":
            review = self._review_item(local_id)
            html = next(file for file in review["files"] if file["fileType"] == "text/html")
            item, content = self.resolve(html["id"])
            if for_download:
                try:
                    case = self.documents.get_review_case(local_id)
                except ReviewCaseNotFound:
                    raise _not_found() from None
                if case.get("display_name"):
                    item["filename"] = _download_name(case["display_name"], item["filename"])
            return item, content
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM library_references WHERE id=?", (local_id,)).fetchone()
        if row is None:
            raise _not_found()
        item = self._reference_item(row)
        if for_download and row["display_name"]:
            item["filename"] = _download_name(row["display_name"], item["filename"])
        return item, row["content"].encode("utf-8")

    def rename(self, identifier, title, *, modifier_username=None):
        title = _rename_title(title)
        source, local_id = self._identity(identifier)
        if source == "file":
            self.documents.rename_library_file(local_id, title, modifier_username=modifier_username)
        elif source == "review":
            try:
                self.documents.rename_review_case(
                    local_id, title, modifier_username=modifier_username
                )
            except ReviewCaseNotFound:
                raise _not_found() from None
        else:
            with closing(self._connect()) as db, db:
                db.begin_write()
                if not db.execute(
                    "SELECT id FROM library_references WHERE id=?", (local_id,)
                ).fetchone():
                    raise _not_found()
                db.execute(
                    "UPDATE library_references SET display_name=?, "
                    "last_modified_at=CASE WHEN COALESCE(display_name,title)<>? "
                    "THEN ? ELSE last_modified_at END, "
                    "last_modified_by=CASE WHEN COALESCE(display_name,title)<>? "
                    "THEN ? ELSE last_modified_by END WHERE id=?",
                    (title, title, _now(), title, modifier_username, local_id),
                )
        return self.detail(identifier)["item"]

    def _review_item(self, local_id):
        try:
            case = self.documents.get_review_case(local_id)
            files = [
                self._file_item(self.documents.get_library_file(file_id))
                for file_id in self._review_file_ids(case)
            ]
        except (FileNotFoundInStore, ReviewCaseNotFound):
            raise _not_found() from None
        return self._format_review_item(case, files)

    def open_html_review(self, identifier):
        source, local_id = self._identity(identifier)
        try:
            if source == "review":
                case_id = self.documents.get_review_case(local_id)["id"]
            elif source == "file":
                file = self.documents.get_library_file(local_id)
                if file["file_type"] != "text/html":
                    raise ServiceError(400, "只有 HTML 资料可以编辑。")
                case_id = file["review_case_id"] or self.documents.open_html_review(local_id)["id"]
            else:
                raise ServiceError(400, "只有 HTML 资料可以编辑。")
        except (FileNotFoundInStore, ReviewCaseNotFound):
            raise _not_found() from None
        except ValueError as exc:
            raise ServiceError(400, str(exc)) from None
        return {"reviewCaseId": case_id, "itemId": "review:" + case_id}

    def _edit_lease_case_id(self, identifier, *, acquire):
        source, local_id = self._identity(identifier)
        if acquire and identifier != f"review:{local_id}":
            raise ServiceError(400, "请打开 HTML 审阅案例后获取编辑权限。")
        if source == "review":
            return local_id
        if source != "file":
            raise ServiceError(400, "只有 HTML 资料可以查询编辑状态。")
        file = self.documents.get_library_file(local_id)
        if file["file_type"] != "text/html":
            raise ServiceError(400, "只有 HTML 资料可以查询编辑状态。")
        return file["review_case_id"]

    def review_edit_watch(self, identifier):
        try:
            case_id = self._edit_lease_case_id(identifier, acquire=False)
            return self.documents.review_edit_watch(case_id) if case_id is not None else None
        except (FileNotFoundInStore, ReviewCaseNotFound):
            raise _not_found() from None

    def edit_lease(self, identifier, *, actor, lease_id, acquire, renew_only=False):
        try:
            case_id = self._edit_lease_case_id(identifier, acquire=acquire)
            if case_id is None:
                return {"acquired": False, "editor": None, "version": None}
            return self.documents.edit_lease(
                case_id,
                actor_id=actor["id"],
                display_name=actor["displayName"],
                lease_id=lease_id,
                acquire=acquire,
                renew_only=renew_only,
            )
        except (FileNotFoundInStore, ReviewCaseNotFound):
            raise _not_found() from None

    def release_edit_lease(self, identifier, *, actor, lease_id):
        source, case_id = self._identity(identifier)
        if source == "review":
            self.documents.release_edit_lease(case_id, actor_id=actor["id"], lease_id=lease_id)

    def update_review_html(
        self,
        identifier,
        html,
        *,
        expected_version,
        lease_id=None,
        actor_id=None,
        modifier_username=None,
    ):
        source, case_id = self._identity(identifier)
        if source != "review":
            raise ServiceError(400, "请打开 HTML 审阅案例后保存。")
        try:
            case = self.documents.update_review_case_html(
                case_id,
                html,
                expected_version=expected_version,
                lease_id=lease_id,
                actor_id=actor_id,
                modifier_username=modifier_username,
            )
        except ReviewCaseNotFound:
            raise _not_found() from None
        except InvalidHtml as exc:
            raise ServiceError(400, str(exc)) from None
        return {
            "item": self._format_review_item(case, [self._file_item(row) for row in case["files"]]),
            "content": case["html"],
        }

    def detail(self, identifier):
        source, local_id = self._identity(identifier)
        if source == "review":
            try:
                case = self.documents.get_review_case_document(local_id)
            except ReviewCaseNotFound:
                raise _not_found() from None
            return {
                "item": self._format_review_item(
                    case, [self._file_item(row) for row in case["files"]]
                ),
                "content": case["html"],
            }
        if source == "file":
            row = next((row for row in self.documents.list_files() if row["id"] == local_id), None)
            if row is None:
                raise _not_found()
            if row["file_type"] == "application/pdf":
                return {"item": self._file_item(row), "content": None}
        item, content = self.resolve(identifier)
        return {
            "item": item,
            "content": None
            if item["fileType"] == "application/pdf"
            else content.decode("utf-8", errors="replace"),
        }

    def delete(self, identifier):
        source, local_id = self._identity(identifier)
        if source == "review":
            self.detail(identifier)
            raise ServiceError(409, "资料仍关联审阅案例，请通过删除审阅案例解除关联。")
        if source == "file":
            self.documents.delete_library_file(local_id)
            return
        with closing(self._connect()) as db, db:
            db.begin_write()
            if not db.execute(
                "SELECT id FROM library_references WHERE id=?", (local_id,)
            ).fetchone():
                raise _not_found()
            db.execute("DELETE FROM library_references WHERE id=?", (local_id,))

    def delete_review(self, identifier):
        """Deleting a Data Bank review retains even legacy, previously temporary files."""
        try:
            self.documents.delete_review_case(identifier, retain_files=True)
        except ReviewCaseNotFound:
            raise ServiceError(404, "审阅案例不存在。") from None

    def upload(self, uploads, document_type: DocumentType, *, uploader=None):
        if document_type not in get_args(DocumentType):
            raise ServiceError(422, "请选择有效的文档类型。")
        uploader = uploader or {}
        metadata = {
            "uploader_id": uploader.get("id"),
            "uploader_name": uploader.get("displayName") or uploader.get("username"),
            "document_type": document_type,
            "intake_source": "manual_upload",
        }
        accepted, skipped = [], []
        for filename, file_type, data in uploads:
            try:
                row, _ = self.documents.save_file(
                    filename,
                    file_type,
                    data,
                    retain=True,
                    library_metadata=metadata,
                    modifier_username=uploader.get("username"),
                )
            except ValueError:
                skipped.append({"filename": filename, "reason": "HTML 内容无效，未导入。"})
                continue
            accepted.append(row)
        pdfs = [row for row in accepted if row["file_type"] == "application/pdf"]
        htmls = [row for row in accepted if row["file_type"] == "text/html"]
        case = None
        if len(pdfs) == len(htmls) == 1:
            case = self.documents.create_review_case(
                pdfs[0]["id"],
                htmls[0]["id"],
                reuse_existing=True,
                library_metadata=metadata,
                modifier_username=uploader.get("username"),
            )
        identifiers = {row["id"] for row in accepted}
        items = [
            item
            for item in self._file_items()
            if item["sourceId"] in identifiers
            or any(file["sourceId"] in identifiers for file in item.get("files", []))
        ]
        result = {"items": items, "skipped": skipped}
        if case:
            result["reviewCaseId"] = case["id"]
        return result

    async def import_existing(self):
        files = await run_blocking(self.documents.retain_all_files)
        return {"files": files, "references": 0, "skippedSynthetic": 0, "warnings": []}
