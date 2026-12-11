# Lunar API

Lunar API 是项目两个后端服务中的业务服务，采用模块化单体。生产入口为 `lunar_api.app:create_app`，端口为 **8000**，共用 Python 命名空间、一份 uv 环境和锁文件。Documents、Studio、Search 与 Citations 在同一进程内协作。

另一后端服务是 [Lunar AI](../lunar-ai/README.md)，默认端口 **8100**，承接模型调用、Agent 推理、Prompt、RAG 计算和编辑提案。API 通过内部认证连接 AI，并负责业务权限、原始文件、版本校验、会话与执行记录。[架构说明](../../docs/ARCHITECTURE.md)

## 启动

先在仓库根目录运行 `uv run --locked scripts/setup.py`，完成下文的 PostgreSQL 初始化与配置，再选择统一启动器或单独后端：

```powershell
uv run lunar-dev
uv run --directory services/lunar-api lunar-api
```

两个命令是不同启动方式，不需同时运行。业务 CLI 默认 `127.0.0.1:8000` 且关闭 reload，支持 `--port`、`--data-dir`、`--reload/--no-reload`。Swagger 为 `/docs`，需登录；公开的 `GET /health` 返回应用状态及业务模块列表，不调用模型或创建任务。前端默认 `http://127.0.0.1:5100`，未登录先进入 `/login`。单独启动 API 时，AI 任务还需启动 Lunar AI（默认 `http://127.0.0.1:8100`）。

默认开发组合关闭后端自动重载，修改 Python 源码后应重启开发启动器；启动器检测到任一子进程退出时会清理整组自有进程。单独运行 API 时可使用 `--reload`，或停止后重新启动该 API 进程。

## 模块与 API

