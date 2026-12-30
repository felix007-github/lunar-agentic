# 架构与模块边界

这是面向个人学习的 Agent 工作平台。Studio、Assistant 与 Data Bank 共用一个 React 前端。后端分为业务服务 Lunar API 和 AI 服务 Lunar AI，通过内部认证的 HTTP/流式协议协作。

## 运行单元与划分依据

| 项目 | 类型 | 职责 | 默认运行方式 |
| --- | --- | --- | --- |
| `services/lunar-api` | 业务服务 | 文档、AI 编辑、Assistant 问答与附件 | 单个 FastAPI 进程，8000 |
| `services/lunar-ai` | AI 服务 | Prompt、模型 HTTP/SSE、Agent 推理、RAG 计算与编辑提案 | 独立 FastAPI 进程，8100 |

React 开发服务器默认 5100，默认组合为前端、API 和 AI 三个应用进程。PostgreSQL 独立管理，本地默认 `127.0.0.1:55432`。原 `lunar-gateway` 的传输实现已归入 AI 的 `integrations/models/`，不再独立发行。

- API 是浏览器的唯一业务入口，负责认证、数据范围、文档版本、会话与执行记录。Documents、Studio、Search、Citations 的业务事务及 PostgreSQL 仓储仍在 API。
- AI 服务接收 API 提供的授权资料快照和请求上下文，执行模型、证据选段、结构化输出验证与编辑提案。AI 不连接业务 PostgreSQL，不直接写入用户原文。
- 原始文件与可编辑文档由 API 管理。检索发布身份和版本校验留在 API；Embedding、向量与词法计算属于 AI，派生索引保留原有 namespace 和集合隔离。
- 模型凭据由 AI 服务使用。内部调用使用独立随机令牌，不转发浏览器会话 Cookie；未设置显式令牌时，两个本地服务读取 Git 忽略的 `data/.internal/ai-service.token`。
- API 负责会话协调、请求幂等和历史读取。

## 目录与所有权

| 目录 | 负责内容 |
| --- | --- |
| `frontend/src/app` | 公共导航、路由与页面装配 |
| `frontend/src/{pages,layouts}` | 路由页面、页面框架与面板布局 |
| `frontend/src/{components,hooks}` | UI 展示与 React 生命周期、交互协调 |
| `frontend/src/auth` | 登录与注册、路由守卫、账号管理和前端会话状态 |
| `frontend/src/{services,store,types,models,utils}` | 服务访问、界面状态、类型、记录处理与辅助函数 |
| `frontend/src/assets` | 字体及 `assets/styles` 下的全局与页面样式 |
| `frontend/src/editor` | 产品编辑器装配、插件、源码事务与投影 |
| `services/lunar-api/src/lunar_api/app` | 进程启动、平台和用户依赖装配、HTTP 服务运行 |
| `services/lunar-api/src/lunar_api/api` | 平台总路由、公共 HTTP 配置，以及按 Auth、Documents、Studio、Search、Citations、Data Bank 分组的 HTTP 路由 |
| `services/lunar-api/src/lunar_api/schemas` | 按 Documents、Studio 分组的请求与响应模型和业务契约 |
| `services/lunar-api/src/lunar_api/services` | 按业务分组的账号、资料库、附件、搜索和文档编辑流程，以及跨业务会话协调 `conversations.py` |
| `services/lunar-api/src/lunar_api/repositories` | 按业务分组的查询与持久化，包括文件、会话、运行记录和索引 |
| `services/lunar-api/src/lunar_api/integrations` | Lunar AI 内部 RPC 适配 |
| `services/lunar-api/src/lunar_api/runtime` | 业务资源装配、执行身份和已认证用户的独立工作区 |
| `services/lunar-api/src/lunar_api/common` | 顶层存放公共错误、协议、并发、线程卸载及共享文本契约，`auth/` 与 `studio/` 存放业务专用工具 |
| `services/lunar-api/src/lunar_api/storage` | 顶层存放 PostgreSQL 连接池、事务和迁移，文档编辑锁通知位于 `documents/edit_events.py` |
| `services/lunar-api/tests/applications` | Documents、Search 和 Studio 的隔离测试应用工厂 |
| `services/lunar-ai/src/lunar_ai` | AI 内部接口、Prompt、推理、检索计算、模型客户端及公共契约 |
| `scripts` | 依赖安装、开发启动、PostgreSQL 管理、文档文件回收、公共契约同步与全仓检查 |
| `contracts` | 编辑与运行契约 |
| `experiments/dex` | 独立实验，不作为主线依赖 |

