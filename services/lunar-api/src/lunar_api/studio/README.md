# Studio

Studio 是 [Lunar API](../../../README.md) 同一业务进程内的文档 Agent 模块，负责模型请求、修改提案、结构化摘要、检索、提案人工处理及持久运行记录。它与 Documents、Search、Citations 共用生产入口和端口，不单独部署；路由通过 `module.install()` 注册，资源通过统一 lifespan 注入。`app.py` 仅作为隔离测试工厂。

## 执行与模块协作

公开入口保持 `/api/ai-editor/*`。编辑请求中，模型返回语义动作，服务从可信选区和候选构建操作并验证协议、UTF-16 范围、完整字面匹配与批次；编辑器执行最终 SourceDocument 版本校验和应用。摘要请求使用 `services/gateway` 的提示词、结构化解析及英文修复。

ChatService 保留轮次锁、上下文预算、提案归属和人工决定幂等。本地 `LocalChatStore` 访问 [documents](../documents/README.md) Store，不经过 HTTP；线程隔离同步存储。接受、拒绝与预览失效分别记录，accepted 不表示文件已保存。

文档聊天由客户端先调用轮次 `PUT` 接口保存 pending 用户消息，再通过 `X-Chat-Turn-Id` 将 `POST /chat` 关联该轮次，结果或失败状态随后写回 Documents。未携带轮次标识的独立 AI 请求仍保存运行日志，但不自动写入文档聊天。用于模型上下文的历史最多包含 6 组有效交流、总计 12000 UTF-16 单元，超过预算时截断；这不是底层消息存储的长度上限。

本模块通过 `lunar_gateway` 共享库访问外部模型。Studio 独立管理文档轮次，Search 使用 MCP Tools 读取资料，Search 和 Citations 共用会话事务协调器与模型容量。Studio 关键步骤可通过[执行日志](../../../../../docs/development/services.md#执行日志)按 `runId` 或 `requestId` 查询。

同文档、同 turn 归属一个稳定 runId，并行 summary-chunk 与 reduce 是同一根 Run 的步骤。仅已成功完成的相同 requestId 和输入返回持久缓存；执行中的重复请求返回 409，已失败的请求重放原错误，改变输入或完整 baseVersion 会冲突。`X-Agent-Run-Id`、begin 响应和历史 metadata 关联运行；`GET /api/ai-editor/runs` 与 `GET /api/ai-editor/runs/{id}` 读取日志。

运行引擎标记为 `studio-workflow`，浏览器负责分块规划。服务启动将仍在执行的请求标为 interrupted，等待人工处理的提案保留；当前没有 Studio checkpoint 续跑能力。

## 持久化与投影

数据目录由 `lunar_api.config.Settings` 的 studio 路径提供，默认是仓库根 `data/studio/`，包含 `runs.sqlite3`（运行与请求缓存）与可选 `retrieval.db`（Embedding 缓存、索引发布）。运行日志归本模块所有，文档内容及聊天记录归 Documents；协作使用注入的存储适配器，不互相打开对方数据库。人工决定先保存 intent，聊天持久成功后终结 Run，同决定可重交、冲突决定返回 409。

BM25/向量混合检索和暂存上传可连接外部 Embedding/Qdrant。暂存会话和任务在内存中，服务重启后需要重新上传；向量缓存与发布记录持久化。模型传输按 Studio 的响应策略处理：2M UTF-16 限额、complete 的空文本及 finish 原因规则、流连接前重试；成功建立流后不重试。

## 公开接口

所有路径均注册在同一个 Lunar API 中，前缀为 `/api/ai-editor`：

| 方法与路径 | 用途 |
| --- | --- |
| `POST /chat` | 文档 AI 请求，支持 SSE |
| `GET /documents/{document_id}/messages` | 文档聊天历史 |
| `PUT /documents/{document_id}/turns/{turn_id}` | 创建幂等聊天轮次 |
| `POST /documents/{document_id}/turns/{turn_id}/outcome` | 记录提案处理或轮次结果 |
| `GET /runs`、`GET /runs/{id}` | 查询已保存的运行记录 |
| `POST /consolidation/chat`、`POST /validation` | 合并对话与结构化校验 |
| `POST /retrieval/index`、`POST /retrieval/search` | 建立索引与混合检索 |
| `POST /retrieval/index/start` | 创建分批索引上传 |
| `POST /retrieval/index/{id}/batch`、`POST /retrieval/index/{id}/commit` | 上传分批内容并发布索引 |
| `GET /retrieval/index/{id}/events` | 订阅索引进度 |

## 结构与验证

`api/` 负责 HTTP 契约与 SSE，`services/chat/` 负责聊天生命周期，`services/gateway/` 负责提示词、输出与操作解析，`infrastructure/` 提供模型、文档聊天、Run 和检索适配，`schemas/` 包含运行时协议资源。公共请求限制直接使用 `lunar_api.common.limits`，取消安全的线程卸载使用 `lunar_api.common.blocking`。

```powershell
uv run --directory services/lunar-api pytest tests/studio -q
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
```

公共编辑协议维护于[契约目录](../../../../../contracts/lunar-ai-edit-v1/README.md)，包内副本由同步脚本维护；运行时不读取仓库路径。
