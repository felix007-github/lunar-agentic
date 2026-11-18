# Orchestrator

lunar-agent 的 Python 编排服务，使用 **uv** 独立管理依赖、锁文件和虚拟环境。
原 Node AI Service 的全部 HTTP 功能已迁入，默认监听 **8001**，前端地址保持不变。
运行时不依赖 Node，不会代理请求到旧服务。原 Node 服务目录已删除。

## 启动与配置

首次开发先在仓库根目录运行 `uv run --locked scripts/setup.py`，统一安装依赖与提交钩子。
以下命令用于单独同步和启动本服务：

```powershell
cd services/orchestrator
uv sync --locked
uv run orchestrator
```

Core Service 仍需单独运行。如需更换端口，可在当前终端设置 `$env:PORT = "8002"`，
并同步前端端点配置。默认健康检查为 `http://127.0.0.1:8001/health`，
Swagger 为 `http://127.0.0.1:8001/docs`，也可用 `uv run python -m orchestrator` 启动。

首次配置时，在本目录创建 `.env`：

```powershell
Copy-Item .env.example .env
```

然后填写实际配置；已有 `.env` 时直接修改，不要用模板覆盖。迁移时导入的本地
配置可继续使用，旧目录删除后不需要再执行导入脚本。密钥仅保存在 Git 忽略的
运行时文件，不能写入源码。环境变量沿用原名称：

| 配置 | 作用 |
| --- | --- |
| `AI_PROVIDER=none/gateway` | 模型开关；gateway 模式要求下列三项完整 |
| `AI_GATEWAY_ENDPOINT`、`AI_GATEWAY_TENANT_KEY`、`AI_MODEL` | 公司兼容 Gateway 地址、密钥和模型 |
| `AI_TIMEOUT_MS`、`AI_MAX_RETRIES` | 模型请求超时和有限重试 |
| `CORE_SERVICE_BASE_URL` | Core `/api` 地址，默认 `http://127.0.0.1:8000/api` |
| `RETRIEVAL_PROVIDER=none/qdrant` | 混合检索开关 |
| `AI_EMBEDDING_PROVIDER=openai-compatible/model-serving` | Embedding HTTP 协议 |
| `AI_EMBEDDING_ENDPOINT`、`AI_EMBEDDING_API_KEY`、`AI_EMBEDDING_MODEL` | Embedding 服务配置 |
| `AI_EMBEDDING_BATCH_SIZE`、`AI_EMBEDDING_CONCURRENCY` | 批大小和进程内共享的并发上限，默认 64/2 |
| `AI_EMBEDDING_CACHE_VERSION` | 同名模型权重/预处理变化时主动更新，默认 1 |
| `QDRANT_URL`、`QDRANT_API_KEY`、`QDRANT_COLLECTION` | 向量库配置，默认独立集合 `lunar_orchestrator_chunks` |
| `CORS_ORIGINS` | 逗号分隔的前端来源白名单 |

`openai-compatible` 调用 `{endpoint}/embeddings`，要求密钥，例如 TEI endpoint 为
`http://127.0.0.1:18080/v1`。`model-serving` 调用
`{endpoint}/v1/embeddings/{model}`，发送 `texts`、读取 `vectors`，密钥可选。
服务不会自动下载模型。更换向量维度时应使用新 Qdrant 集合。

Embedding 与 Qdrant 是独立依赖；原检索 Compose、模型下载及远程部署文件已随旧
目录删除，当前仓库不提供这些部署资源。可连接已经部署好的服务；远程端口仅绑定
loopback 时，需先建立 SSH 隧道。默认集合 `lunar_orchestrator_chunks` 与旧索引独立，
首次使用需重建索引，原聊天记录继续保存在 Core，无需迁移。

`/health` 是进程存活和配置状态，不会调用模型或探测下游依赖。
未配置模型返回 `503 provider-unavailable`；未配置检索返回 `503 retrieval-unavailable`。

### 本机离线开发：Ollama + Qdrant

公司 Gateway 和 TEI 都不可达时，可以把模型与向量库整体换成本机服务。Ollama 同时
提供聊天和 embedding 的 OpenAI 兼容端点，Qdrant 提供 macOS/Windows/Linux 单文件
二进制，两者都不需要 Docker：

```bash
# 1. embedding 模型（1024 维，与默认 BAAI/bge-m3 一致）
ollama pull bge-m3
# 2. Qdrant：从 https://github.com/qdrant/qdrant/releases 下载对应平台压缩包，
#    解压到 .local/（已 Git 忽略）
# 3. .env 指向本机
#    AI_GATEWAY_ENDPOINT=http://127.0.0.1:11434/v1
#    AI_GATEWAY_TENANT_KEY=ollama
#    AI_MODEL=<ollama list 中的模型>
#    AI_EMBEDDING_ENDPOINT=http://127.0.0.1:11434/v1
#    AI_EMBEDDING_API_KEY=ollama
#    AI_EMBEDDING_MODEL=bge-m3
#    QDRANT_URL=http://127.0.0.1:16333
```

