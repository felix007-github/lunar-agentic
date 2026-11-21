"""Read-only document capabilities shared by the graph and transport adapters."""

import copy
import sqlite3
from contextlib import closing

from .errors import CatalogValidationError, DocumentNotFoundError


def documents():
    rows = []
    for topic, word in (("delivery", "交付"), ("payment", "付款")):
        for index, state, year in (
            (1, "加州", 2021),
            (2, "加州", 2022),
            (3, "纽约州", 2025),
            (4, "纽约州", 2023),
            (5, "新泽西州", 2024),
        ):
            # Equal keyword frequency makes the unconstrained baseline return the earlier CA rows.
            rows.append(
                {
                    "id": f"DEMO-{topic.upper()}-{index}",
                    "title": f"合成合同{word}资料 {index}",
                    "jurisdiction": state,
                    "year": year,
                    "topic": f"合同 {word}",
                    "text": f"合同{word}争议资料。该合成记录讨论{word}约定、沟通记录及证据核对。内容仅为工具执行演示，不对应真实案件或法律结论。",
                    "synthetic": True,
                }
            )
    return rows


def literal_query(query):
    """Interpret whitespace-separated keywords as literals, never FTS operators."""
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 500
        or "\x00" in query
    ):
        raise CatalogValidationError("查询需为 1—500 字符的非空关键词。")
    return " AND ".join('"' + token.replace('"', '""') + '"' for token in query.split())


class DocumentCatalog:
    def __init__(self, rows=None):
        self.rows = documents() if rows is None else rows

    def search(self, query, *, jurisdiction=None, year_from=0, limit=2):
        expression = literal_query(query)
        if jurisdiction is not None and (
            not isinstance(jurisdiction, str)
            or not jurisdiction.strip()
            or len(jurisdiction) > 80
        ):
            raise CatalogValidationError("地区需为不超过 80 字符的非空文本。")
        if type(year_from) is not int or not 0 <= year_from <= 2100:
            raise CatalogValidationError("起始年份需为 0—2100 的整数。")
        if type(limit) is not int or not 1 <= limit <= 10:
            raise CatalogValidationError("资料数量需为 1—10 的整数。")
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE VIRTUAL TABLE docs USING fts5(doc_id UNINDEXED, content)"
            )
            db.executemany(
                "INSERT INTO docs VALUES (?,?)",
                [(row["id"], row["topic"]) for row in self.rows],
            )
            identifiers = [
                row[0]
                for row in db.execute(
                    "SELECT doc_id FROM docs WHERE docs MATCH ? ORDER BY bm25(docs),rowid",
                    (expression,),
                )
            ]
        selected = [
            next(row for row in self.rows if row["id"] == identifier)
            for identifier in identifiers
        ]
        selected = [
            row
            for row in selected
            if row["year"] >= year_from
            and (jurisdiction is None or row["jurisdiction"] == jurisdiction)
        ]
        return copy.deepcopy(selected[:limit])

    def get(self, document_id):
        if not isinstance(document_id, str) or not document_id.strip():
            raise CatalogValidationError("资料编号需为非空文本。")
        document = next((row for row in self.rows if row["id"] == document_id), None)
        if document is None:
            raise DocumentNotFoundError("资料不存在。")
        return copy.deepcopy(document)

    def open(self, document_ids):
        if not isinstance(document_ids, (list, tuple)):
            raise CatalogValidationError("资料编号需为有序列表。")
        return [self.get(identifier) for identifier in document_ids]
