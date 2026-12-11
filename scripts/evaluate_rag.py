"""Evaluate Data Bank retrieval on explicit synthetic fixtures, without business data."""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals/data-bank/dataset.json"
REPORT_VERSION = "lunar-rag-evaluation/v1"


def load_dataset(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        data.get("schemaVersion") != "lunar-data-bank-eval/v1"
        or data.get("synthetic") is not True
        or not isinstance(data.get("documents"), list)
        or not isinstance(data.get("cases"), list)
        or not data["cases"]
    ):
        raise ValueError("Expected a nonempty, explicitly synthetic Data Bank evaluation dataset")
    identifiers = [document["itemId"] for document in data["documents"]]
    cases = [case["id"] for case in data["cases"]]
    if len(set(identifiers)) != len(identifiers) or len(set(cases)) != len(cases):
        raise ValueError("Document IDs and case IDs must be unique")
    for case in data["cases"]:
        documents = snapshot_documents(data, case.get("snapshot"))
        by_id = {document["itemId"]: document for document in documents}
        for expected in case["expected"]:
            document = by_id[expected["itemId"]]
            if expected["revision"] != document["revision"] or not set(expected["blockIds"]) <= {
                block["id"] for block in document["blocks"]
            }:
                raise ValueError("Gold evidence does not exist in its selected snapshot")
    return data


def snapshot_documents(dataset: dict, name: str | None = None) -> list[dict]:
    documents = {document["itemId"]: copy.deepcopy(document) for document in dataset["documents"]}
    if name:
        patch = dataset.get("snapshots", {})[name]
        for item_id in patch.get("remove", []):
            documents.pop(item_id)
        for replacement in patch.get("replace", []):
            item_id = replacement["itemId"]
            documents[item_id].update(copy.deepcopy(replacement))
    return list(documents.values())


