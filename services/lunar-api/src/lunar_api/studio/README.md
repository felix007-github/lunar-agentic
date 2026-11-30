# Studio

Lunar API 的文档 Agent 模块，负责模型请求、修改提案、结构化摘要、检索、人工处理及持久运行记录。路由通过 `module.install()` 注册，资源通过统一 lifespan 注入；生产只启动 [Lunar API](../../../README.md)。

## 执行与模块协作

公开入口保持 `/api/ai-editor/*`。模型只返回语义动作，服务从可信选区和候选构建操作并验证协议、UTF-16 范围、完整字面匹配与批次；编辑器执行最终 SourceDocument 版本校验和应用。摘要继续复用 `services/gateway` 的真实提示词、结构化解析及英文修复。

ChatService 保留轮次锁、上下文预算、提案归属和人工决定幂等。本地 `LocalChatStore` 访问 [documents](../documents/README.md) Store，不经过 HTTP；线程隔离同步存储。接受、拒绝与预览失效分别记录，accepted 不表示文件已保存。

同文档、同 turn 归属一个稳定 runId，并行 summary-chunk 与 reduce 是同一根 Run 的步骤。相同 requestId 和输入返回持久缓存，改变输入或完整 baseVersion 会冲突。`X-Agent-Run-Id`、begin 响应和历史 metadata 关联运行；`GET /api/ai-editor/runs` 与 `/runs/{id}` 读取日志。

运行引擎真实标记为 `studio-workflow`，浏览器仍负责分块规划。服务启动将未完成执行标为 interrupted，等待人工处理的提案保留；当前没有 Studio checkpoint 续跑能力。

## 持久化与投影

Studio 数据目录包含 `runs.sqlite3`（运行与请求缓存）与可选 `retrieval.db`（Embedding 缓存、索引发布）。快照只保存在本模块，不创建 outbox 或向 RSI 投递。人工决定先保存 intent，聊天持久成功后终结 Run，同决定可重交、冲突决定返回 409。

BM25/向量混合检索和暂存上传保留原能力，可连接外部 Embedding/Qdrant。暂存会话和任务在内存中，服务重启后需要重新上传；向量缓存与发布记录持久化。模块重用 `lunar_gateway` 传输，显式保留 2M UTF-16 限额、complete 的旧空文本/finish 语义及流连接前重试；成功建立流后不重试。

## 结构与验证

`api/` 负责 wire 与 SSE，`services/chat/` 负责聊天生命周期，`services/gateway/` 保留提示词/输出与操作解析，`infrastructure/` 提供模型、文档聊天、Run 和检索适配，`schemas/` 包含运行时协议资源。

```powershell
uv run --directory services/lunar-api pytest tests/studio -q
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
```

公共编辑协议维护于[契约目录](../../../../../contracts/lunar-ai-edit-v1/README.md)，包内副本由同步脚本维护；运行时不读取仓库路径。