启动并验证：

```bash
cd services/orchestrator
QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__SERVICE__HTTP_PORT=16333 \
QDRANT__STORAGE__STORAGE_PATH="$PWD/.local/qdrant-storage" .local/qdrant
.venv/bin/python -m orchestrator
.venv/bin/python scripts/smoke.py --retrieval
```

Ollama 的 `/v1/embeddings` 满足 `openai-compatible` 协议，Qdrant 集合会按首次向量
维度自动创建。切回公司环境时恢复原 `.env`；embedding 身份变化后缓存 namespace 不同，
需要重建索引。

## 与编辑器的关系

前端 `lunar-editor-core` 提供基础 Source/版本/历史，通用 React 包提供适配器和公式/表格，
lunar-agent App 才安装 AI 协议、Review 与 PDF 页码插件。Orchestrator 返回的 proposal
在 App Preview/Accept 时仍需重新校验，SSE 展示文本不会直接驱动编辑。

Embedding/Qdrant 不可用时，检索流程会失败；手动编辑、Code/Rich 切换和导出可以
独立运行。普通模型聊天/编辑还需要可用 Gateway，历史功能需要 Core。
服务没有内置 BGE-M3，也不会因启动成功就自动启动模型或向量库。
对应代码与权威边界见[数据流](../../frontend/LUNAR_EDITOR_DATA_FLOW.md)。

## 完整接口

| 方法 | 路径 | 能力 |
| --- | --- | --- |
| GET | `/health` | 服务、协议、模型和检索配置状态 |
| POST | `/api/ai-editor/chat` | 普通聊天、范围判断、编辑提案、分块/归并摘要；支持 JSON/SSE |
| GET | `/api/ai-editor/documents/{documentId}/messages` | 聊天历史，支持 `before` 分页 |
| PUT | `/api/ai-editor/documents/{documentId}/turns/{turnId}` | 幂等创建用户轮次 |
| POST | `/api/ai-editor/documents/{documentId}/turns/{turnId}/outcome` | accepted/rejected/stopped/error 上报 |
| POST | `/api/ai-editor/consolidation/chat` | consolidation 对话 |
| POST | `/api/ai-editor/validation` | 只读校验全部 amendment/rule/anchor 关联 |
| POST | `/api/ai-editor/retrieval/index` | 直接创建文档版本索引 |
| POST | `/api/ai-editor/retrieval/index/start` | 开始分批上传 |
| POST | `/api/ai-editor/retrieval/index/{uploadId}/batch` | 有序、幂等追加 chunks |
| POST | `/api/ai-editor/retrieval/index/{uploadId}/commit` | 幂等提交索引 |
| GET | `/api/ai-editor/retrieval/index/{uploadId}/events` | 索引进度 SSE |
| POST | `/api/ai-editor/retrieval/search` | 稠密/BM25+ 检索与 RRF 融合 |

无 `migration-pending` 占位端点。支持原协议中的全部 8 种 wire operation，以及
对应的候选、字面解析、格式化、公式、节点批次和摘要语义动作。产品能力边界以
[AI 编辑能力清单](../../docs/LUNAR_AI_EDITOR_CAPABILITIES.md)为准。

## 目录与边界

```text
src/orchestrator/
├─ api/
│  ├─ routes/              chat、consolidation、retrieval、health
│  ├─ streams.py          SSE 背压、心跳和断开取消
│  └─ handlers.py         有界错误响应
├─ core/                  配置、错误、UTF-16 文本工具
├─ schemas/
│  ├─ contracts/          从原 Zod 生成并随包发布的 JSON Schema
│  ├─ contracts.py        原生结构与关系校验
│  └─ retrieval.py        检索请求/响应模型
├─ services/
│  ├─ chat/               轮次、状态、历史裁剪与落库流程
│  ├─ gateway/            提示词、流式显示投影、输出修复和编辑策略
│  ├─ retrieval.py        检索与索引发布编排
│  └─ uploads.py          分批上传、幂等提交和进度订阅
├─ infrastructure/        Gateway、Core、Embedding、Qdrant、SQLite、BM25 适配
└─ app.py                 生命周期、依赖和路由组装
tests/                    contracts、api、unit、fixtures
scripts/                  真实 smoke，以及保留的历史迁移工具
```

