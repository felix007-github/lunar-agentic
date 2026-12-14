# Lunar AI

Lunar AI 是独立的 AI 计算服务，默认监听 `127.0.0.1:8100`。浏览器继续只访问 [Lunar API](../lunar-api/README.md)，API 管理认证、授权、原始文件、文档版本、会话和业务持久化，再将授权快照交给本服务计算。

## 能力与边界

源码位于 `src/lunar_ai/`，一级目录按职责划分，各层内部按业务归组。

| 目录 | 职责 |
| --- | --- |
| `app/` | 应用启动、依赖装配和 HTTP 服务运行 |
| `api/` | 健康检查和内部执行接口 |
| `services/search/` | Data Bank 和会话资料的意图规划、正文检索、证据选段、回答与引用校验 |
| `services/studio/` | AI 编辑、Prompt、提案与操作解析、流式投影及词法检索 |
| `runtime/` | Search 与 Studio 的执行入口、检索资源和配置 |
| `integrations/models/` | OpenAI 兼容的 HTTP/SSE、模型调用策略、重试、超时和错误转换 |
| `integrations/studio/` | Embedding、Qdrant 和检索集成接口 |
| `schemas/studio/` | 编辑协议及运行时 JSON Schema |
| `common/` | 共享辅助逻辑及 Search、Studio 专用错误与协议工具 |
| `client.py`、`identity.py` | 内部 HTTP／NDJSON 客户端、启动身份描述和每轮 pin 校验 |

AI 不导入 `lunar_api`，不连接业务 PostgreSQL，不访问用户文件仓储，也不直接应用文档修改。API 保留版本校验和写入；AI 仅返回答案、证据、提案或派生索引结果。Studio 的索引发布/CAS 和原有 PostgreSQL 数据保持在 API，原有向量集合和租户 namespace 保留。当前 Embedding 缓存为 AI 进程内有界缓存，按模型命名空间和文本摘要复用，重启后可重算；向量和词法索引按授权 collection 隔离。旧 PostgreSQL 缓存表保留，当前 AI 不直接读写该表。

API 管理会话生命周期、请求幂等和结果持久化。Prompt、模型调用、证据计算和编辑推理在本服务执行。公共 Schema 位于包内 `schemas/studio/contracts/`，API 复用相同契约。

Data Bank 的统一检索使用 API 授权的正文与版本快照，LangChain 仅用于文档／分块组件，复用现有 BM25、Embedding、Qdrant 与 RRF 能力。未配置向量时明确使用词法模式；配置后失败明确报错。Data Bank 派生集合与 Studio 索引分开，AI 不接管业务文件、权限和 PostgreSQL。配置、索引生命周期及评测入口见 [Data Bank RAG](../../docs/DATA_BANK_RAG.md)。

## 启动与配置

仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
uv run lunar-dev
# 单独启动 AI（先完成依赖同步）
uv run --directory services/lunar-ai lunar-ai
```

默认组合为 AI 8100、API 8000、前端 5100。`--ai-port` 可覆盖 AI 端口。

模型配置按以下顺序叠加：现有 `services/lunar-api/.env`、本目录 `.env`、进程环境 `AI_ENV_FILE` 指向的文件、普通进程环境。每层先应用公共值，再应用同层 `SEARCH_`、`STUDIO_` 角色前缀；后面的层覆盖前面的层。文件内 `AI_ENV_FILE` 的相对引用以声明文件所在目录解析，进程环境中的引用以工作目录解析。现有模型配置可直接使用；新增 AI `.env` 时只填写需要覆盖的项，空值也会覆盖下层设置。新配置可参考 [.env.example](.env.example)，将模型密钥放在本目录私有 `.env`；API 只保留内部服务地址、内部令牌和公开模型元信息。

日常开发修改配置或后端源码后，重启统一开发组合，使两端的启动预算、资料命名空间和实现一起更新。独立运行服务时，新任务会重新握手获取远端模型描述；API 客户端与 AI 服务仍需使用兼容的协议版本。

`AI_ENV_FILE` 保留原显式配置引用语义，每条引用链包含入口在内最多四个文件，拒绝循环引用。API 使用同一公开配置解析器读取角色开关、模型名称、Qdrant 集合基名及 `SEARCH_MODEL_CONCURRENCY` 启动预算。默认配置也同步读取 AI 专属 `.env` 中的公开值；显式测试配置保持隔离。API 不在 AI 请求中指定上游模型 URL 或密钥。

内部调用使用 `X-Lunar-AI-Token`，拒绝带浏览器 `Origin` 的请求。设置同一 `LUNAR_AI_TOKEN`（至少 24 个不含空白的可打印 ASCII 字符）可显式配置；本地未设置时原子生成 Git 忽略的 `data/.internal/ai-service.token`，两个服务共用。独立安装到仓库以外时应显式配置 token，或为两端设置相同的绝对路径 `LUNAR_INTERNAL_DIR`。不要把内部令牌提供给浏览器。

`LUNAR_AI_CONCURRENCY` 默认 8，限制同时执行的一般内部请求。Data Bank 检索有独立执行槽，额度为 2 与 `LUNAR_AI_CONCURRENCY` 中的较小值。Search 的实际模型调用另受 `SEARCH_MODEL_CONCURRENCY` 限制，默认 2。API 的请求侧预算从同一公开配置同步初始化，两端信号量分别属于各自进程。单个长文任务内的并行摘要也受该上限约束。流式输出必须收到完成帧，提前断开不会被当作成功。取消会关闭内部 HTTP 流及上游任务。

`GET /health` 不需要令牌、不调用模型；`POST /internal/execute` 需要内部认证。服务不提供面向浏览器的业务接口。单独运行两个服务时，AI 停止不影响 API 处理登录、资料读取、已有记录和已完成请求重放；新的 AI 任务明确报错，不回退到 API 本地推理。开发启动器 `lunar-dev` 采用整组失败即退出的策略，任一受管进程退出时会回收同组其他进程。

## 内部 RPC

通过 `POST /internal/execute` 发送 `operation` 和 `payload`，使用 `stream: true` 请求 NDJSON 流。AIClient 支持直接返回的 HTTP 错误和流内错误帧。

| 阶段 | 响应 |
| --- | --- |
| 开流前校验失败 | 返回与非流式调用一致的 HTTP 状态码和 JSON 错误体。例如 Studio 缺少 `request` 返回 `422 invalid-ai-request`，提供的 `request` 不符合 Schema 时返回 `400 invalid-request` |
| 开流后执行失败 | 通过 NDJSON 错误帧报告，例如模型在输出一部分内容后失败 |
| 执行成功 | 按操作发送增量、事件或结果帧，最后发送 NDJSON 完成帧。客户端收到完成帧后才确认成功 |

新增有参数的内部操作使用 `rpc_operation` 注册同步参数校验和异步执行。校验后的输入交给执行函数，模型和向量库调用在执行阶段开始。[RPC 操作注册](src/lunar_ai/runtime/operation.py)

## 请求身份

AI 创建应用时冻结实现指纹，并为 `search`、`studio` 两个角色的有效模型／检索配置计算 HMAC 指纹。带内部认证的 `system.identity` 能力返回 `lunar-ai-identity/v1` 描述，包括模型公开信息及不含密钥的指纹；它不是浏览器公开接口。

API 每个推理或检索轮次获取身份后，使用独立绑定的客户端，在后续 RPC 中携带同一角色和身份 pin。Assistant 问答、Studio 编辑与检索各自在本轮保持身份一致。检索的 describe 与 stage 也使用同一绑定，防止配置变化前后混用。

AI 在本轮中重启且实现或有效配置发生变化时，旧 pin 返回 409，API 不将新旧身份的输出合并为完整结果。新任务可重新握手取得最新远端模型描述；已完成结果重放和普通历史读取不要求 AI 在线。该校验不提供跨版本自动续跑、滚动升级或多实例协调能力。

## 验证与发行

独立服务测试位于 `tests/`，分别归入 `models/`、`platform/`、`search/` 和 `studio/`。

```powershell
uv run --locked --directory services/lunar-ai pytest -q
uv run --locked --directory services/lunar-ai ruff check . ../../scripts/sync_public_contracts.py
uv run --locked --directory services/lunar-ai ruff format --check . ../../scripts/sync_public_contracts.py
uv run --locked scripts/sync_public_contracts.py --check
uv build --project services/lunar-ai --offline
```

构建钩子位于 [`scripts/hatch_build.py`](scripts/hatch_build.py)，由 `pyproject.toml` 注册并自动随源码包发行。服务内 `scripts/` 存放本服务的构建辅助代码；日常维护命令集中在仓库根目录 `scripts/`。

编辑契约在仓库 `contracts/lunar-ai-edit-v1/` 维护，由根目录 [`scripts/sync_public_contracts.py`](../../scripts/sync_public_contracts.py) 同步，构建时也会执行同步。wheel/sdist 自带运行资源；维护脚本仅随 sdist 附带，支持脱离仓库重建，不进入 wheel。原独立 `lunar-gateway` 包已撤下，模型传输实现和测试归入本包。
