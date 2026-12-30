"""Check the eight local Data Bank acceptance cases against their original HTML."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Claim:
    id: str
    document: str
    section: str
    terms: tuple[str, ...]
    answer_extra: str = ""
    row_anchor: str = ""


_DAYS = {10: r"(?:10|十)个?工作日", 15: r"(?:15|十五)个?工作日"}
_PAYMENT_SECTION = "第四条"
_PAYMENT_TERMS = ("证明材料", "结算文件", "核对", "支付|付款")

_CLAIMS = {
    "C1": (
        Claim(
            "software-deliverables",
            "software",
            "第二条",
            (
                "数据库(?:变更|迁移)脚本",
                "接口说明|接口文档",
                "部署手册",
                "管理员.{0,8}(?:说明|手册)",
            ),
        ),
        Claim(
            "review-role-and-record",
            "review",
            "二、",
            (
                "审阅人",
                "(?:比对|对照|核对)原文",
                "结构",
                "引用",
                "记录问题|问题.{0,5}记录",
                "结论",
                "问题清单",
                "审阅意见",
            ),
            row_anchor="审阅人",
        ),
    ),
    "C2": (
        Claim(
            "recovery-workflow",
            "incident",
            "七、",
            (
                "新上传.{0,20}(?:文件|样本)|新.{0,20}(?:文件|样本).{0,15}上传",
                "上传.{0,30}列表.{0,30}下载.{0,30}审阅.{0,30}保存",
                "重新打开",
                "核对|检查|验证",
            ),
        ),
        Claim(
            "edit-version",
            "editing-research",
            "七、",
            ("应用.{0,12}前", "重新.{0,10}(?:核对|检查|验证|校验|确认)", "文档版本"),
        ),
    ),
    "P1": (
        Claim(
            "acceptance-payment-row",
            "software",
            _PAYMENT_SECTION,
            ("项目验收", "30%|百分之三十", "24万|二十四万|240,?000", "双方验收确认单"),
            row_anchor="项目验收",
        ),
        Claim(
            "payment-deadline",
            "software",
            _PAYMENT_SECTION,
            (*_PAYMENT_TERMS, _DAYS[10]),
        ),
        Claim(
            "undisputed-payment",
            "software",
            _PAYMENT_SECTION,
            ("无争议", "(?:按|按照).{0,8}原.{0,8}节点"),
        ),
    ),
    "P2": (
        Claim(
            "joint-payment-conditions",
            "asset",
            "第十一条",
            ("验收通过|通过验收", "结算文件", "付款|支付"),
            r"不符合|未满足|不满足|尚未.{0,8}满足|不能.{0,8}(?:付款|支付)|不可以|不得.{0,8}(?:付款|支付)",
        ),
        Claim(
            "incomplete-materials",
            "asset",
            "第十一条",
            ("缺项|缺失", "负责人员|责任人|负责人", "双方确认", "补齐|补全|补充"),
        ),
    ),
    "N1": (),
    "N2": (),
    "V1": (
        Claim(
            "previous-payment-deadline",
            "software",
            _PAYMENT_SECTION,
            (*_PAYMENT_TERMS, _DAYS[10]),
        ),
    ),
    "V2": (
        Claim(
            "current-payment-deadline",
            "software",
            _PAYMENT_SECTION,
            (*_PAYMENT_TERMS, _DAYS[15]),
        ),
    ),
}
BUSINESS_CASE_IDS = tuple(_CLAIMS)

_MODES = {"lexical", "hybrid", "pageindex"}
_SPECIALIZED = {"search.contract_answer": "contract", "search.document_answer": "document"}
_REFUSAL = re.compile(
    r"没有找到|未找到|未见|未提供|没有.{0,8}(?:依据|记录)|依据不足|资料不足|"
    r"无法.{0,12}(?:确认|确定|回答|核实|查证|判断|给出)|不足以.{0,8}(?:确认|回答)"
)
_CONCRETE_VALUE = re.compile(
    r"[0-9]+(?:年|月|日|元|%|万元|小时)|[一二三四五六七八九十百千]+(?:元|万元|月[一二三四五六七八九十])"
    r"|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|(?:编号|回单号)[为是:][a-zA-Z0-9-]+"
)


def _key(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def _matches(text, terms):
    text = _key(text)
    return all(re.search(term, text) for term in terms)


def _read_original(html):
    # Reparse the local fixture instead of trusting either the cited text or the tool's
    # self-evaluation. Imported on demand so offline evaluation needs no API package.
    from lunar_api.common.citation_html import index_html

    index = index_html(html, include_citations=True, include_table_evidence=True)
    blocks = {}
    section = body_section = ""
    for block in index.blocks:
        if block.heading:
            section = block.text
            if not block.supplemental:
                body_section = section
        blocks[block.id] = (block.text, section if block.supplemental else body_section)
    return blocks, index.table_evidence


def _retrieval(case, result):
    summary = result.get("retrieval") or {}
    retrieve = [row for row in case.get("rpc", []) if row["operation"] == "search.library_retrieve"]
    answer = [row for row in case.get("rpc", []) if row["operation"] == "search.library_answer"]
    if summary.get("mode") in _MODES:
        actual = summary["mode"]
        relevant_rpc = retrieve[-1] if retrieve else {}
        consistent = relevant_rpc.get("mode") == actual and relevant_rpc.get(
            "vectorCoverage"
        ) == summary.get("vectorCoverage")
        evidence = answer[-1].get("answerEvidence", []) if answer else []
    else:
        specialized = [
            row
            for row in case.get("rpc", [])
            if row["operation"] in _SPECIALIZED and row.get("httpStatus") == 200
        ]
        relevant_rpc = specialized[-1] if specialized else {}
        actual = _SPECIALIZED.get(relevant_rpc.get("operation"))
        consistent = actual is not None
        evidence = []
    attempts = [
        {
            "operation": row["operation"],
            "requestedMode": row.get("strategy", "auto")
            if row["operation"] == "search.library_retrieve"
            else _SPECIALIZED[row["operation"]],
            "actualMode": row.get("mode") or _SPECIALIZED.get(row["operation"]),
            "httpStatus": row.get("httpStatus"),
            "fallbackReason": row.get("fallbackReason"),
            "vectorCoverage": row.get("vectorCoverage"),
            "vectorFallbackReason": row.get("vectorFallbackReason"),
        }
        for row in case.get("rpc", [])
        if row["operation"] == "search.library_retrieve" or row["operation"] in _SPECIALIZED
    ]
    return (
        {
            "actualMode": actual,
            "attempts": attempts,
            "fallbackReason": summary.get("fallbackReason"),
            "vectorCoverage": summary.get("vectorCoverage", relevant_rpc.get("vectorCoverage")),
            "vectorFallbackReason": summary.get(
                "vectorFallbackReason", relevant_rpc.get("vectorFallbackReason")
            ),
            "modeConsistent": consistent,
        },
        relevant_rpc.get("candidates", []),
        evidence,
    )


def _candidate_check(claims, candidates, catalog, ids, revisions, *, specialized):
    expected = sorted({claim.document for claim in claims})
    known = set()
    stale = set()
    for reference in candidates:
        alias = ids.get(reference.get("itemId") or reference.get("id"))
        revision = reference.get("revision")
        if alias is None:
            stale.add("unknown-document")
        elif (revision is None and specialized) or (revision and revision == revisions.get(alias)):
            known.add(alias)
        else:
            stale.add(alias)
    catalog_aliases = {
        ids.get(reference.get("itemId") or reference.get("id"), "unknown-document")
        for call in catalog
        for reference in call.get("candidates", [])
    }
    return {
        "expected": expected,
        "evaluated": bool(expected),
        "found": sorted(set(expected) & known),
        "missing": sorted(set(expected) - known),
        "selected": sorted(known),
        "catalog": sorted(catalog_aliases),
        "staleOrUnknown": sorted(stale),
    }


def _valid_location(blocks, anchor, quote, location):
    if not isinstance(location, dict):
        return False
    key = _key(quote)
    matches = [block_id for block_id, (text, _) in blocks.items() if key in _key(text)]
    return (
        anchor in matches
        and location.get("occurrence") == matches.index(anchor)
        and location.get("matchCount") == len(matches)
    )


def _verify_citation(source, revision, original, evidence, *, specialized):
    blocks, rows = original
    quote, anchor = source.get("text"), source.get("blockId")
    location = source.get("location") or {}
    source_id = source.get("id", "")
    section = source.get("section")
    if not isinstance(quote, str) or not quote.strip() or not revision:
        return "missing-original-or-quote", False
    if specialized:
        # Legacy contract responses expose source/context but omit block IDs and revisions.
        if source.get("revision", revision) != revision or source_id.startswith("rag:"):
            return "stale-or-unexpected-citation", False
        for block_id, (text, heading) in blocks.items():
            if (
                quote in text
                and section == heading
                and _valid_location(blocks, block_id, quote, location)
            ):
                return None, False
        return "quote-not-in-original-section", False

    if source.get("revision") != revision:
        return "stale-or-unexpected-citation", False
    if not source_id.startswith("rag:") or anchor not in blocks:
        return "missing-chunk-or-block", False
    chunk_id = source_id.removeprefix("rag:").split(":", 1)[0]
    hit = evidence.get(chunk_id)
    if not hit or (
        hit.get("itemId") != source["itemId"]
        or hit.get("revision") != revision
        or hit.get("section") != section
        or quote not in hit.get("excerpt", "")
    ):
        return "quote-not-in-answer-evidence", False

    anchor_text, heading = blocks[anchor]
    if heading != section:
        return "wrong-original-section", False
    if hit.get("blockIds") == [f"row:{anchor}"]:
        row = rows.get(anchor)
        if not (
            row
            and quote == row["text"] == hit["excerpt"]
            and source.get("blockIds") == row["cellBlockIds"]
            and location.get("quote") == anchor_text
            and _valid_location(blocks, anchor, anchor_text, location)
        ):
            return "incomplete-table-row-or-wrong-anchor", False
        return None, True
    if not (
        hit.get("blockIds") == source.get("blockIds") == [anchor]
        and quote in anchor_text
        and location.get("quote") == quote
        and _valid_location(blocks, anchor, quote, location)
    ):
        return "wrong-original-block-or-location", False
    return None, False


def _citation_check(sources, points, ids, revisions, originals, evidence, *, specialized):
    hits = {hit.get("chunkId"): hit for hit in evidence}
    verified = {}
    errors = []
    for source in sources:
        source_id = source.get("id")
        alias = ids.get(source.get("itemId"))
        if not isinstance(source_id, str) or source_id in verified:
            errors.append({"id": source_id, "reason": "missing-or-duplicate-citation-id"})
            continue
        if alias is None:
            errors.append({"id": source_id, "reason": "unknown-document"})
            continue
        error, is_row = _verify_citation(
            source, revisions.get(alias), originals(alias), hits, specialized=specialized
        )
        if error:
            errors.append({"id": source_id, "reason": error})
            continue
        verified[source_id] = (alias, source, is_row)
    linked = {identifier for point in points for identifier in point.get("citationIds", [])}
    invalid_links = sorted(linked - verified.keys())
    return verified, errors, invalid_links


def _claim_checks(claims, conclusion, points, verified, evidence, ids, *, specialized):
    answer = conclusion
    if specialized:
        answer = "\n".join([answer, *(point.get("text", "") for point in points)])
    checks = []
    for claim in claims:
        linked = {
            source_id
            for point in points
            if _matches(point.get("text", ""), claim.terms)
            for source_id in point.get("citationIds", [])
        }
        source_ids = [
            source_id
            for source_id, (alias, source, is_row) in verified.items()
            if source_id in linked
            and alias == claim.document
            and source.get("section", "").startswith(claim.section)
            and _matches(source["text"], claim.terms)
            and (
                not claim.row_anchor or (is_row and source["location"]["quote"] == claim.row_anchor)
            )
        ]
        evidence_ranks = [
            hit["rank"]
            for hit in evidence
            if ids.get(hit.get("itemId")) == claim.document
            and hit.get("section", "").startswith(claim.section)
            and _matches(hit.get("excerpt", ""), claim.terms)
            and (not claim.row_anchor or any(x.startswith("row:") for x in hit["blockIds"]))
            and type(hit.get("rank")) is int
        ]
        # Answer wording may combine facts from multiple genuine sources. The
        # gold terms are checked independently against the cited source itself.
        answer_terms = claim.terms + ((claim.answer_extra,) if claim.answer_extra else ())
        checks.append(
            {
                "id": claim.id,
                "expectedDocument": claim.document,
                "answerPresent": _matches(answer, answer_terms),
                "sourceIds": source_ids,
                "evidenceRank": min(evidence_ranks, default=None),
                "requiresFullTableRow": bool(claim.row_anchor),
            }
        )
    return checks


def _saved_turn(case):
    turn = case.get("savedTurn") or {}
    return (
        all(
            case.get(field) == 200
            for field in ("chatHttpStatus", "replayHttpStatus", "readbackHttpStatus")
        )
        and all(case.get(field) is True for field in ("hasCompletedSseReceipt", "replayWasCached"))
        and turn.get("status") == "complete"
        and all(turn.get(field) is True for field in ("present", "sameSummary", "sameCitations"))
    )


def _version_checks(case, previous, item, expected_cases, conclusion, points, sources):
    identifier = case["id"]
    all_answer = "\n".join([conclusion, *(point.get("text", "") for point in points)])
    paid_days, forbidden = (10, 15) if identifier == "V1" else (15, 10)
    checks = {
        "expectedWorkingDays": paid_days,
        "onlyExpectedWorkingDays": re.search(_DAYS[paid_days], _key(all_answer)) is not None
        and re.search(_DAYS[forbidden], _key(all_answer)) is None,
        "onlyPaymentClauseCited": bool(sources)
        and all(
            source.get("itemId") == item["id"]
            and source.get("section", "").startswith(_PAYMENT_SECTION)
            and _matches(source.get("text", ""), (_DAYS[paid_days],))
            for source in sources
        ),
    }
    if identifier == "V1":
        return checks
    change = case.get("update") or {}
    same_conversation = (
        isinstance(case.get("conversationId"), str)
        and bool(case["conversationId"])
        and case["conversationId"] == previous.get("conversationId")
        and expected_cases["V2"].get("conversation") == expected_cases["V1"].get("conversation")
    )
    old_html, new_html = change.get("previousHtmlVersion"), change.get("currentHtmlVersion")
    initial_html = item.get("initialHtmlVersion")
    # Historical traces kept the final version in the document-level field.
    known_html = (
        initial_html == old_html
        if initial_html
        else item.get("htmlVersion") in (old_html, new_html)
    )
    checks.update(
        sameConversation=same_conversation,
        sameDocument=change.get("itemId") == item["id"] and change.get("key") == "software",
        htmlVersionChanged=bool(old_html and new_html) and known_html and old_html != new_html,
        retrievalRevisionChanged=bool(change.get("currentRevision"))
        and bool(item.get("initialRevision"))
        and change.get("previousRevision") == item["initialRevision"]
        and change["currentRevision"] != item["initialRevision"],
    )
    return checks


def score_business_run(manifest: dict, run: dict, *, read_original=_read_original) -> dict:
    """Score new observations using unchanged local HTML and independent criteria."""
    expected_cases = {step["id"]: step for step in manifest["steps"]}
    observations = {case["id"]: case for case in run["cases"]}
    document_html = {document["key"]: document["html"] for document in manifest["documents"]}
    items = run["documents"]
    ids = {item["id"]: alias for alias, item in items.items()}
    revisions = {alias: item.get("initialRevision") for alias, item in items.items()}
    load_html = lru_cache(maxsize=len(document_html) + 1)(read_original)
    cases = []
    for identifier in BUSINESS_CASE_IDS:
        step = expected_cases[identifier]
        observed = observations.get(identifier)
        if observed is None:
            cases.append(
                {
                    "id": identifier,
                    "category": step["category"],
                    "passed": False,
                    "failures": ["missing-observation"],
                }
            )
            continue
        result = observed.get("result") or {}
        summary = result.get("summary") or {}
        sources = result.get("sources") or []
        conclusion, points = summary.get("conclusion", ""), summary.get("points", [])
        if change := step.get("update"):
            key = change["key"]
            document_html[key] = change["html"]
            revisions[key] = (observed.get("update") or {}).get("currentRevision")
        mode, selected, evidence = _retrieval(observed, result)
        specialized = mode["actualMode"] in _SPECIALIZED.values()
        candidates = _candidate_check(
            _CLAIMS[identifier],
            selected,
            observed.get("catalog", []),
            ids,
            revisions,
            specialized=specialized,
        )
        verified, errors, invalid_links = _citation_check(
            sources,
            points,
            ids,
            revisions,
            lambda alias: load_html(document_html[alias]),
            evidence,
            specialized=specialized,
        )
        claims = _claim_checks(
            _CLAIMS[identifier],
            conclusion,
            points,
            verified,
            evidence,
            ids,
            specialized=specialized,
        )
        missing_support = [claim["id"] for claim in claims if not claim["sourceIds"]]
        missing_answer = [claim["id"] for claim in claims if not claim["answerPresent"]]
        changed_from_pageindex = mode["actualMode"] != "pageindex" and any(
            attempt["actualMode"] == "pageindex" for attempt in mode["attempts"]
        )
        checks = {
            "observedRetrieval": mode["modeConsistent"],
            # A vector failure must remain visible even when lexical search happens
            # to return the same quote. The two refusal probes can legitimately fail
            # to obtain PageIndex evidence and repeat the question with hybrid.
            "retrievalPath": mode["actualMode"] != "lexical"
            and mode["vectorCoverage"] != "partial"
            and (not changed_from_pageindex or (not claims and mode["actualMode"] == "hybrid")),
            "candidateCoverage": not candidates["missing"] and not candidates["staleOrUnknown"],
            "validCitations": not errors and not invalid_links,
            "conclusionSupported": not missing_support and not missing_answer,
            "savedAndReplayed": _saved_turn(observed),
        }
        version = None
        abstention = None
        if identifier.startswith("N"):
            abstention = {
                "explicit": _REFUSAL.search(_key(conclusion)) is not None,
                "noCitations": not sources,
                "noConcreteValue": not points and _CONCRETE_VALUE.search(_key(conclusion)) is None,
            }
            checks["abstention"] = all(abstention.values())
            checks["conclusionSupported"] = checks["abstention"]
        if identifier.startswith("V"):
            version = _version_checks(
                observed,
                observations.get("V1", {}),
                items["software"],
                expected_cases,
                conclusion,
                points,
                sources,
            )
            checks["currentVersion"] = all(
                value is True for key, value in version.items() if key != "expectedWorkingDays"
            )
        failures = [check for check, passed in checks.items() if not passed]
        cases.append(
            {
                "id": identifier,
                "category": step["category"],
                "passed": not failures,
                "retrieval": mode,
                "candidates": candidates,
                "citations": {
                    "count": len(sources),
                    "verifiedCount": len(verified),
                    "verifiedFullRows": [
                        source_id for source_id, (_, _, is_row) in verified.items() if is_row
                    ],
                    "errors": errors,
                    "invalidPointLinks": invalid_links,
                    "missingSupport": missing_support,
                },
                "claims": claims,
                "missingAnswerFacts": missing_answer,
                "version": version,
                "abstention": abstention,
                "checks": checks,
                "failures": failures,
            }
        )
    evaluated = [case for case in cases if "retrieval" in case]
    return {
        "passed": all(case["passed"] for case in cases),
        "cases": cases,
        "metrics": {
            "passedCases": sum(case["passed"] for case in cases),
            "totalCases": len(cases),
            "requiredCandidatesFound": sum(len(case["candidates"]["found"]) for case in evaluated),
            "requiredCandidates": sum(
                len({claim.document for claim in claims}) for claims in _CLAIMS.values()
            ),
            "verifiedCitations": sum(case["citations"]["verifiedCount"] for case in evaluated),
            "totalCitations": sum(case["citations"]["count"] for case in evaluated),
            "actualModes": dict(
                Counter(case["retrieval"]["actualMode"] or "unobserved" for case in evaluated)
            ),
            "partialHybridCases": sum(
                case["retrieval"]["vectorCoverage"] == "partial" for case in evaluated
            ),
        },
    }
