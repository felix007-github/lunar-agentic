"""Read-only document capabilities shared by the graph and transport adapters."""

import copy
import math
import unicodedata

from .errors import CatalogValidationError, DocumentNotFoundError

SEARCH_ENGINE = {
    "name": "In-memory BM25",
    "version": 1,
    "tokenizer": "unicode-letters-numbers-private-use",
    "unicodeVersion": unicodedata.unidata_version,
    "normalization": "lowercase-NFD-without-combining-marks",
    "query": "whitespace-separated-literal-phrases-AND",
    "k1": 1.2,
    "b": 0.75,
}


def _tokens(text):
    """Normalize complete words; punctuation separates words, never operators."""
    result, current = [], []
    for character in unicodedata.normalize("NFD", text.lower()):
        category = unicodedata.category(character)
        if category.startswith("M"):
            continue
        if category.startswith(("L", "N")) or category == "Co":
            current.append(character)
        elif current:
            result.append("".join(current))
            current.clear()
    if current:
        result.append("".join(current))
    return tuple(result)


def _phrase_frequency(words, phrase):
    return sum(
        words[index : index + len(phrase)] == phrase
        for index in range(len(words) - len(phrase) + 1)
    )


def _rank(rows, query):
    phrases = [_tokens(part) for part in query.split()]
    if any(not phrase for phrase in phrases):
        return []
    corpus = [_tokens(row["topic"]) for row in rows]
    average = sum(map(len, corpus)) / len(corpus) if corpus else 0
    if not average:
        return []
    frequencies = [
        [_phrase_frequency(words, phrase) for words in corpus] for phrase in phrases
    ]
    weights = [
        max(
            math.log(
                (len(rows) - sum(value > 0 for value in counts) + 0.5)
                / (sum(value > 0 for value in counts) + 0.5)
            ),
            1e-6,
        )
        for counts in frequencies
    ]
    ranked = []
    for index, words in enumerate(corpus):
        counts = [frequency[index] for frequency in frequencies]
        if not all(counts):
            continue
        normalization = SEARCH_ENGINE["k1"] * (
            1 - SEARCH_ENGINE["b"] + SEARCH_ENGINE["b"] * len(words) / average
        )
        score = sum(
            weight * count * (SEARCH_ENGINE["k1"] + 1) / (count + normalization)
            for weight, count in zip(weights, counts)
        )
        ranked.append((-score, index))
    # Stable corpus order resolves ties without a database-generated row id.
    return [rows[index] for _score, index in sorted(ranked)]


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
    """Describe the literal phrase AND expression actually evaluated by search."""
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
        literal_query(query)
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
        selected = _rank(self.rows, query)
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