def _mean(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def retrieval_metrics(case: dict, documents: list[dict], hits: list[dict], limit: int) -> dict:
    current = {document["itemId"]: document for document in documents}
    expected = {
        (item["itemId"], item["revision"], block_id)
        for item in case["expected"]
        for block_id in item["blockIds"]
    }
    expected_documents = {(item[0], item[1]) for item in expected}
    retrieved = set()
    retrieved_documents = set()
    first = None
    invalid = 0
    forbidden = 0
    for rank, hit in enumerate(hits[:limit], 1):
        item_id, revision = hit.get("itemId"), hit.get("revision")
        document = current.get(item_id)
        block_ids = set(hit.get("blockIds", []))
        original = (
            "\n".join(block["text"] for block in document["blocks"] if block["id"] in block_ids)
            if document
            else ""
        )
        text = hit.get("text")
        located = isinstance(text, str) and bool(text) and text in original
        if "startOffset" in hit or "endOffset" in hit:
            start, end = hit.get("startOffset"), hit.get("endOffset")
            located = (
                located
                and type(start) is int
                and type(end) is int
                and 0 <= start < end <= len(original)
                and original[start:end] == text
            )
        if item_id in case.get("forbiddenItemIds", []):
            forbidden += 1
        if (
            document is None
            or revision != document["revision"]
            or not block_ids
            or not block_ids <= {block["id"] for block in document["blocks"]}
            or not located
        ):
            invalid += 1
            continue
        evidence = {(item_id, revision, block_id) for block_id in block_ids}
        retrieved.update(evidence)
        retrieved_documents.add((item_id, revision))
        if first is None and evidence & expected:
            first = rank
    return {
        "recallAtK": len(expected & retrieved) / len(expected) if expected else None,
        "documentRecallAtK": (
            len(expected_documents & retrieved_documents) / len(expected_documents)
            if expected_documents
            else None
        ),
        "reciprocalRank": (1 / first if first else 0.0) if expected else None,
        "invalidHits": invalid,
        "forbiddenHits": forbidden,
        "hitCount": len(hits[:limit]),
    }


def answer_metrics(case: dict, documents: list[dict], retrieval: dict, answer: dict | None) -> dict:
    if answer is None:
        return {"evaluated": False, "reason": "Offline mode does not evaluate model answers"}
    current = {document["itemId"]: document for document in documents}
    hits = {hit["chunkId"]: hit for hit in retrieval.get("hits", [])}
    sources = answer.get("sources", [])
    if not isinstance(sources, list):
        sources = []
    valid = 0
    supported = 0
    for source in sources:
        hit = hits.get(source.get("chunkId"), {})
        item_id = source.get("itemId") or hit.get("itemId")
        document = current.get(item_id)
        revision = source.get("revision") or hit.get("revision")
        block_ids = source.get("blockIds") or hit.get("blockIds", [])
        if (
            document is None
            or revision != document["revision"]
            or not block_ids
            or not set(block_ids) <= {block["id"] for block in document["blocks"]}
        ):
            continue
        valid += 1
        quote = (
            source.get("quote")
            or source.get("locationQuote")
            or source.get("excerpt")
            or source.get("text")
        )
        original = "\n".join(
            block["text"] for block in document["blocks"] if block["id"] in block_ids
        )
        if isinstance(quote, str) and quote.strip() and quote in original:
            supported += 1
    conclusion = answer.get("summary", {}).get("conclusion", "")
    if not isinstance(conclusion, str):
        conclusion = ""
    abstained = not sources and bool(
        re.search(
            r"没有.{0,12}(?:依据|资料|找到)|不足|无法|不支持|未找到|"
            r"no (?:supporting|sufficient|relevant)|cannot|not enough|insufficient",
            conclusion,
            re.IGNORECASE,
        )
    )
    facts = case.get("answerContains", [])
    return {
        "evaluated": True,
        "citationCount": len(sources),
        "validCitations": valid,
        "verbatimSupportedCitations": supported,
        "citationValidityRate": valid / len(sources) if sources else None,
        "verbatimSupportRate": supported / len(sources) if sources else None,
        "abstained": abstained,
        "abstentionCorrect": abstained if case.get("mustAbstain") else None,
        "answerableEvidencePresent": bool(valid) if case.get("expected") else None,
        "expectedFactSubstringMatch": (
            any(fact.casefold() in conclusion.casefold() for fact in facts) if facts else None
        ),
        "semanticFaithfulness": None,
    }


class FixtureEmbeddings:
    """Controlled concept/hash vectors: a ranking fixture, never a learned embedding."""

    def __init__(self, concepts, dimensions=128):
        self.concepts, self.dimensions = concepts, dimensions

    async def embed(self, texts):
        values = []
        for text in texts:
            lowered = text.casefold()
            terms = Counter(re.findall(r"[a-z0-9]+", lowered))
            for index, synonyms in enumerate(self.concepts):
                if any(word.casefold() in lowered for word in synonyms):
                    terms[f"concept:{index}"] += 6
            vector = [0.0] * self.dimensions
            for term, weight in terms.items():
                bucket = int.from_bytes(hashlib.sha256(term.encode()).digest()[:4], "big")
                vector[bucket % self.dimensions] += weight
            values.append(vector)
        return values


class FixtureVectors:
    """Deterministic in-memory vector transport for the production ranking core."""

    def __init__(self):
        self.indexes = {}

    async def stage(self, storage_id, request, vectors):
        self.indexes[storage_id] = list(
            zip((chunk.chunk_id for chunk in request.chunks), vectors, strict=True)
        )

    async def search(self, storage_id, query, limit):
        norm = math.sqrt(sum(value * value for value in query))
        scored = []
        if norm:
            for chunk_id, vector in self.indexes[storage_id]:
                other = math.sqrt(sum(value * value for value in vector))
                similarity = (
                    sum(left * right for left, right in zip(query, vector, strict=True))
                    / norm
                    / other
                    if other
                    else 0
                )
                if similarity > 0:
                    scored.append((-similarity, chunk_id))
        return [chunk_id for _, chunk_id in sorted(scored)[:limit]]

    async def delete(self, storage_id):
        self.indexes.pop(storage_id, None)


async def evaluate(dataset, retrieve, *, limit=8, answer=None, mode="offline", scope=None):
    """Gold labels are used only after retrieval; they never enter either model input."""
    scope = scope or "eval-" + uuid.uuid4().hex
    cases = []
    for case in dataset["cases"]:
        documents = snapshot_documents(dataset, case.get("snapshot"))
        started = time.perf_counter()
        item = {
            "id": case["id"],
            "tags": case.get("tags", []),
            "snapshot": case.get("snapshot", "base"),
        }
        try:
            result = await retrieve(scope, documents, case["query"], limit)
            retrieval_ms = (time.perf_counter() - started) * 1000
            generated = await answer(case["query"], result) if answer else None
            item.update(
                status="completed",
                mode=result.get("mode"),
                retrievalMs=round(retrieval_ms, 3),
                totalMs=round((time.perf_counter() - started) * 1000, 3),
                retrieval=retrieval_metrics(case, documents, result.get("hits", []), limit),
                answer=answer_metrics(case, documents, result, generated),
                retrieved=[
                    {key: hit.get(key) for key in ("itemId", "revision", "blockIds", "rank")}
                    for hit in result.get("hits", [])[:limit]
                ],
            )
        except Exception as error:
            # Keep provider URLs, credentials and raw exception messages out of reports.
            item.update(
                status="error",
                error={"type": type(error).__name__, "code": getattr(error, "code", None)},
                totalMs=round((time.perf_counter() - started) * 1000, 3),
            )
        cases.append(item)
    completed = [case for case in cases if case["status"] == "completed"]
    retrievals = [case["retrieval"] for case in completed]
    answers = [case["answer"] for case in completed if case["answer"].get("evaluated")]
    citation_count = sum(item["citationCount"] for item in answers)
    invalid = sum(item["invalidHits"] for item in retrievals)
    forbidden = sum(item["forbiddenHits"] for item in retrievals)
    return {
        "schemaVersion": REPORT_VERSION,
        "dataset": dataset["id"],
        "synthetic": True,
        "mode": mode,
        "k": limit,
        "scope": scope,
        "generationAttempted": bool(answer),
        "generationEvaluated": bool(answers),
        "semanticQualityEvaluated": False,
        "boundary": (
            "AI retrieval over synthetic authorized snapshots; API authentication, exact-selector "
            "routing and business-data performance are covered separately by integration tests. "
            "Offline vectors are controlled fixtures. Quote matching is not semantic faithfulness."
        ),
        "passed": len(completed) == len(cases) and invalid == 0 and forbidden == 0,
        "metrics": {
            "caseCount": len(cases),
            "completedCases": len(completed),
            "recallAtK": _mean(item["recallAtK"] for item in retrievals),
            "documentRecallAtK": _mean(item["documentRecallAtK"] for item in retrievals),
            "mrr": _mean(item["reciprocalRank"] for item in retrievals),
            "invalidHits": invalid,
            "forbiddenHits": forbidden,
            "citationValidityRate": (
                sum(item["validCitations"] for item in answers) / citation_count
                if citation_count
                else None
            ),
            "verbatimSupportRate": (
                sum(item["verbatimSupportedCitations"] for item in answers) / citation_count
                if citation_count
                else None
            ),
            "unanswerableAbstentionAccuracy": _mean(item["abstentionCorrect"] for item in answers),
            "answerableEvidenceRate": _mean(item["answerableEvidencePresent"] for item in answers),
            "expectedFactSubstringMatchRate": _mean(
                item["expectedFactSubstringMatch"] for item in answers
            ),
            "meanRetrievalMs": _mean(item["retrievalMs"] for item in completed),
            "meanTotalMs": _mean(item["totalMs"] for item in cases),
        },
        "cases": cases,
    }


async def run(dataset, *, mode, limit, lexical_only=False, rpc_timeout=15):
    if mode == "live":
        from lunar_ai.client import AIClient

        failure, client = None, None
        try:
            client = AIClient(timeout=rpc_timeout)
            client = client.bind(await client.identity("search"))
        except Exception as error:
            failure = error

        async def retrieve(scope, documents, query, count):
            nonlocal failure
            if failure is not None:
                raise failure
            try:
                return await client.call(
                    "search.library_retrieve",
                    {"scope": scope, "documents": documents, "query": query, "limit": count},
                )
            except Exception as error:
                failure = error
                raise

        async def answer(question, retrieval):
            nonlocal failure
            try:
                return await client.call(
                    "search.library_answer", {"question": question, "retrieval": retrieval}
                )
            except Exception as error:
                failure = error
                raise

        report = await evaluate(dataset, retrieve, limit=limit, answer=answer, mode="live")
        if failure is not None:
            report.update(
                status="blocked",
                blockedReason={
                    "type": type(failure).__name__,
                    "code": getattr(failure, "code", None),
                },
            )
        return report
    from lunar_ai.services.search.library_retrieval import DataBankRetrieval

    engine = (
        DataBankRetrieval()
        if lexical_only
        else DataBankRetrieval(
            embeddings=FixtureEmbeddings(dataset.get("controlledConcepts", [])),
            vectors=FixtureVectors(),
            namespace="evaluation-controlled-vectors-v1",
        )
    )
    return await evaluate(
        dataset,
        engine.retrieve,
        limit=limit,
        mode="offline-lexical" if lexical_only else "offline-controlled-vectors",
    )


def _ai_environment():
    if importlib.util.find_spec("lunar_ai") is not None:
        return None
    executable = (
        ROOT
        / "services/lunar-ai/.venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not executable.is_file():
        raise ValueError("AI dependencies are missing. Run uv run --locked scripts/setup.py first")
    return executable


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--lexical-only", action="store_true", help="Offline lexical baseline")
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--output", type=Path, help="Write a JSON report to this path")
    parser.add_argument(
        "--min-recall", type=float, default=0.65, help="Evidence Recall@K gate (0.65)"
    )
    parser.add_argument("--min-mrr", type=float, default=0.65, help="Evidence MRR gate (0.65)")
    parser.add_argument(
        "--min-answer-coverage",
        type=float,
        default=0.65,
        help="Live answerable questions with valid citations gate (0.65)",
    )
    parser.add_argument(
        "--timeout", type=float, default=15, help="Live RPC timeout in seconds (15)"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.k <= 50:
        parser.error("--k must be between 1 and 50")
    for value in (args.min_recall, args.min_mrr, args.min_answer_coverage):
        if value is not None and (not math.isfinite(value) or not 0 <= value <= 1):
            parser.error("Metric thresholds must be finite numbers between 0 and 1")
    if args.lexical_only and args.mode != "offline":
        parser.error("--lexical-only is available only in offline mode")
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 300:
        parser.error("--timeout must be a finite number greater than 0 and at most 300")
    try:
        dataset = load_dataset(args.dataset)
        executable = _ai_environment()
        if executable is not None:
            arguments = sys.argv[1:] if argv is None else argv
            return subprocess.run(
                [str(executable), "-I", "-B", str(Path(__file__).resolve()), *arguments],
                check=False,
            ).returncode
        report = asyncio.run(
            run(
                dataset,
                mode=args.mode,
                limit=args.k,
                lexical_only=args.lexical_only,
                rpc_timeout=args.timeout,
            )
        )
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
        parser.error(f"Cannot run RAG evaluation ({type(error).__name__})")
    for argument, metric in ((args.min_recall, "recallAtK"), (args.min_mrr, "mrr")):
        if argument is not None:
            value = report["metrics"][metric]
            report["passed"] = report["passed"] and value is not None and value >= argument
    if args.mode == "live":
        measures = report["metrics"]
        for metric in ("citationValidityRate", "verbatimSupportRate"):
            value = measures[metric]
            report["passed"] = report["passed"] and value is not None and value == 1
        refusal = measures["unanswerableAbstentionAccuracy"]
        if any(case.get("mustAbstain") for case in dataset["cases"]):
            report["passed"] = report["passed"] and refusal == 1
        coverage = measures["answerableEvidenceRate"]
        report["passed"] = (
            report["passed"] and coverage is not None and coverage >= args.min_answer_coverage
        )
    report["gates"] = {
        "minRecallAtK": args.min_recall,
        "minMRR": args.min_mrr,
        "minLiveAnswerCoverage": args.min_answer_coverage if args.mode == "live" else None,
        "noInvalidOrForbiddenHits": True,
        "liveCitationsMustBeValidAndVerbatim": args.mode == "live",
        "liveUnanswerableQuestionsMustAbstain": args.mode == "live",
    }
    output = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
        print(f"RAG evaluation report: {args.output}")
        print(
            json.dumps(
                {
                    "passed": report["passed"],
                    "status": report.get("status", "completed"),
                    **report["metrics"],
                },
                ensure_ascii=True,
            )
        )
    else:
        print(output, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
