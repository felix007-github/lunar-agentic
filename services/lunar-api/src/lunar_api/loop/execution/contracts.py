"""The agent-run/v1 wire contract, independent of legal skill evaluation."""

import copy
import json
import re
from datetime import datetime

from lunar_api.loop.core.protocol import ServiceError

APPLICATIONS = {"studio", "legal-search"}
RUN_STATUSES = {"running", "waiting_for_user", "completed", "failed", "cancelled", "interrupted"}
STEP_STATUSES = {"running", "completed", "failed", "cancelled", "interrupted", "skipped"}
ARTIFACT_STATUSES = {"pending", "accepted", "rejected", "obsolete", "recorded"}


def fail(message="运行快照不符合 agent-run/v1 协议。"):
    raise ServiceError(400, message)


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) or set(value) - set(required) - set(optional):
        fail()


def text(value, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        fail()


def integer(value, minimum=0):
    if type(value) is not int or not minimum <= value <= 9007199254740991:
        fail()


def timestamp(value):
    text(value, 64)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value) is None:
        fail()
    try:
        datetime.fromisoformat(value)
    except ValueError as error:
        raise ServiceError(400, "运行时间必须为有效的带时区日期时间。") from error


def application(value):
    if not isinstance(value, str) or value not in APPLICATIONS:
        fail("application 必须为 studio 或 legal-search。")
    return value


def unique(items, key="id"):
    if len({item[key] for item in items}) != len(items):
        fail("同一运行的步骤、产物和事件编号不能重复。")


def validate_snapshot(value):
    fields(value, {"schemaVersion", "id", "application", "kind", "title", "subject", "correlation", "status",
                   "revision", "createdAt", "updatedAt", "execution", "steps", "artifacts", "events"}, {"error"})
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as error:
        raise ServiceError(400, "运行快照必须为有限数值的有效 JSON。") from error
    if len(raw) > 450_000:
        raise ServiceError(413, "运行快照过长。")
    if value["schemaVersion"] != "agent-run/v1":
        fail()
    application(value["application"])
    for key in ("id", "kind"):
        text(value[key])
    text(value['title'], 1000)
    for key in ('createdAt', 'updatedAt'):
        timestamp(value[key])
    if not isinstance(value["status"], str) or value["status"] not in RUN_STATUSES:
        fail()
    integer(value["revision"], 1)
    if "error" in value:
        text(value['error'], 10000)
    subject = value["subject"]
    fields(subject, {"type", "id"}, {"revision"})
    if subject["type"] not in ("document", "conversation"):
        fail()
    text(subject["id"])
    if "revision" in subject:
        integer(subject["revision"])
    correlation = value["correlation"]
    fields(correlation, set(), {"turnId", "requestIds", "conversationId"})
    for key in ("turnId", "conversationId"):
        if key in correlation:
            text(correlation[key])
    if "requestIds" in correlation:
        if not isinstance(correlation["requestIds"], list):
            fail()
        if len(correlation['requestIds']) > 1024:
            fail()
        for item in correlation["requestIds"]:
            text(item)
        if len(set(correlation["requestIds"])) != len(correlation["requestIds"]):
            fail()
    fields(value["execution"], {"engine", "workflow", "version"})
    for item in value["execution"].values():
        text(item)
    for key in ("steps", "artifacts", "events"):
        if not isinstance(value[key], list):
            fail()
    if len(value['steps']) > 1024 or len(value['artifacts']) > 128 or not 1 <= len(value['events']) <= 4096:
        fail()
    for step in value["steps"]:
        fields(step, {"id", "kind", "name", "status"}, {"startedAt", "finishedAt", "durationMs", "input", "output"})
        for key in ("id", "kind", "name"):
            text(step[key])
        if 'startedAt' in step:
            timestamp(step['startedAt'])
        if not isinstance(step["status"], str) or step["status"] not in STEP_STATUSES:
            fail()
        if "finishedAt" in step:
            timestamp(step["finishedAt"])
        if "durationMs" in step and (type(step["durationMs"]) not in (int, float) or step["durationMs"] < 0):
            fail()
    for artifact in value["artifacts"]:
        fields(artifact, {"id", "kind", "status", "preview", "metadata"})
        text(artifact["id"])
        text(artifact["kind"])
        if not isinstance(artifact["status"], str) or artifact["status"] not in ARTIFACT_STATUSES:
            fail()
        if not isinstance(artifact['metadata'], dict):
            fail()
    for sequence, event in enumerate(value["events"], 1):
        fields(event, {"id", "sequence", "type", "occurredAt", "data"})
        for key in ("id", "type"):
            text(event[key])
        timestamp(event['occurredAt'])
        integer(event["sequence"], 1)
        if event["sequence"] != sequence:
            fail("运行事件必须从 sequence=1 开始连续排列。")
    for key in ("steps", "artifacts", "events"):
        unique(value[key])
    return copy.deepcopy(value)
