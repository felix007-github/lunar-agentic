# Studio

Studio 是 [Lunar API](../../../README.md) 同一业务进程内的文档 Agent 模块，负责模型请求、修改提案、结构化摘要、检索、提案人工处理及持久运行记录。它与 Documents、Search、Citations 共用生产入口和端口，不单独部署；路由由统一 `lunar_api/api/` 注册，资源通过统一 lifespan 注入。`app.py` 仅作为隔离测试工厂，必须显式提供测试配置和隔离 PostgreSQL 数据库，不使用默认业务数据位置。

## 执行与模块协作

HTTP 入口保持 `/api/ai-editor/*`，所有接口均需登录，包括 Run 查询、检索上传和进度 SSE。生产根应用按已验证用户分派 Studio、Documents 适配器和检索资源；文档、Run、turn 或上传 ID 不能切换用户工作区，管理员账号管理不授予跨用户业务读取权。认证与撤销边界见 [Auth](../auth/README.md)。

编辑请求中，模型返回语义动作，服务从可信选区和候选构建操作并验证协议、UTF-16 范围、完整字面匹配与批次；编辑器执行最终 SourceDocument 版本校验和应用。摘要请求使用 `services/gateway` 的提示词、结构化解析及英文修复。

ChatService 保留轮次锁、上下文预算、提案归属和人工决定幂等。本地 `LocalChatStore` 访问 [documents](../documents/README.md) Store，不经过 HTTP；线程隔离同步存储。接受、拒绝与预览失效分别记录，accepted 不表示文件已保存。

文档聊天由客户端先调用轮次 `PUT` 接口保存 pending 用户消息，再通过 `X-Chat-Turn-Id` 将 `POST /chat` 关联该轮次，结果或失败状态随后写回 Documents。未携带轮次标识的独立 AI 请求仍保存运行日志，但不自动写入文档聊天。用于模型上下文的历史最多包含 6 组有效交流、总计 12000 UTF-16 单元，超过预算时截断；这不是底层消息存储的长度上限。

本模块通过 `lunar_gateway` 共享库访问外部模型。Studio 独立管理文档轮次，Search 使用 MCP Tools 读取资料，Search 和 Citations 共用会话事务协调器与模型容量。Studio 关键步骤可通过[执行日志](../../../../../docs/development/services.md#执行日志)按 `runId` 或 `requestId` 查询。

同文档、同 turn 归属一个稳定 runId，并行 summary-chunk 与 reduce 是同一根 Run 的步骤。仅已成功完成的相同 requestId 和输入返回持久缓存；执行中的重复请求返回 409，已失败的请求重放原错误，改变输入或完整 baseVersion 会冲突。`X-Agent-Run-Id`、begin 响应和历史 metadata 关联运行；`GET /api/ai-editor/runs` 与 `GET /api/ai-editor/runs/{id}` 读取日志。

运行引擎标记为 `studio-workflow`，浏览器负责分块规划。重启后各用户业务应用首次初始化时，将该用户仍在执行的请求标为 interrupted，等待人工处理的提案保留；当前没有 Studio checkpoint 续跑能力。

## 持久化与投影

正式运行必须配置 PostgreSQL `DATABASE_URL`，运行与请求缓存使用 `<用户存储前缀>_studio` schema，Embedding 缓存和索引发布使用 `<用户存储前缀>_retrieval`。首个账号沿用 `DATABASE_SCHEMA_PREFIX`，默认为 `lunar_studio`、`lunar_retrieval`；后续账号前缀由服务端分配。连接池由用户应用装配层注入和管理；原工作区复用主连接池，后续用户各用私有池。运行和数据库测试共用 PostgreSQL 实现，缺少配置或连接失败会明确报错；Run 使用数据库插入序列保持列表顺序。旧数据仅存于备份归档。

运行日志归本模块所有，文档内容及聊天记录归 Documents；协作使用注入的存储适配器，不直接读写对方 schema。人工决定先保存 intent，聊天持久成功后终结 Run，同决定可重交、冲突决定返回 409。Run、请求缓存与检索发布记录不使用本地数据库文件；Documents 的内容文件根与 PostgreSQL 元数据分别配置，改变文件路径不会隔离数据库。

BM25/向量混合检索和暂存上传可连接外部 Embedding/Qdrant，接入 PostgreSQL 不会自动将向量检索改为 pgvector。每个用户应用独立持有暂存上传和任务，分批上传、提交、进度订阅不能跨用户访问；启用 Qdrant 时，后续用户使用带用户 ID 的独立 collection，Embedding 缓存及索引发布也使用所属用户的仓储。暂存会话和任务在内存中，服务重启后需要重新上传；Embedding 缓存与发布记录持久化，发布保留原比较交换校验。退出登录不代表所有已启动任务已取消。模型传输按 Studio 的响应策略处理：2M UTF-16 限额、complete 的空文本及 finish 原因规则、流连接前重试；成功建立流后不重试。

## HTTP 接口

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

`lunar_api/api/studio/` 负责 HTTP 契约与 SSE，模块内 `services/chat/` 负责聊天生命周期，`services/gateway/` 负责提示词、输出与操作解析，`infrastructure/` 提供模型、文档聊天、Run 和检索适配，`schemas/` 包含运行时协议资源。公共请求限制直接使用 `lunar_api.common.limits`，取消安全的线程卸载使用 `lunar_api.common.blocking`。

```powershell
uv run scripts/postgres.py test
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
```

公共编辑协议维护于[契约目录](../../../../../contracts/lunar-ai-edit-v1/README.md)，包内副本由同步脚本维护；运行时不读取仓库路径。

设置独立 `TEST_DATABASE_URL` 后，`tests/studio/unit/test_postgres_storage.py` 验证 PG 的 Run 重放、重启中断、列表顺序、并发去重、Embedding upsert 和索引发布一致性。项目本地数据库初始化与备份见 [API 说明](../../../README.md#初始化与备份)。数据库迁移未改变单个 API 实例的执行边界。