前端按技术职责分类，不设置 `features/`、`modules/` 或平行的 Studio／Search 源码树；统一 `@/` 指向 `src/`，具体放置规则见[源码说明](../frontend/src/README.md)。

Lunar API 使用一个 `pyproject.toml`、`uv.lock`、`.venv`、公开生产入口与 `lunar_api` 命名空间。`lunar_api.app:create_app` 由 `app/bootstrap.py` 提供，`app/components.py` 装配平台和用户级依赖并管理资源生命周期，`app/server.py` 负责 FastAPI 接入和 Uvicorn 运行。生产应用通过 `api/routes.py` 注册业务路由并提供统一 OpenAPI。私有业务请求由认证中间件分派，`create_user_app` 按身份创建独立 `app.state`、模块资源和协调器，请求复制自己的 scope，异步任务不会因其他用户请求切换仓储。共享资料通过账号注册表解析归属，只打开目标 Documents/Library 窄资源，不初始化他人的整套业务应用。内部资源不增加进程或端口，应用工厂仅供受保护的分派器和隔离测试使用。

Lunar API 按职责组织源码，HTTP 接口、业务服务、仓储、Schema、运行时和集成层各自在对应目录内按业务归组。以资料库为例，`api/library/routes.py` 接收 HTTP 请求，`services/library/service.py` 处理条目与入库，`repositories/library/ids.py` 持久化公开 ID。`api/routes.py` 统一注册路由。Documents、Search 和 Studio 从 `runtime/` 下各自的 `resources.py` 装配资源。Search 和 Studio 的内部客户端与接口定义位于 `integrations/` 下各自的子目录。隔离测试应用位于 `services/lunar-api/tests/applications/`，随 API 源码发行包提供。API wheel 只打包 `src/lunar_api/`。

