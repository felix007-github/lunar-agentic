"""Run the local Data Bank acceptance suite through the real API and AI apps."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from runpy import run_path
from secrets import token_urlsafe
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ROOT = ROOT / ".codex-temp"
DEFAULT_MANIFEST = LOCAL_ROOT / "business-data-bank-acceptance/manifest.json"
CASE_CATEGORIES = {
    "C1": "cross-document",
    "C2": "cross-document",
    "P1": "acceptance-payment",
    "P2": "acceptance-payment",
    "N1": "no-answer",
    "N2": "no-answer",
    "V1": "version",
    "V2": "version",
}
DOCUMENT_KEYS = {
    "asset",
    "data-policy",
    "confidentiality",
    "review",
    "editing-research",
    "incident",
    "software",
    "glossary",
    "training",
}
PLACEHOLDER = re.compile(r"\{id:([\w.-]+)\}")
CURRENT_CASE = ContextVar("business_evaluation_case", default=None)


class EvaluationError(RuntimeError):
    """An actionable message safe to print without a request body or credential."""


def local_path(path):
    path = Path(path).resolve()
    if not path.is_relative_to(LOCAL_ROOT) or path == LOCAL_ROOT:
        raise EvaluationError("Keep the business manifest and report under .codex-temp/")
    return path


def load_manifest(path):
    path = local_path(path)
    if not path.is_file():
        raise EvaluationError(
            "Business manifest is missing. Restore the approved local copy under .codex-temp/"
        )
    data = path.read_bytes()
    if len(data) > 32 * 1024 * 1024:
        raise EvaluationError("Business manifest exceeds 32 MiB")
    manifest = json.loads(data.decode("utf-8-sig"))
    documents, steps = manifest["documents"], manifest["steps"]
    if (
        len(documents) != len(DOCUMENT_KEYS)
        or {entry["key"] for entry in documents} != DOCUMENT_KEYS
    ):
        raise EvaluationError(
            "The business manifest must contain the nine approved document aliases"
        )
    if [(step["id"], step["category"]) for step in steps] != list(CASE_CATEGORIES.items()):
        raise EvaluationError("Expected the existing eight business cases in their original order")
    for doc in documents:
        if any(
            not isinstance(doc[key], str) or not doc[key].strip()
            for key in ("title", "document_type", "html")
        ):
            raise EvaluationError("Each document requires a title, document_type and embedded HTML")
    for step in steps:
        if not isinstance(step["query"], str) or not step["query"].strip():
            raise EvaluationError("Each business case requires a question")
        if set(PLACEHOLDER.findall(step["query"])) - DOCUMENT_KEYS:
            raise EvaluationError("A business question references an unknown document alias")
    previous, updated = steps[-2:]
    update = updated["update"]
    original = next(doc["html"] for doc in documents if doc["key"] == "software")
    if (
        any("update" in step for step in steps[:-1])
        or not previous.get("conversation")
        or previous["conversation"] != updated.get("conversation")
        or update["key"] != "software"
        or not isinstance(update["html"], str)
        or not update["html"].strip()
        or original == update["html"]
    ):
        raise EvaluationError(
            "V1 and V2 must share a conversation and update the software document in V2"
        )
    return manifest, hashlib.sha256(data).hexdigest()


def fields(value, keys):
    return {key: value[key] for key in keys if key in value}


def candidate_refs(values):
    return [fields(value, ("itemId", "id", "revision", "selectionKind")) for value in values]


def evidence_refs(values):
    return [
        fields(
            value,
            (
                "itemId",
                "revision",
                "blockIds",
                "chunkId",
                "section",
                "rank",
                "score",
                "tableRow",
            ),
        )
        | {"excerpt": value.get("text", "")[:1200]}
        for value in values
    ]


async def observe_request(request):
    case = CURRENT_CASE.get()
    if case is None or request.url.path != "/internal/execute":
        return
    body = json.loads(request.content)
    operation, payload = body["operation"], body["payload"]
    row = {"operation": operation}
    if operation == "search.library_retrieve":
        row.update(
            fields(payload, ("strategy", "limit")),
            candidates=candidate_refs(payload["documents"]),
        )
    elif operation == "search.contract_answer":
        row["candidates"] = candidate_refs(payload["contracts"])
    elif operation == "search.document_answer":
        row["candidates"] = candidate_refs([payload["document"]])
    elif operation == "search.library_answer":
        row["answerEvidence"] = evidence_refs(payload["retrieval"].get("hits", []))
    else:
        return
    request.extensions["business_evaluation_trace"] = row
    case["rpc"].append(row)


async def observe_response(response):
    row = response.request.extensions.get("business_evaluation_trace")
    if row is None:
        return
    row["httpStatus"] = response.status_code
    if row["operation"] == "search.library_retrieve" and not response.is_error:
        await response.aread()
        value = response.json()["result"]
        row.update(
            fields(
                value,
                (
                    "mode",
                    "fallbackReason",
                    "vectorCoverage",
                    "vectorFallbackReason",
                    "documentCount",
                    "chunkCount",
                ),
            )
        )
        row["hits"] = evidence_refs(value.get("hits", []))


def observe_catalog(catalog):
    def observe(method, route, result_key=None):
        def call(*args, **kwargs):
            result = method(*args, **kwargs)
            case = CURRENT_CASE.get()
            if case is not None:
                values = result[result_key] if result_key else result
                row = {"route": route, "candidates": candidate_refs(values)}
                if result_key:
                    row.update(fields(result, ("selection", "prefiltered", "total")))
                case["catalog"].append(row)
            return result

        return call

    catalog.retrieval_snapshot = observe(
        catalog.retrieval_snapshot, "retrieval_snapshot", "documents"
    )
    catalog.search_contracts = observe(catalog.search_contracts, "search_contracts")
    catalog.search_related = observe(catalog.search_related, "search_related", "items")


def expect(response, status, action):
    if response.status_code != status:
        raise EvaluationError(f"{action} returned HTTP {response.status_code}")
    return response.json()


def done_receipt(text):
    for packet in text.replace("\r\n", "\n").split("\n\n"):
        if packet.startswith("event: done\n"):
            return json.loads(
                "\n".join(line[6:] for line in packet.splitlines() if line.startswith("data: "))
            )
    return None


def index_payloads(catalog, item_id):
    from lunar_api.services.library.preindex import retrieval_document

    key = catalog.resolve_identity(item_id)
    snapshot = catalog.contract_index.preindex_snapshot(*key) if key is not None else None
    if snapshot is None:
        return []
    scope, document = snapshot
    documents = [retrieval_document(document)]
    if any(block.get("supplemental") for block in document["blocks"]):
        documents.append(retrieval_document(document, body_only=True))
    return [
        {"scope": scope, "libraryScope": scope, "documents": [version]}
        for version in documents
        if version["blocks"]
    ]


async def wait_for_indexes(catalog, ids, seconds):
    started = time.monotonic()
    statuses = dict.fromkeys(ids, "queued")
    precedence = ("failed", "building", "queued", "disabled", "ready", "no-text")
    try:
        async with asyncio.timeout(seconds):
            pending = {
                item_id: await asyncio.to_thread(index_payloads, catalog, item_id)
                for item_id in ids
            }
            while pending:
                for item_id, payloads in list(pending.items()):
                    outcomes = []
                    for payload in payloads:
                        result = await catalog.preindex.client.call(
                            "search.library_preindex", payload, enforce_request_limit=True
                        )
                        raw = result["status"]
                        status = {"deferred": "queued", "empty": "no-text"}.get(raw, raw)
                        if status not in precedence:
                            raise EvaluationError("Unrecognized Data Bank preindex status")
                        outcomes.append(status)
                    status = min(outcomes, key=precedence.index, default="no-text")
                    statuses[item_id] = status
                    if status not in {"queued", "building"}:
                        del pending[item_id]
                if pending:
                    await asyncio.sleep(1)
    except TimeoutError:
        pass
    return {"waitMs": round((time.monotonic() - started) * 1000), "statuses": statuses}


async def current_revision(catalog, item_id):
    def read():
        key = catalog.resolve_identity(item_id)
        source = catalog.contract_index._current_source(key) if key is not None else None
        if source is None:
            raise EvaluationError("Uploaded document has no current retrieval revision")
        return source.snapshot_revision

    return await asyncio.to_thread(read)


async def upload_documents(api, catalog, manifest, report, index_timeout):
    for doc in manifest["documents"]:
        title = doc["title"]
        filename = title if title.lower().endswith((".html", ".htm")) else title + ".html"
        response = await api.post(
            "/api/library/files",
            files={"files": (filename, doc["html"].encode(), "text/html")},
            data={"document_type": doc["document_type"]},
        )
        (item,) = expect(response, 201, "Approved copy upload")["items"]
        if any(entry["id"] == item["id"] for entry in report["documents"].values()):
            raise EvaluationError("Two approved copies resolved to the same document")
        report["documents"][doc["key"]] = fields(
            item, ("id", "title", "documentType", "htmlVersion")
        ) | {
            "initialRevision": await current_revision(catalog, item["id"]),
        }
    ids = [entry["id"] for entry in report["documents"].values()]
    report["initialIndexes"] = await wait_for_indexes(catalog, ids, index_timeout)


async def update_document(api, catalog, update, documents, index_timeout):
    key = update["key"]
    item_id, old_version = documents[key]["id"], documents[key]["htmlVersion"]
    old_revision = await current_revision(catalog, item_id)
    response = await api.put(
        f"/api/library/items/{item_id}/html",
        json={"html": update["html"], "expected_version": old_version},
    )
    item = expect(response, 200, "Version save")["item"]
    return {
        "key": key,
        "itemId": item["id"],
        "previousHtmlVersion": old_version,
        "currentHtmlVersion": item["htmlVersion"],
        "previousRevision": old_revision,
        "currentRevision": await current_revision(catalog, item_id),
        "index": await wait_for_indexes(catalog, [item_id], index_timeout),
    }


async def ask_case(api, case, conversation, case_seconds):
    request_id = uuid4().hex
    payload = {
        "message": case["query"],
        "conversationId": conversation,
        "requestId": request_id,
    }
    token = CURRENT_CASE.set(case)
    started = time.monotonic()
    try:
        async with asyncio.timeout(case_seconds):
            response = await api.post(
                "/api/legal/chat", json=payload, headers={"Accept": "text/event-stream"}
            )
            case["chatHttpStatus"] = response.status_code
            receipt = done_receipt(response.text) if response.status_code == 200 else None
            case["hasCompletedSseReceipt"] = bool(
                receipt
                and receipt.get("conversationId") == conversation
                and receipt.get("requestId") == request_id
            )
            if not case["hasCompletedSseReceipt"]:
                return
            case["conversationId"] = receipt["conversationId"]
            response = await api.post("/api/legal/chat", json=payload)
            case["replayHttpStatus"] = response.status_code
            if response.status_code != 200:
                return
            replay = response.json()
            case["replayWasCached"] = (
                replay.get("cached") is True
                and replay.get("conversation", {}).get("id") == conversation
            )
            result = replay.get("result") or {}
            case["result"] = fields(result, ("kind", "summary", "sources", "retrieval"))
            case["actualRetrievalMode"] = (result.get("retrieval") or {}).get("mode")
            saved = await api.get(f"/api/legal/chat/requests/{request_id}")
            case["readbackHttpStatus"] = saved.status_code
            if saved.status_code == 200:
                saved_conversation = saved.json()
                message = next(
                    (
                        message
                        for message in reversed(saved_conversation["messages"])
                        if message.get("requestId") == request_id and message["role"] == "assistant"
                    ),
                    {},
                )
                case["savedTurn"] = {
                    "present": bool(message) and saved_conversation.get("id") == conversation,
                    "status": message.get("status"),
                    "sameSummary": message.get("summary") == result.get("summary"),
                    "sameCitations": message.get("sources") == result.get("sources"),
                }
    except TimeoutError:
        case["error"] = "case-timeout"
    finally:
        case["elapsedMs"] = round((time.monotonic() - started) * 1000)
        CURRENT_CASE.reset(token)


async def play_suite(api, catalog, manifest, report, args):
    response = await api.post(
        "/api/auth/register",
        json={
            "username": "business-eval-" + uuid4().hex[:10],
            "password": "Eval!" + token_urlsafe(24),
        },
    )
    expect(response, 201, "Evaluation account registration")
    await upload_documents(api, catalog, manifest, report, args.index_timeout)
    conversations = {}
    for step in manifest["steps"]:
        group = step.get("conversation", step["id"])
        if group not in conversations:
            response = await api.post("/api/legal/conversations", json={})
            conversations[group] = expect(response, 200, "Create conversation")["id"]
        query = PLACEHOLDER.sub(lambda found: report["documents"][found[1]]["id"], step["query"])
        case = {
            "id": step["id"],
            "category": step["category"],
            "query": query,
            "catalog": [],
            "rpc": [],
        }
        report["cases"].append(case)
        if update := step.get("update"):
            case["update"] = await update_document(
                api, catalog, update, report["documents"], args.index_timeout
            )
        await ask_case(api, case, conversations[group], args.timeout)
        print(f"Business case {case['id']} recorded", flush=True)


async def replay(manifest, report, args):
    import httpx
    from lunar_api.app import create_app as create_api
    from lunar_api.config import Settings as APISettings
    from lunar_api.integrations.search.provider import Provider
    from psycopg.conninfo import conninfo_to_dict

    from lunar_ai.app import create_app as create_ai
    from lunar_ai.client import AIClient
    from lunar_ai.config import Settings as AISettings

    existing = APISettings()
    postgres = run_path(str(ROOT / "scripts/postgres.py"))
    database_url = postgres["database_url"](postgres["configuration"](), testing=True)
    test_database_name = conninfo_to_dict(database_url)["dbname"]
    if (
        existing.database_url
        and conninfo_to_dict(existing.database_url).get("dbname") == test_database_name
    ):
        raise EvaluationError("The isolated PostgreSQL database matches the application database")
    os.environ["TEST_DATABASE_URL"] = database_url
    await asyncio.to_thread(postgres["start"])
    databases = run_path(str(ROOT / "services/lunar-api/tests/database.py"))
    ai_settings = AISettings()
    ai_app = create_ai(ai_settings)
    with tempfile.TemporaryDirectory(prefix="lunar-business-eval-") as folder:
        try:
            database = databases["database_for"](folder)
            async with (
                ai_app.router.lifespan_context(ai_app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=ai_app),
                    base_url="http://lunar-ai.local",
                    event_hooks={
                        "request": [observe_request],
                        "response": [observe_response],
                    },
                ) as ai,
            ):
                client = AIClient(str(ai.base_url), ai_settings.token, client=ai)
                identity = await client.identity("search")
                if not identity["model"]["configured"]:
                    raise EvaluationError(
                        "Configure the Lunar AI Search model before running the business suite"
                    )
                embedding = ai_settings.studio
                report.update(
                    model=fields(identity["model"], ("model", "provider")),
                    embedding={
                        "provider": embedding.ai_embedding_provider,
                        "model": embedding.ai_embedding_model,
                    },
                    vectorProvider=embedding.retrieval_provider,
                    aiConfigurationFingerprint=identity["configurationFingerprint"],
                    aiImplementationFingerprint=identity["implementationFingerprint"],
                )
                bound = client.bind(identity)
                settings = APISettings(
                    data_dir=Path(folder) / "files",
                    env_file=None,
                    environ={
                        "LUNAR_AI_URL": str(ai.base_url),
                        "LUNAR_AI_TOKEN": ai_settings.token,
                        "DATA_BANK_COMPANY_NAME": manifest.get(
                            "company_name", existing.data_bank_company_name
                        ),
                        "DATA_BANK_COMPANY_ALIASES": json.dumps(
                            existing.data_bank_company_aliases.as_dict()
                        ),
                    },
                )
                provider = Provider(settings.search_config, ai_client=bound)
                provider.ai_identity = identity
                api_app = create_api(
                    settings,
                    overrides={
                        "database": database,
                        "search_provider": provider,
                        "library_preindex_client": bound,
                    },
                )
                catalog = api_app.state.shared_library
                observe_catalog(catalog)
                async with (
                    api_app.router.lifespan_context(api_app),
                    httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=api_app),
                        base_url="http://127.0.0.1:8000",
                        headers={"Origin": "http://127.0.0.1:5100"},
                    ) as api,
                ):
                    await play_suite(api, catalog, manifest, report, args)
        finally:
            await asyncio.to_thread(databases["close_databases"])


def run_live(args):
    from eval_data_bank_business_score import score_business_run

    manifest, digest = load_manifest(args.manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schemaVersion": "lunar-data-bank-business-evaluation/v1",
        "manifestSha256": digest,
        "documents": {},
        "cases": [],
        "status": "completed",
    }
    with args.output.open("x", encoding="utf-8") as output:
        try:
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(replay(manifest, report, args))
            report["score"] = score_business_run(manifest, report)
            report["passed"] = report["score"]["passed"]
        except EvaluationError as error:
            report.update(status="blocked", passed=False, error=str(error))
        except Exception as error:
            # An upstream exception can contain provider endpoints or credentials.
            report.update(status="blocked", passed=False, error=type(error).__name__)
        json.dump(report, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    if report.get("error"):
        print(f"Business evaluation blocked: {report['error']}", file=sys.stderr)
    else:
        for case in report["score"]["cases"]:
            status = "PASS" if case["passed"] else "FAIL"
            print(f"{case['id']} {case['retrieval']['actualMode']}: {status}")
    print(f"Business evaluation report: {args.output}")
    return 0 if report["passed"] else 1


def main(args):
    try:
        manifest_path = local_path(args.business_manifest or DEFAULT_MANIFEST)
        if args.validate_only:
            _, digest = load_manifest(manifest_path)
            print(f"Local business snapshot valid: 9 documents, 8 cases, SHA-256 {digest}")
            return 0
        date = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        output = local_path(
            args.output or DEFAULT_MANIFEST.with_name(f"eval-{date}-{uuid4().hex[:6]}.json")
        )
        if manifest_path == output:
            raise EvaluationError("Choose a report path different from the local manifest")
        python = (
            ROOT
            / "services/lunar-api/.venv"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        if not python.is_file():
            raise EvaluationError(
                "Install the service environments with uv run --locked scripts/setup.py"
            )
        return subprocess.run(
            [
                str(python),
                "-E",
                "-s",
                "-B",
                str(Path(__file__).resolve()),
                "--mode",
                "live",
                "--manifest",
                str(manifest_path),
                "--output",
                str(output),
                "--index-timeout",
                str(args.index_timeout if args.index_timeout is not None else 150),
                "--timeout",
                str(args.timeout),
            ],
            cwd=ROOT,
            check=False,
        ).returncode
    except EvaluationError as error:
        print(str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(
            f"Cannot prepare the local business evaluation ({type(error).__name__})",
            file=sys.stderr,
        )
    return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("live",), required=True)
    parser.add_argument("--manifest", type=local_path, required=True)
    parser.add_argument("--output", type=local_path, required=True)
    parser.add_argument("--index-timeout", type=float, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    try:
        raise SystemExit(run_live(parser.parse_args()))
    except EvaluationError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2) from None
    except FileExistsError:
        print("Choose an unused local report path.", file=sys.stderr)
        raise SystemExit(2) from None
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(
            f"Cannot start business evaluation ({type(error).__name__})",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