Core 是聊天和最终 HTML 的持久化边界。历史保持原 `chat_messages` 表，无需迁移
已有聊天记录。服务端恢复最近有效历史，最多 6 轮、12K UTF-16 字符；客户端历史
不会覆盖服务端记录。未确认提案、失败和停止记录不进入模型上下文。

SSE `message-delta` 只用于显示，不含操作或坐标；最终结果通过协议校验并完成
持久化后才发送 `result`。存储失败发送错误，不宣告成功。浏览器在生成中断开会
取消模型调用，并独立保存停止状态；已完成回复和已应用结果不会被晚到停止覆盖。
历史保存展示信息和 proposal ID，不保存可重放的操作；接受/拒绝须匹配 proposal ID。

普通回复的 `message` 是字符串，接口整体仍为 JSON/SSE；前端用 Markdown 与 MathLive
渲染显示文字。编辑提案和摘要使用各自的结构化字段，不把 Markdown 当成编辑指令。

模型只返回语义动作，不选择源码坐标。服务端从当前请求的可信选区/候选构建操作，
校验版本、UTF-16 范围、完整字面匹配、原子批次、格式标签和上下文预算，编辑器
仍执行最后的 SourceDocument 校验。分块摘要最多 64 组，保留英文修复和安全输出归一化。

## 性能、持久化与限制

向量缓存与发布记录保存在本服务 `data/retrieval.db`，不打开 Core 数据库。
缓存身份包含 Provider、endpoint、模型、凭据哈希与 cache version，不保存明文密钥。
重复文本复用已有向量；新文档版本只计算未缓存文本，Qdrant 仍写入完整新索引。
新索引全部写入确认后才通过 SQLite 事务发布，失败不替换旧索引；并发发布冲突返回
409，查询在返回前复核版本。日志记录各阶段耗时，不记录正文或密钥。

BM25+ 包含 NFKC、汉字与双字词、前缀和有限模糊匹配，内存 LRU 保留 4 份索引。
它与 MiniSearch 的词法排名不保证逐项相同；真实 smoke 已验证中文语义定位英文文本、
精确条文词法命中和融合结果。完整大文档速度仍需以真实文件基准测量，不能从换语言
推断提速比例。

上传会话与执行任务仍在当前进程内，与旧服务一致；会话闲置 15 分钟后清理，最多
32 个缓存会话，每个最多 100K chunks / 32M UTF-16 字符，请求体最多 64 MiB。
服务重启后需重新上传，已计算向量仍可从持久化缓存复用。当前不是持久化 Worker 队列。
旧向量、失败暂存向量和缓存暂未自动做 TTL 回收；后续可独立补任务恢复与受控清理。
认证、租户权限、限流与集中监控仍是生产化工作，原 Node 服务也未提供这些能力。

## 验证

```powershell
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv build --offline
uv run --locked python scripts/smoke.py
uv run --locked python scripts/smoke.py --retrieval
```

自动化测试使用临时存储与模拟传输，包含真实 TCP 断开测试。35 个 Provider 对照样例
来自旧 Node 实现的真实执行结果，覆盖所有动作类型，并对照首轮完整提示词。
真实 Gateway 问候不写入聊天历史；检索 smoke 在独立集合中使用专用的三条测试文本。

## 协议维护与打包

公共 AI wire 协议的唯一维护入口是
[`contracts/lunar-ai-edit-v1`](../../contracts/lunar-ai-edit-v1/README.md)，
其中 `schemas/` 维护七份公共 JSON Schema，`fixtures/` 维护前后端共用样例。
编辑器 core/react 组件在 web-components 仓库维护，AI 业务协议由本项目维护。

修改公共 Schema 后，从本目录运行：

```powershell
uv run --locked python scripts/sync_public_contracts.py
uv run --locked python scripts/sync_public_contracts.py --check
uv run --locked pytest tests/contracts -q
```

`src/orchestrator/schemas/contracts/` 中的 `edit_request`、`edit_response`、
`provider_result`、`proposal`、`exchange`、`node_reference`、`node_operation` 是自动同步的发布副本，
不要直接编辑。测试会检测副本漂移；wheel/sdist 构建会自动同步，sdist 包含公共契约，
可以独立重建。Python 运行时只使用包内 Schema，不访问仓库相对路径。

模型内部输出、检索、validation 与聊天存储等服务专用 Schema 仍在上述包目录维护。
Schema 不能表达的关系约束仍由 `schemas/contracts.py` 原生校验，模型提示词继续由
`services/gateway/prompts.json` / `prompts.py` 维护。

已移除引用旧 Node 服务的 Schema/Provider 导出、Node 对照验证和环境导入脚本。
现有 Provider 对照样例保留为行为回归基线；若模型行为有意改变，需审查对应期望，
不能通过重新生成样例掩盖回归。此流程不再依赖已删除的 Node 源码。
