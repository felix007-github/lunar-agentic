"""Explicit search execution; HTTP, persistence and model providers stay outside."""

import copy
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib.metadata import version
from time import monotonic
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from lunar_api.search.core.protocol import parse_object
from lunar_api.search.search.tools import (
    LABELS,
    LegalTools,
    evaluate,
    summary_messages,
    validate_summary,
)

Json = dict[str, Any]
GRAPH_VERSION = "legal-search/v1"
TOOL_NODES = ("search_documents", "open_documents", "check_scope")


def execution_info() -> Json:
    return {"engine": "langgraph", "graph": GRAPH_VERSION, "version": version("langgraph")}


@dataclass(frozen=True)
class SearchContext:
    tools: LegalTools
    call: Callable[[list[Json]], Awaitable[str]]
    on_tools: Callable[[list[Json], list[Json]], Awaitable[None]] | None = None
    on_step: Callable[[Json], Awaitable[None]] | None = None


class SearchState(TypedDict, total=False):
    manifest: Json
    task: Json
    skill: Json
    index: int
    selected: list[Json]
    sources: list[Json]
    trace: list[Json]
    messages: list[Json]
    raw: str | None
    summary: Json
    evaluation: Json


def next_step(state: SearchState) -> str:
    return state["skill"]["steps"][state["index"]]["tool"]


async def run_tool(state: SearchState, runtime: Runtime[SearchContext]) -> Json:
    index = state["index"]
    selected, sources, record = await runtime.context.tools.execute_step(
        state["task"], state["skill"]["steps"][index],
        state["selected"], state["sources"], index,
    )
    if runtime.context.on_step is not None:
        await runtime.context.on_step(copy.deepcopy(record))
    return {
        "selected": selected,
        "sources": sources,
        "trace": [*state["trace"], record],
        "index": index + 1,
    }


async def compose_summary(state: SearchState, runtime: Runtime[SearchContext]) -> Json:
    sources = state["sources"]
    if runtime.context.on_tools is not None:
        await runtime.context.on_tools(copy.deepcopy(sources), copy.deepcopy(state["trace"]))
    messages = summary_messages(state["task"], sources)
    raw = None
    started = monotonic()
    if sources:
        # Chat and replay may amend this list with their exact recorded context.
        # Keep that real model input in the returned state and domain trace.
        raw = await runtime.context.call(messages)
        summary = validate_summary(parse_object(raw))
    else:
        summary = {
            "conclusion": "合成资料库中未检索到符合本轮工具条件的资料。",
            "points": [],
            "limitations": "本轮没有模型生成；未连接真实法律数据库，不代表实际不存在相关法律依据。",
        }
    record = {
        "id": "summary", "kind": "compose_summary", "name": LABELS["compose_summary"],
        "status": "success" if sources else "skipped",
        "durationMs": round((monotonic() - started) * 1000, 2),
        "input": {"messages": messages, "modelCalled": bool(sources)}, "output": summary,
    }
    if runtime.context.on_step is not None:
        await runtime.context.on_step(copy.deepcopy(record))
    return {"messages": messages, "raw": raw, "summary": summary, "trace": [*state["trace"], record]}


def evaluate_result(state: SearchState, runtime: Runtime[SearchContext]) -> Json:
    return {"evaluation": evaluate(
        state["task"], state["sources"], state["trace"],
        state["summary"], runtime.context.tools.available(state["task"]),
    )}


def build_workflow(checkpointer=None):
    workflow = StateGraph(SearchState, context_schema=SearchContext)
    for name in TOOL_NODES:
        workflow.add_node(name, run_tool)
    workflow.add_node("compose_summary", compose_summary)
    workflow.add_node("evaluate", evaluate_result)
    routes = {name: name for name in (*TOOL_NODES, "compose_summary")}
    workflow.add_conditional_edges(START, next_step, routes)
    for name in TOOL_NODES:
        workflow.add_conditional_edges(name, next_step, routes)
    workflow.add_edge("compose_summary", "evaluate")
    workflow.add_edge("evaluate", END)
    return workflow.compile(checkpointer=checkpointer)
