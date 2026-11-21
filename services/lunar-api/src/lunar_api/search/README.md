# Search

Lunar API 的法律资料搜索 Agent 模块。它持有会话、skill、运行和 checkpoint，通过 MCP Client 使用独立 Tools；生产统一启动 [Lunar API](../../../README.md)，搜索页面为前端 `/search`。

## 流程与能力边界

公开 API 使用 `/api/legal` 前缀，包括 state、conversations、chat、searches、请求 run 状态和 resume。Loop 通过注入的本地运行时执行候选、重放、发布和回滚；生产没有旧服务间内部 HTTP 接口。

`ChatAgent` 先理解会话意图；确定搜索后进入 LangGraph：按 skill 路由 search_documents/open_documents/check_scope，然后 compose_summary、evaluate。固定搜索、候选验证和重放共用同一图；问候、澄清和理解仍在图外。模型 call 与异步通知经 Runtime context 注入，不写入 checkpoint state。

FTS 检索与资料读取由 [Tools](../../../../../services/tools/README.md) 实际执行。本模块不导入能力库、不保存本地语料副本。Tools 默认 `http://127.0.0.1:4322/mcp`，由统一 `TOOLS_MCP_URL` 配置。合成资料不是真实法律库，也不能据此声称法律准确性。

本地实现、模型和远程 catalogFingerprint 共同绑定运行身份。执行、重放、发布与恢复均校验身份；不兼容时拒绝旧验证并回退基础 skill，不改写旧记录的指纹。工具离线时历史和已完成缓存仍可读，新检索不回退本地实现。

## 持久化与恢复

Search 数据目录包含 `search.sqlite3` 和 `checkpoints.sqlite3`。业务完成消息、执行结果、终态与 outbox 在同一事务保存；本地事件 sink 投递给 Loop，失败保留并重试，接收端按请求身份幂等处理。

聊天准备快照保存原问题、理解结果、skill、历史、模型与版本后，以 requestId 保存图 checkpoint。`AsyncSqliteSaver` 使用 sync durability，提交完成节点后进入下一节点。固定任务、候选验证及重放仍使用内存图。

准备后的中断搜索在启动时标为 interrupted，等待用户显式继续；已提交节点不重跑。图已完成但业务提交未结束时直接补交结果。模型响应尚未提交的节点可能重新调用，调用尝试累计计数；理解阶段准备前中断不可恢复。

已准备搜索遇到 MCP 网络/超时可保留为可恢复中断；工具身份不符、非法结果、普通执行失败和客户端取消不会当成可自动重试网络故障。会话已有后续消息或版本变化时拒绝继续旧执行。

checkpoint 与业务库并非一个事务，显式恢复负责衔接；当前是单实例运行，没有跨进程租约或独立 worker。

## 配置与验证

模型从统一 `.env` 的公共 `AI_*` 与 `SEARCH_` 覆盖读取。默认 Gateway policy 为 100K Unicode 码点、非空完整回复、零传输重试、缺省 choice.index=0 与非 SSE JSON fallback。

```powershell
uv run --directory services/lunar-api pytest tests/search -q
uv run --directory services/lunar-api pytest tests/search/test_checkpoints.py tests/search/test_chat_recovery.py -q
```

测试使用模型替身及隔离 Tools 进程，不要求真实模型凭据。Tools 自身的协议与独立发行验收见[服务说明](../../../../../services/tools/README.md)。