Lunar AI 采用相同的目录组织方式。`app/` 负责启动与依赖装配，`api/internal.py` 提供内部 HTTP 接口。Search 与 Studio 的能力实现位于 `services/`，执行入口位于 `runtime/`。模型传输、Embedding 和向量库连接位于 `integrations/`，AI 编辑协议位于 `schemas/studio/`。各目录对应的职责见 [Lunar AI README](../services/lunar-ai/README.md#能力与边界)。

## 调用关系

```mermaid
flowchart LR
    Web["React :5100"] --> API["Lunar API :8000 · 认证与业务接口"]
    API --> Business["Documents / Studio / Search / Citations · 会话与版本"]
    Business --> Data["PostgreSQL 与原始文件"]
    Business -->|"内部令牌 + 授权快照"| AI["Lunar AI :8100"]
    AI --> Reasoning["Prompt / Agent / 证据问答 / 编辑提案"]
    AI --> Retrieval["Embedding / BM25 / RRF / Qdrant"]
    AI --> Model["外部模型服务 · HTTP/SSE"]
```

模块协作使用注入的对象和方法。Studio 文档聊天、Run 和检索发布链路与 Search、Citations 复用公共 `run_blocking`，在工作线程中执行同步存储操作。Search 和 Citations 的 HTML 解析也在线程中执行。取消时等待已开始的数据库操作退出，保留会话或轮次锁的有效范围。搜索执行继续校验版本与幂等身份。

每位用户的业务应用创建 `ConversationService`，将它与该用户的一组会话锁注入 Search，并供 Citations 使用。Citations 的 `CitationDocumentReader` 读取所属会话的文档并解析 HTML。Search 通过 `DocumentReader` 接口取得文件信息、版本和不可变文本块。

Search 在用户应用内按会话互斥。单会话的创建、重命名、资料范围更新和问答写入在 PostgreSQL 中先取租户共享锁，再取该会话的独占锁。与 Citations 协作的附件关联和删除、启动恢复及迁移继续取租户独占锁，跨 schema 操作共用一个事务。

`TenantApplications` 在 API 根生命周期中统一提供请求侧模型容量。AI 进程另以 `SEARCH_MODEL_CONCURRENCY` 限制实际 Search 模型调用，默认 2、范围 1—64，单个任务内的并行摘要也受限。默认启动配置通过公开服务配置解析器同步读取 AI `.env` 中的该预算。两端容量分别属于各自进程，实际吞吐同时受其限制。

AI 能力通过 `lunar_ai.client.AIClient` 的内部执行接口调用，流式结果逐段返回 API，再转换为前端 SSE。Assistant 的资料检索和问答使用 API 授权后的 Data Bank 资料与会话附件快照。

内部 RPC 在发送流式响应头前校验参数。校验失败返回 HTTP 状态码与 JSON 错误体，开流后的执行失败通过 NDJSON 错误帧报告。[内部 RPC 约定](../services/lunar-ai/README.md#内部-rpc)

AI 启动时冻结实现与按角色计算的有效配置 HMAC 指纹。API 通过内部 `system.identity` 握手获取无密钥的模型描述，为每轮 Search 和 Studio 创建独立绑定客户端。该轮的后续 RPC 携带同一身份 pin。AI 重启后若代码或有效配置改变，旧 pin 返回 409，避免不同实现的结果混用。业务权限、文档版本和索引发布继续独立校验。已完成结果与普通历史可在 AI 离线时读取。

## 登录、权限与请求分派

用户可以自行注册。本地开发启动器默认为 API 开启 `AUTH_LOCAL_ADMIN`，在用户表为空时初始化 `admin` / `Abc123` 并认领现有工作区；API 配置本身默认关闭，也可用启动器 `--no-local-admin` 禁用。初始化在根应用的启动生命周期内执行，认证写事务复查空表；已有任何用户就跳过，不重置密码或启用状态，也不自动登录。未启用初始化时，空库首个注册账号在认证写事务中成为管理员。具体开关优先级及本地密码例外见 [Auth 本地初始化](../services/lunar-api/docs/auth.md#本地默认管理员)。

后续注册账号为普通用户，私有工作区从空开始，同时可浏览已有共享资料。管理员可创建和管理账号，并管理共享 Data Bank 条目；至少保留一位启用的管理员，不能停用当前账号。共享资料管理不授予他人的会话、Run 或私有编辑工作区读取权，变更角色也不转移工作区所有权。

根认证中间件保护业务 `/api`、SSE、下载及 Swagger/OpenAPI。`/health`、注册状态、登录和退出不要求已有会话，退出仍会撤销所带会话。开发模式支持公开注册。配置 `LUNAR_PUBLIC_ORIGIN` 后关闭公开注册，账号由管理员开通。`OPTIONS` 交由 CORS 策略处理。API 写请求必须带配置允许的准确 Origin。Host、Origin 与 CORS 负责 HTTP 访问边界，账号身份与权限由认证模块校验。

登录使用 `lunar_session` Cookie（HttpOnly、SameSite=Lax、Path=/），服务端仅存随机令牌的 SHA-256 摘要，密码使用 Argon2id。`AUTH_SESSION_HOURS` 默认 `24`，范围 1—168 小时，控制会话闲置期限。用户操作触发活动续期，读取当前用户只校验会话。每个账号最多保留 10 个会话。退出撤销当前会话；改密保留当前会话、撤销其他会话；停用或角色变更撤销目标账号全部会话。HTTPS 应启用 `AUTH_COOKIE_SECURE`。具体字段、限速和接口见 [Auth 说明](../services/lunar-api/docs/auth.md)。

每次受保护请求先从 Cookie 查询有效会话和启用用户；业务请求等待用户应用初始化完成后，再认证一次，防止等待期间注销、过期或停用的会话进入业务处理器。账号管理和改密在认证事务写锁内复核当前令牌、用户身份及实时权限，创建账号和改密的密码运算结束后也复核。未登录或失效会话返回 401，已登录但无管理权限返回 403；受认证中间件处理的响应带 `private, no-store` 和 `Vary: Cookie`。撤销不会追溯回滚已经提交的操作，也不等同于统一取消所有已开始的服务端流和后台任务。

前端 `AuthProvider` 先验证 `/api/auth/me`，路由守卫在确认登录前不挂载业务页面；只有最新一次身份校验可以更新状态。本标签页的登录、注册和退出按顺序完成 Cookie 写入。其他标签页的账号广播会先清除旧界面再核对当前 Cookie，聚焦、页面恢复和定时检查用于重新验证；初始验证失败显示重试，后台临时网络失败不直接等同于注销。身份改变时中止前端旧请求和流、重置 Redux 并清除旧会话选择，书签 ID 按用户保存；请求版本与 reducer 请求 ID 防止迟到结果写回旧账号文件或聊天状态。浏览器本地存储不保存会话令牌，前端路由守卫也不替代服务端校验。

## 数据与生命周期

Data Bank 沿用 `/files-center`，为所有登录用户聚合现有 Documents 文件和明确导入的工具资料快照。源文件、名称、类型、上传者及入库来源仍留在各自命名空间。不同归属用户下相同文件哈希、来源 ID 是独立条目，筛选、计数和分页在聚合后计算。服务端将 12 位资料 ID 映射到归属账号和本地资料标识，再从账号注册表读取真实存储前缀和文件根。

所有登录用户可读和下载。重命名和删除资料仅限资料归属用户或当前管理员。停用账号的已有共享资料仍可读。PDF 和 HTML 独立入库、展示和管理。HTML 入库时分配稳定的资料 ID，保存版本、编辑锁和文档聊天归该资料。

管理员与获授 `documentPermission: edit` 的普通用户可在 Human Loop 编辑自己及他人的共享 HTML，正文写回资料所属工作区。普通用户默认只读，资料归属和正文编辑权限分别校验。私有案例聊天及运行记录只对资料归属用户开放，其他用户通过共享入口发起的模型运行归入操作者自己的工作区。范围和权限字段见 [Data Bank](DATA_BANK.md#共享访问与管理权限)。

Data Bank 在 API 的 PostgreSQL 派生索引中缓存当前可读取正文，按资料版本增量刷新。合同路径支持公开 ID、完整名称、公司别名和双方核对。通用问答复用 `pg_trgm`／GIN 按相关性选择授权资料，再把入选正文发送给 Lunar AI。Lunar AI 使用 LangChain 文本分块并保留原文定位，通过 BM25 和可选的 Embedding、Qdrant 进行检索与 RRF 排名融合，再根据证据回答。Data Bank 与 Studio 使用独立派生集合，API 在输出前复验资料版本和引用。配置、边界和评测见 [Data Bank RAG](DATA_BANK_RAG.md)。

Data Bank 的「同步已有资料」为当前用户已有的 Documents 文件建立持久入库引用。既有的非演示检索快照保留在归属用户的 Documents schema 中，可继续从共享资料库查看和检索。

私有工作区和 Data Bank 共享编辑使用同一份 HTML 资料的编辑锁和保存版本。Human Loop 按账号和页面令牌获取 45 秒编辑锁，通过 SSE 续期。API 每次续锁都复核当前会话和编辑权限，续锁本身不会延长登录会话。保存请求先校验编辑权限，再在同一写事务中检查有效锁与 `expected_version`，分别以 403、423 和 409 表示权限不足、锁无效和版本冲突。有效锁要求账号和 `lease_id` 同时匹配。没有有效锁时，API 允许省略 `lease_id`，编辑权限与版本仍须通过校验。详见 [Documents](../services/lunar-api/docs/documents.md#聊天与编辑边界)。

前端跟踪当前正文和最后保存正文的差异，提供离开提示和按账号、文档、窗口隔离的本机草稿。恢复的草稿需由用户保存，保存时仍使用编辑锁和版本校验。草稿记录已应用的正文修改。

API 启动还会为已登记且已经存在的用户 Documents schema 应用待执行迁移，使所属用户尚未登录时的共享资料也能读取保存版本；不会为未初始化的账号创建业务 schema 或文件目录。共享 GET 继续使用免迁移的读取路径。

账号、密码哈希和会话摘要保存在全局 `<基础前缀>_auth`；私有业务数据依靠认证身份选择 PostgreSQL schema、文件根和可选向量 collection，并非数据库行级安全策略（RLS）。共享 Library 只通过已登记的归属用户访问资料。其他请求中的用户 ID、存储前缀、资源 ID 或额外请求头不能切换私有工作区，公开用户资料不暴露存储前缀；他人的私有业务资源仍返回 404。

正式业务元数据使用 PostgreSQL，API 与当前业务文件清理必须配置 `DATABASE_URL`，全局基础前缀 `DATABASE_SCHEMA_PREFIX` 默认为 `lunar`。首用户沿用原前缀，后续用户由服务端分配独立前缀，覆盖四个业务模块、检索发布记录及历史缓存表和文件根绑定。根应用管理全局认证池及按需初始化的用户资源与连接池，跨模块事务在同一用户的业务连接内完成。运行、维护和数据库测试共用 PostgreSQL 实现。各模块 schema 使用 `schema_migrations` 记录已应用版本，业务应用初始化时执行待处理迁移。Data Bank 共享读取使用只读 Store。缺少配置、连接或初始化失败都会报错。

原工作区内容仍位于仓库根 Git 忽略的 `data/documents/files/`，新账号的文件根由服务端在 `data/users/<用户 ID>/documents/` 下分配。显式 `DATA_DIR`、CLI `--data-dir` 或启动器绝对路径 `--data-root` 选择整个实例的文件数据根；相对路径仍以 API 项目目录解析，模板 `../../data` 指向仓库根。独立实例验收还需要独立数据库或全局前缀及对应初始化；已有用户的 Documents 文件根会与其数据库绑定，不能任意改目录。发行包找不到源码仓库时，默认文件根为工作目录下的 `data/`。

统一配置使用默认 `data/` 或显式文件根，不再扫描旧服务目录。已验证的历史数据、配置、迁移报告和退役工具代码归档在 `data/backups/`；它们不参与运行和测试。独有演示数据与浏览器评测证据保存在 `data/demos/` 和 `data/reports/`。

| 模块 | PostgreSQL schema 与持久内容 | 本地内容 |
| --- | --- | --- |
| auth | 全局 `lunar_auth`：账号、密码哈希与会话摘要 | 无本地会话令牌文件 |
| documents | `lunar_documents`：文件、案例与聊天元数据 | `documents/files/` |
| studio | `lunar_studio`：Run 与请求缓存；`lunar_retrieval`：索引发布记录及保留的历史 Embedding 缓存表 | AI 当前 Embedding 缓存仅在进程内 |
| search | `lunar_search`：会话、消息和请求记录 | 无业务数据库文件 |
| citations | `lunar_citations`：HTML 附件、所属会话及既有标注 | 无业务数据库文件 |

表中展示默认基础前缀下的全局认证与原工作区业务 schema。新用户使用自己的服务端业务前缀，认证仍查询全局 schema。各工作区的文件根绑定保存在其 `<业务前缀>_metadata`。新用户文件位于 `data/users/<用户 ID>/documents/files/`。若启用 Qdrant，新用户使用独立 collection，原用户保留既有 collection。四个业务模块在各自用户工作区内保持数据所有权。PDF/HTML 按哈希保存在对应目录，元数据保存在 PostgreSQL。PG schema、文件分区、业务模块与部署进程分别定义。

项目独立 PostgreSQL 在 Windows 下载校验过的运行时，macOS/Linux 自动链接本机安装；二进制位于 `.runtime/postgresql/`，集群、连接凭据和日志位于 `data/postgres/`，均由 Git 忽略。`scripts/postgres.py` 显式管理安装、初始化、启停和 API 配置；统一启动器在正常启动 API 且连接匹配项目记录时按需启动本地 PG，`--check` 不启动，退出应用也不停止 PG。当前 SQLite 数据迁移已经完成，旧源快照、校验报告及退役工具归档保留在 `data/backups/`，运行目录中的旧库已移除。新工作副本执行 `init`、`configure` 后由 API 初始化 PostgreSQL 业务表。

Documents 使用内容哈希存放文件字节，用 HTML 资料 ID 标识独立资料。保存更新当前正文和防冲突版本号，其他资料和有效上传租约继续保护所引用的文件。旧 HTML 链接通过别名指向原资料，历史资料共用正文时仍分别保留身份和聊天。资料归属用户或当前管理员可删除 HTML 资料，其私有文档聊天和编辑锁随之清理。`library_references` 中既有的检索来源快照可离线查看。删除快照只影响目标归属工作区的指定来源。

Assistant 上传 HTML 时保存附件及会话消息。聊天提供查看和下载入口，原文问答按用户提问触发，旧标注仍可查看。上传并关联会话、从文件建立会话、删除会话并解除文件关联，由应用层在同一个 PostgreSQL 连接中跨 Search/Citations schema 提交或回滚，并共用事务级写锁域。各模块通过自己的仓储方法读写所属表。跨模块事务和并发回归直接使用 PostgreSQL。

删除 Assistant 会话会清理会话、消息和关联请求记录，同时解除附件关联。已上传的 HTML 仍可独立查看。删除 Data Bank 的 HTML 同时清理该资料的 Documents 聊天及保存了聊天内容的 Studio 执行记录。

Studio 和 Search 分别保存业务结果。Search 会话保留上下文和已确认的用户要求。两者的关键执行步骤另外写入[结构化执行日志](development/services.md#执行日志)，可按 `requestId` 或 `runId` 查询。

根生命周期管理全局数据库和用户应用管理器；每个用户应用持有自己的 HTTP client、业务任务、上传状态和仓储。首次业务访问按需初始化，成功后缓存到进程退出，退出登录不销毁工作区应用。初始化失败、请求取消或初始化遇到关闭时，未被运行生命周期接管的资源会被清理；同步数据库初始化通过 `run_blocking` 等待已开始的线程操作退出，再释放连接池。

原工作区复用主数据库连接池，后续用户各自的私有池最多 4 条连接，连接按需打开、空闲可回收，但池和业务应用本身没有用户级 LRU/TTL 回收。连接预算需累计所有活跃用户的池；项目本地 PostgreSQL 默认 `max_connections=60`，单用户 4 条不代表全平台上限。写事务保留既有串行读改写语义；业务会话锁、上传状态、后台任务、登录限速和模型容量仍由单 API 进程管理，不能仅因接入 PostgreSQL 就启动多个 uvicorn worker 操作同一份业务数据。

## 执行与人工处理

Studio 使用 `studio-workflow`。同文档与 turn 是一个根 Run，并行摘要分块与 reduce 是步骤。浏览器负责分块规划，后端重启将未完成运行标记中断。[Agent Run v1](../contracts/agent-run-v1/README.md)

模型提案等待人工处理。接受、拒绝与自动失效分别记录；接受证明编辑器已校验并应用到 SourceDocument，HTML 持久化由单独保存操作完成。聊天历史保存 `runId`，可用它关联运行日志。

Assistant 的旧法律检索、Skill 评估和搜索续跑已退役。历史会话保留消息、引用和附件上下文。新提问根据会话记录与当前授权资料生成回答。

## 配置和开发边界

API 业务配置入口是 `services/lunar-api/.env`；模型配置集中到 `services/lunar-ai/.env`，兼容旧 API 文件中的模型设置。公共 `AI_*` 提供默认值，`STUDIO_`、`SEARCH_` 覆盖对应角色；模型和向量服务密钥只保留在 AI 配置对象中，API 保留公开元信息与内部调用令牌。`lunar_ai.integrations.models` 保留不同角色的响应策略：Studio 的 UTF-16 限额和连接前重试，Search 的码点限额、非空校验与零传输重试。共享源码与依赖参与执行身份。

统一开发启动器管理 API、AI、前端三个进程和端口，DEX 保持独立。日常开发使用本机 Host 和 Origin。内网试点在同机 TLS 代理上提供前端和业务 API，使用 `LUNAR_PUBLIC_ORIGIN` 校验公开 HTTPS 域名和写请求来源，并使用 Secure Cookie。安装、端口、配置和测试见[服务开发说明](development/services.md)，部署与账号准入见[单团队内网试点](deployment/INTRANET_PILOT.md)。

## 历史路径与演进条件

| 原业务项目 | 当前模块 |
| --- | --- |
| `services/core-service` | [Documents](../services/lunar-api/docs/documents.md) |
| `services/orchestrator` | [Studio](../services/lunar-api/docs/studio.md) |
| `services/legal-search` | [Search](../services/lunar-api/docs/search.md) |

旧四个项目目录已从本机清理，包括其旧环境、缓存和重复数据。旧源及退役工具已归档至 `data/backups/`；当前代码不再发现旧项目配置或提供旧数据库导入器。日常数据入口为统一根或显式隔离根；模型配置由 AI 读取，兼容已有 API `.env`。历史文档中的旧路径属于记录时的结构。

当前后端为 API 与 AI 两个服务，独立 MCP 入口及依赖已移除。后续若继续拆分业务模块，需要同时设计数据所有权、跨进程一致性、锁与任务生命周期。PostgreSQL 已承接存储，应用的内存锁和任务调度仍按单实例运行。

当前安装和启动命令见[服务开发说明](development/services.md)，各模块的 HTTP 契约与数据规则见 [Lunar API](../services/lunar-api/README.md)。早期服务拆分、旧端口及验收记录见[历史归档](archive/README.md)。