| 模块 | 职责 | API |
| --- | --- | --- |
| [documents](docs/documents.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [library](../../docs/DATA_BANK.md) | Data Bank 入库、共享目录、资料 ID 和合同索引 | `/api/library` |
| [studio](docs/studio.md) | 文档 Agent、提案、摘要、人工处理、检索与 Run | `/api/ai-editor` |
| [Assistant](docs/search.md) | Data Bank 检索、原文与附件问答、引用定位和历史对话 | `/api/legal` |
| [HTML 附件](docs/citations.md) | 上传、预览与下载，读取既有标注 | `/api/citations` |
| [auth](docs/auth.md)（公共能力） | 注册、登录、会话、改密及管理员账号管理 | `/api/auth` |

生产根应用注册认证与业务路由，认证后把私有请求分派给相应用户的业务应用，共享 Data Bank 则聚合各归属用户的 Documents/Library 窄资源。共享读取不会初始化他人的整套业务应用。用户级应用仍在同一进程，Studio 使用本地 ChatStore，Search 保存私有会话上下文，各模块通过接口访问所属用户存储。生产启动使用根 CLI，必须配置 PostgreSQL；内部 `create_user_app` 和模块测试工厂不含完整生产认证边界，不能作为对外部署入口。

Data Bank 的 `/api/library` 对所有登录用户共享 Documents 资料和既有非演示检索快照。底层文件、数据库及上传元数据保留各自归属。配对 PDF/HTML 合为一条，按权限通过资料库接口保存共享正文。原 `/api/files`、`/api/review-cases`、Studio、Search 和 Citations 仍按用户隔离。归属信息由后端根据资料 ID 查询。同步已有资料只收纳已有 Documents 文件。[资料库说明](../../docs/DATA_BANK.md)

资料库上传要求选择文档业务类型，后端校验 `document_type` 枚举并从认证会话记录上传者；列表分别展示文件格式、文档类型及上传者。历史资料保留“原始文档／未分类”的明确状态，不以当前登录身份补填或推断类型。

## 源码组织

`src/lunar_api/` 按代码职责划分目录，`api/`、`services/`、`repositories/`、`schemas/`、`runtime/` 和 `integrations/` 内按业务归组。资料库 HTTP 接口、入库流程和公开 ID 持久化分别位于 `api/library/routes.py`、`services/library/service.py` 和 `repositories/library/ids.py`。

| 目录 | 职责 |
| --- | --- |
| `app/` | 应用启动、平台和用户依赖装配、HTTP 服务运行 |
| `api/` | `auth/`、`citations/`、`documents/`、`library/`、`search/` 和 `studio/` 的 HTTP 接口，根目录的 `routes.py` 负责统一注册，`http.py` 负责公共 HTTP 配置 |
| `schemas/` | `documents/` 和 `studio/` 的请求与响应模型，以及协议定义 |
| `services/` | `auth/`、`library/`、`citations/`、`search/` 和 `studio/` 下的业务规则与流程，跨业务会话协调位于 `conversations.py` |
| `repositories/` | `auth/`、`citations/`、`documents/`、`library/`、`search/` 和 `studio/` 的数据读写、文件存储与查询索引 |
| `integrations/` | `search/` 和 `studio/` 的内部客户端、接口定义与 RPC 适配 |
| `runtime/` | `documents/`、`search/` 和 `studio/` 的资源装配、配置或执行身份，公共用户工作区管理位于 `tenancy.py` |
| `storage/` | 顶层提供 PostgreSQL 连接池、事务和迁移，`documents/` 管理文档编辑锁通知 |
| `common/` | 顶层提供跨业务协议、错误、并发和工具，`auth/` 与 `studio/` 收纳各自专用的工具 |

[`app/bootstrap.py`](src/lunar_api/app/bootstrap.py) 读取启动配置并提供应用工厂。[`app/components.py`](src/lunar_api/app/components.py) 装配平台和用户依赖，管理资源生命周期。[`app/server.py`](src/lunar_api/app/server.py) 将依赖接入 FastAPI 并运行 Uvicorn。`__main__.py` 提供命令行入口，`runtime/tenancy.py` 管理用户应用，`api/routes.py` 统一注册业务路由。

[`common/citation_html.py`](src/lunar_api/common/citation_html.py) 供 Citations、Data Bank 和 Documents 共用 HTML 正文索引或内容安全策略，因此位于 `common/` 顶层。[`storage/documents/edit_events.py`](src/lunar_api/storage/documents/edit_events.py) 提供审阅编辑锁的 PostgreSQL 通知与订阅。

Documents、Search 和 Studio 的隔离测试应用工厂位于 [`tests/applications/`](tests/applications/)，共用的测试入口位于 [`tests/factories.py`](tests/factories.py)。测试目录随源码发行包提供，生产 wheel 只打包 `src/lunar_api/`。

文档文件回收入口位于仓库根目录 [`scripts/document_cleanup.py`](../../scripts/document_cleanup.py)，从仓库根目录运行 `uv run --locked scripts/document_cleanup.py`，默认仅预览。参数与用户存储边界见[文件维护说明](../../scripts/README.md#登录与用户文件维护)。

## 用户与登录

支持自行注册、登录、退出及修改密码。本地 `uv run lunar-dev` 默认在尚无任何账号时初始化 `admin` / `Abc123`，原子认领现有工作区；已有任何账号时不新增、不重置密码或启用状态。可用 `--no-local-admin` 关闭启动器的初始化。API 的 `AUTH_LOCAL_ADMIN` 默认 `false`，直接启动 API 默认不创建账号；未启用初始化时，空库首个注册账号成为管理员。之后注册的账号为普通用户，私有工作区初始为空，同时可浏览已有共享资料。

注册、管理员创建账号、修改和重置密码时，新密码需为 6—128 个字符，保存为 Argon2id 哈希。默认管理员在 API 启动生命周期内初始化，随后使用正常登录流程和权限校验。开关优先级和并发规则见 [Auth 本地默认管理员](docs/auth.md#本地默认管理员)。

业务入口、SSE、文件下载和 API 文档都需要有效登录。公开例外是 `/health`、注册状态查询、注册、登录和退出；CORS 预检不执行业务访问。所有非 GET/HEAD 的 API 请求（预检除外）都要求配置允许的准确 `Origin`，包括公开认证写接口。受保护入口的无效会话返回 401，普通用户访问管理员接口返回 403。

服务端根据会话中的用户身份选择业务资源，不接受客户端指定 schema、文件目录或数据所有者。首个账号保留现有 PostgreSQL 前缀、文件根和 Qdrant collection；后续账号使用服务端分配的业务前缀、`data/users/<32 位十六进制用户 ID>/documents/files/` 和独立的可选 Qdrant collection。这是同库、同应用连接身份下的应用层命名空间隔离，不是 PostgreSQL RLS 或每用户独立数据库账号；其他用户资源在当前工作区不存在，读取、修改、删除和下载按相应接口返回 404。管理员可以创建、停用和管理账号，但不能通过业务 API 阅读其他用户的数据。停用或角色变更会撤销对应账号全部会话，重新启用不恢复旧会话；不能停用当前账号或移除最后一位启用的管理员。

密码使用 Argon2id 加盐哈希。浏览器只持有 HttpOnly、SameSite=Lax、Path=/ 的不透明 `lunar_session` Cookie，数据库保存令牌摘要；会话有效期由 `AUTH_SESSION_HOURS` 配置，默认 `12` 小时，范围 1—168 小时，访问不自动续期。每个账号最多保留 10 个会话。退出只撤销当前会话；修改密码验证当前密码后保留当前会话、撤销其他会话，不延长有效期。认证中间件处理的 API 响应禁止缓存；前端不在 localStorage 中保存登录令牌，退出或身份变化后清除旧请求与界面状态，并阻止迟到的文件列表回写。

当前监听与 Host/Origin 校验限定本机 HTTP 地址，`AUTH_COOKIE_SECURE=false` 对应本地开发。HTTPS 场景应为 `true`，但该标志只控制 Cookie，不能单独启用 HTTPS 或远程部署；还需配套设计 Origin、Host 和代理信任边界，见 [Auth 配置与边界](docs/auth.md#会话与隔离)。

账号管理和改密在认证事务中复验当前令牌、操作者身份和数据库权限，创建账号及改密会在耗时密码工作后再检查。业务请求在用户应用初始化后、进入业务处理前再次认证。会话撤销在后续请求和这些复验点生效，不自动停止已开始的 SSE 或所有后台任务。用户应用按需初始化并缓存到进程退出；初始化失败、取消或与关闭竞争时清理未接管资源，同步初始化等待工作线程结束后才释放资源。原工作区复用主连接池，后续用户各有最多 4 条连接的私有池，连接预算随活跃用户累加，详见 [Auth 运行边界](docs/auth.md#会话与隔离)。

认证与权限 API 统一为 `/api/auth/*`，详见 [Auth 模块](docs/auth.md)。认证和每个用户的业务资源位于同一个 API 进程。所有用户的 Assistant 问答共用 `SEARCH_MODEL_CONCURRENCY` 模型容量。

## 配置与数据

业务配置入口是本项目 `.env`，模板见 [.env.example](.env.example)；模型与向量服务配置由 [Lunar AI](../lunar-ai/README.md) 管理，兼容本文件现有模型字段。新安装可参考模板创建配置；已有本地文件请按需编辑。模板的 `DATABASE_URL` 留空，完成数据库初始化与配置后才能启动正式 API。模型字段为空、`STUDIO_AI_PROVIDER=none` 时仍可读取历史，但尚不能执行模型任务。启用 Studio 时在 AI 配置中设置 `STUDIO_AI_PROVIDER=gateway` 并提供端点、租户密钥和模型。API 只保留公开角色开关、模型信息和内部服务凭据，不再持有上游模型或向量服务密钥。

公共 `AI_GATEWAY_ENDPOINT`、`AI_GATEWAY_TENANT_KEY`、`AI_MODEL` 提供默认值，`STUDIO_`、`SEARCH_` 前缀覆盖对应角色。下面是需替换占位值的模型配置示例：

```dotenv
AI_GATEWAY_ENDPOINT=https://gateway.example/v1
AI_GATEWAY_TENANT_KEY=replace-with-your-key
AI_MODEL=your-approved-model
STUDIO_AI_PROVIDER=gateway
# 可选：为各角色选择不同模型
# STUDIO_AI_MODEL=approved-document-model
# SEARCH_AI_MODEL=approved-search-model
```

上游地址与凭据由 AI 服务配置。新执行固定该轮的 AI 实现与配置身份，历史结果保留原记录。

进程环境覆盖文件配置；每层的角色前缀值覆盖同层公共值，显式构造参数覆盖对应配置。`AI_ENV_FILE` 的文件内相对引用以声明文件所在目录解析，环境变量中该路径相对当前工作目录解析；每条引用链包含入口文件在内最多四个文件，拒绝循环引用。

正式 API 与当前业务文件清理命令必须设置 PostgreSQL `DATABASE_URL`，默认 `DATABASE_SCHEMA_PREFIX=lunar`。根应用管理全局账号与原工作区的主连接池，用户应用管理器另行创建和关闭后续用户的私有池，各模块仓储使用所属用户的 schema；运行、维护和数据库测试均只使用 PostgreSQL，缺少配置、连接或初始化失败都会报错。以下为连接格式示意，密码以本地生成配置为准，不应将实际凭据写入文档或 Git：

```dotenv
DATABASE_URL=postgresql://lunar:<password>@127.0.0.1:55432/lunar_agentic
DATABASE_SCHEMA_PREFIX=lunar
```

| PostgreSQL schema | 所有者与内容 |
| --- | --- |
| `lunar_documents` | Documents：文件元数据、审阅案例、文档聊天 |
| `lunar_studio` | Studio：Run 快照、幂等请求缓存 |
| `lunar_retrieval` | Studio：索引发布记录与保留的历史 Embedding 缓存表 |
| `lunar_search` | Assistant 会话、消息和请求记录 |
| `lunar_citations` | Assistant HTML 附件、会话归属与既有标注 |
| `lunar_auth` | 全局账号、密码哈希与会话令牌摘要 |
| `lunar_metadata` | 原工作区的文件根绑定与历史迁移验证记录 |

表中的 `lunar` 为默认全局前缀，也对应首个账号的原工作区。后续用户的业务表和文件根绑定使用服务端分配的 `user_<24 位十六进制>_<模块名>` schema，账号与登录会话仍在全局 `lunar_auth`。各 schema 位于同一数据库，更改角色不切换数据归属。共享 Data Bank 经认证注册表定位资料，仅读取 Documents/Library 窄资源。`storage/database.py` 适配连接、参数、行与事务，建表及业务 SQL 由所属仓储管理。

源码 checkout 的默认文件根仍是 Git 忽略的 `data/`。上传的 PDF/HTML 保留在 `documents/files/`；本地集群、凭据和备份同样不提交：

```text
data/
├── postgres/   cluster/、connection.json、postgres.log（项目独立实例）
├── documents/  files/（原工作区按内容哈希保存的 PDF/HTML）
├── users/      <用户 ID>/documents/files/（后续用户的独立文件根）
└── backups/    已验证的旧数据快照、迁移报告与退役工具归档
```

显式 `DATA_DIR` 或 CLI `--data-dir` 选择本地文件根，角色路径不能覆盖它。相对值以 API 项目目录 `services/lunar-api` 解析，而非仓库根或启动命令的工作目录；模板 `DATA_DIR=../../data` 因此指向仓库根 `data/`。启动器 `--data-root` 要求绝对路径，并将其传入 `DATA_DIR`。这些选项不改变数据库目标，已迁移数据库会校验绑定的 Documents 文件根；测试或演示需准备独立数据库或 schema 前缀及对应的文件根，不能只改路径后对现有 PostgreSQL 执行操作或清理。

### 项目独立 PostgreSQL

Windows 本地运行文件位于 Git 忽略的 `.runtime/postgresql/`，使用校验过的 PostgreSQL 18.7 二进制；macOS/Linux 自动链接本机安装（macOS 优先 Homebrew `postgresql@18`）。集群、随机生成的连接凭据和日志位于 `data/postgres/`。默认地址为 `127.0.0.1:55432`，应用角色为 `lunar`，不安装系统服务、不绑定外网。以下命令均从仓库根目录执行：

```powershell
uv run scripts/postgres.py install
uv run scripts/postgres.py init
uv run scripts/postgres.py status
uv run scripts/postgres.py start
uv run scripts/postgres.py stop
```

`init` 初始化本地集群、角色、业务库 `lunar_agentic` 和独立测试库 `lunar_agentic_test`，生成 `connection.json`，并启动数据库；它不切换 API 的存储配置。统一启动器在将启动 API 且 `DATABASE_URL` 与本项目记录的本机地址、端口、数据库匹配时自动执行 `start`；`--check` 不启动数据库，远程或其他 PostgreSQL 实例不由它启停。它不会自动安装 PG，也不将数据库纳入应用子进程生命周期，Ctrl+C 保留数据库；单独运行 API 时仍需自行确保数据库已就绪。macOS/Linux 上的 `install` 会自动探测 `pg_config`、Homebrew 和 PATH；未找到 PostgreSQL 18 时先安装它，或改用已有实例配置服务端连接地址。

### 初始化与备份

新工作副本使用项目独立实例时，从仓库根目录执行：

```powershell
uv run scripts/postgres.py install
uv run scripts/postgres.py init
uv run scripts/postgres.py configure
uv run lunar-dev
```

`configure` 为本项目实例写入服务端连接配置；已有迁移状态会继续核对数据库内的验证记录，无迁移状态时只接受空业务库。API 使用配置的 schema 初始化业务表。已有数据库及其 Documents 文件目录必须保持配对，不能只修改 `DATA_DIR` 搬迁文件根。

本机已有业务数据已迁移到 PostgreSQL，业务 ID、聊天顺序与文件内容保持。源快照、文件备份和校验报告继续保存在 `data/backups/postgres-*`，此前的旧布局压缩备份同样保留。

SQLite 存储分支、测试适配及 `migrate_data` / `migrate_postgres` 导入命令已从当前项目退役，旧工具代码另存为 `data/backups/retired-sqlite-code-*.zip`。这些归档不参与启动、安装或测试，不应把旧库重新作为运行存储。

业务配置读取 API `.env`、显式引用、进程环境及构造参数；公开模型信息另与 AI `.env` 同步。AI 使用自己的配置解析加载上游凭据，不再发现已删除的旧服务目录或旧数据库位置。本地 `.env`、根 `data/`、内容文件和缓存均不提交。当前只支持单实例操作同一份数据，多 uvicorn worker 无法共享现有内存锁和任务调度。

## 执行语义

跨模块会话操作由 `src/lunar_api/services/conversations.py` 统一编排。上传 HTML 并关联会话、从文件建立会话、删除会话并解除文件关联，在 PostgreSQL 中共享同一个连接和事务，跨 Search/Citations schema 一起提交或回滚；模块仓储继续维护各自的数据表。写事务通过数据库事务锁保留原有读改写边界，Search 与 Citations 使用同一个锁域。跨模块提交、回滚和并发回归直接验证 PostgreSQL，已移除原附加数据库适配器。

每个用户业务应用创建自己的协调器和会话锁，再注入该用户的 Search 与 Citations。跨模块事务只涉及同一用户的 schema。Search 附件问答使用 `DocumentReader` 契约，由 Citations 的只读适配器负责文件归属检查、存储读取与 HTML 解析，返回不可变文本快照。

Assistant 页面上传 HTML 时保存附件与会话消息。上传、预览和下载直接使用业务存储，原文问答按用户提问触发。删除对话会清理消息及关联请求，解除文件关联后仍可独立访问已经上传的 HTML。

Search 的发送、重命名、删除和文件关联按会话互斥，不同会话可以独立操作。任务结束或 SSE 取消并完成收尾时释放会话锁。同步存储操作即使收到取消，也会先完成提交或回滚，再释放所有权。

`SEARCH_MODEL_CONCURRENCY` 控制 Assistant 的模型调用并发，默认 `2`，允许 `1`—`64`。等待模型容量不占用事件循环，也不会锁住其他会话的元数据操作。容量限制在单 API 进程内实施。

通用错误、JSON/SSE 协议、请求体限制、并发控制和线程卸载位于 `common/`。Search、Citations 和 Studio 文档聊天适配器复用 `run_blocking`，卸载这些链路中的同步存储操作；Search/Citations 的 HTML 解析也在线程中执行，普通同步路由由 FastAPI 线程池处理。Studio Run 日志仍有同步存储调用。源码、测试与浏览器夹具直接导入公共实现，HTTP 响应格式不变。

Studio 的 `agent-run/v1` 日志记录并行摘要分块、提案和人工处理；接受表示编辑器已应用，保存 HTML 是独立动作。重启后各用户的业务应用在首次初始化时处理其未完成 Studio Run 并标记中断；当前不提供浏览器工作流 checkpoint 续跑。

每轮生产 AI 调用会先握手远端 `system.identity` 并绑定角色身份。AI 在轮次中重启且实现或有效配置改变时返回 409，避免混合结果。普通历史和已完成结果重放可在 AI 离线时读取。Studio 和检索客户端使用 API 已解析的地址、令牌与 HTTP 连接池。

Assistant 的旧法律目录、Skill 评估和搜索续跑入口已退役。Assistant 保存会话和请求记录，Studio 保存文档执行结果和人工处理状态。排障可按 `requestId` 或 Studio 的 `runId` 查询[结构化执行日志](../../docs/development/services.md#执行日志)。

## 验证与构建

```powershell
uv run scripts/postgres.py test
uv run --directory services/lunar-api ruff check . ../../scripts/document_cleanup.py
uv run --directory services/lunar-api ruff format --check . ../../scripts/document_cleanup.py
uv run --locked scripts/sync_public_contracts.py --check
uv build --project services/lunar-api
```

构建钩子位于 [`scripts/hatch_build.py`](scripts/hatch_build.py)，由 `pyproject.toml` 注册并自动随源码包发行。服务内 `scripts/` 存放本服务的构建辅助代码；日常维护命令集中在仓库根目录 `scripts/`。

业务测试、平台回归和存储测试分别归入 `tests/` 下的对应子目录，公共夹具、测试工具及其回归保留在根目录。测试使用 importlib 收集避免重名冲突。模型测试使用替身，跨服务边界测试使用隔离的真实 AI HTTP 进程。验证真实模型供应商需要在已登录的业务流程中显式发起调用。

项目本地全量验证优先使用 `uv run scripts/postgres.py test`：它设置 `TEST_DATABASE_URL` 到独立的 `lunar_agentic_test`，同时为子进程清空业务 `DATABASE_URL`，再运行 API 全量 pytest。数据库测试创建随机 schema 前缀，并只清理自己的 schema，不清空业务库。运行时不再提供本地数据库文件作为测试替代。手动运行测试子集时也应保持这两个环境变量的隔离边界。

pre-commit 的 API 测试使用同一完整 PG 入口，不以未配置测试连接而跳过 PG 用例作为提交验证。运行前准备本地实例：首次 `install`、`init`，已有状态由测试命令按需 `start`。单独运行测试子集也必须使用隔离测试连接，不能代替完整提交检查。

连接、绑定、提交/回滚与跨模块事务测试位于 `tests/storage/test_postgres_database.py`，Studio 的 PG 合同测试位于 `tests/studio/unit/test_postgres_storage.py`。数据库迁移不意味着应用已支持多实例，现有内存会话锁和任务生命周期仍要求单个 API 实例。

公共编辑 Schema 维护入口为[契约目录](../../contracts/lunar-ai-edit-v1/README.md)，运行副本唯一位于 `lunar_ai/schemas/studio/contracts`，随 AI wheel/sdist 发行，运行时不依赖仓库相对路径。API wheel 不重复打包这些 JSON；API 的构建 hook 只为 sdist 附带编辑与 Agent Run 的 canonical 契约和测试夹具，供源码发行测试使用。API 测试通过 `tests/contract_resources.py` 定位 checkout 或 sdist 中的契约，不依赖 AI 的 editable 源码目录。发行安装需同时提供声明版本的 `lunar-ai` 包；业务进程使用其客户端与公共契约，AI 计算在独立服务中执行。

全平台命令与端口见[开发说明](../../docs/development/services.md)，模块依赖方向见[架构说明](../../docs/ARCHITECTURE.md)。
