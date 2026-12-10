# 架构与模块边界

这是面向个人学习的 Agent 工作平台。Studio、法律搜索与 HTML 引用标注共用一个 React 前端；后端保持**两个服务和一个进程内共享库**，业务采用模块化单体。

## 运行单元与划分依据

| 项目 | 类型 | 职责 | 默认运行方式 |
| --- | --- | --- | --- |
| `services/lunar-api` | 业务服务 | 文档、AI 编辑、法律搜索与引用标注 | 单个 FastAPI 进程，8000 |
| `services/tools` | MCP 能力服务 | 只读资料检索、原文读取及能力身份 | 独立进程，HTTP 4322；支持 stdio |
| `services/lunar-gateway` | Python 共享库 | 模型 HTTP/SSE、响应策略、显式配置加载与实现指纹 | 由 API 进程导入，无独立端口 |

React 开发服务器默认 5100，因此全平台开发组合共三个应用进程：前端、Lunar API、Tools。PostgreSQL 是独立管理的数据基础设施，不改变两个后端业务服务和共享库的划分；Windows 项目本地实例默认 `127.0.0.1:55432`。仅使用 Studio 时可省略 Tools。外部模型 Gateway 和可选的 Embedding/Qdrant 属于外部依赖，`lunar-gateway` 指的是本仓库中的客户端库。

- 文档、Studio、Search、Citations 围绕文件、会话和运行记录协作，Search 与 Citations 还共用会话锁和数据库事务。保留在同一业务进程，便于维护现有数据一致性与执行生命周期。
- Tools 生产默认资料目录为空，原合成示例仅用于测试；独立边界的价值在于 MCP 协议验证、独立发行及其他客户端复用，当前选择保留该边界。
- Gateway 库集中模型传输和响应策略，提示词、业务编排、数据与会话留在 Lunar API。库本身不提供 HTTP 服务或独立任务调度。

documents、studio、search、citations 是四个进程内业务模块，`conversation_service.py` 负责跨模块编排，`common/` 和 `storage/` 分别提供公共业务基础能力与数据库适配。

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
| `services/lunar-api/src/lunar_api/api` | 平台总路由与 Auth、Documents、Studio、Search、Citations 的 HTTP 路由 |
| `services/lunar-api/src/lunar_api/documents` | 文件、审阅案例、保存 HTML 和聊天记录 |
| `services/lunar-api/src/lunar_api/studio` | 文档任务、提案、人工处理、检索与运行日志 |
| `services/lunar-api/src/lunar_api/search` | 法律搜索会话、skill、LangGraph、checkpoint 与 MCP Client |
| `services/lunar-api/src/lunar_api/citations` | HTML 引用识别、自动标注、预览与导出；提供只读正文接口，复用 Search 模型配置 |
| `services/lunar-api/src/lunar_api/auth` | 注册、密码哈希、服务端会话、登录限速和管理员账号操作 |
| `services/lunar-api/src/lunar_api/tenancy.py` | 按已认证用户分派独立业务应用、连接池、文件根及可选向量 collection |
| `services/lunar-api/src/lunar_api/conversation_service.py` | 跨模块会话与文件关联、事务编排，由各用户业务应用创建并注入模块 |
| `services/lunar-api/src/lunar_api/library.py` | 归属用户的资料投影，由共享 Data Bank 聚合，保留文件、案例与检索来源的原始归属 |
| `services/lunar-api/src/lunar_api/common` | 公共错误、协议、并发、线程卸载及不可变文本快照契约 |
| `services/lunar-api/src/lunar_api/storage` | PostgreSQL 连接池、参数绑定与事务适配 |
| `services/tools` | MCP 协议入口、只读资料检索与能力身份 |
| `services/lunar-gateway` | HTTP/SSE 模型传输、显式响应策略与实现指纹 |
| `contracts` | 编辑与运行契约 |
| `experiments/dex` | 独立实验，不作为主线依赖 |

前端按技术职责分类，不设置 `features/`、`modules/` 或平行的 Studio／Search 源码树；统一 `@/` 指向 `src/`，具体放置规则见[源码说明](../frontend/src/README.md)。

Lunar API 使用一个 `pyproject.toml`、`uv.lock`、`.venv`、公开生产入口与 `lunar_api` 命名空间。生产入口 `lunar_api.app:create_app` 管理认证、共享资料聚合、用户应用和 HTTP 策略，并注册统一 OpenAPI。私有业务请求由认证中间件分派，`create_user_app` 按身份创建独立 `app.state`、模块资源和协调器，请求复制自己的 scope，异步任务不会因其他用户请求切换仓储。共享资料通过账号注册表解析归属，只打开目标 Documents/Library 窄资源，不初始化他人的整套业务应用。内部资源不增加进程或端口，应用工厂仅供受保护的分派器和隔离测试使用。

Documents、Studio 与 Search 在各自的 `module.py` 装配资源。`lunar_api/api/routes.py` 统一注册路由，各模块的 HTTP 接口位于 `lunar_api/api/` 下对应的子目录。Search 的 `services/` 承载 Agent、问答和恢复逻辑，`runtime.py` 维护执行身份，`ports.py` 声明注入接口，`app.py` 供隔离模块测试使用。

## 调用关系

```mermaid
flowchart LR
    Web["统一 React 前端 :5100"] --> API
    subgraph Business["Lunar API 进程 :8000"]
        API["FastAPI 统一入口"] --> Auth["认证与 HTTP 访问边界"]
        Auth --> Accounts["auth：注册、登录与账号管理"]
        Auth -->|"初始化用户应用后复验会话"| Tenants["按服务器用户身份分派"]
        Auth --> Library["Data Bank：登录用户共享资料"]
        Library --> SharedDocuments["Documents/Library：归属用户的窄资源"]
        Tenants --> Documents["documents：私有案例与聊天"]
        Tenants --> Studio["studio：文档任务"]
        Tenants --> Search["search：搜索 Agent"]
        Tenants --> Citations["citations：HTML 自动标注"]
        Tenants --> Conversations["每用户 ConversationService"]
        Conversations -->|"同一事务"| Search
        Conversations -->|"同一事务"| Citations
        Search -->|"注入只读文档接口"| Citations
        Studio -->|"本地异步 ChatStore"| Documents
        Studio --> Gateway["lunar_gateway：进程内共享库"]
        Search --> Gateway
        Citations -->|"复用 Search 模型适配"| Gateway
    end
    Search -->|"MCP Client"| Tools["独立 MCP Tools :4322/mcp"]
    Library -->|"MCP 导入：过滤合成示例"| Tools
    Gateway -->|"HTTP/SSE"| Model["外部模型 Gateway"]
```

模块协作使用注入的对象和方法。Studio 的文档聊天适配器与 Search、Citations 复用公共 `run_blocking`，卸载各自链路中的同步存储工作；Search/Citations 的 HTML 解析也在线程中执行。Studio Run 日志仍有同步调用，不能将该封装理解为覆盖所有持久化路径。取消时等待已开始的数据库操作退出，保留会话或轮次锁的有效范围。搜索执行继续校验版本与幂等身份。

每位用户的业务应用创建 `ConversationService`，将它与该用户的一组会话锁注入 Search，并供 Citations 使用；Search 不创建应用层协调器。Citations 的 `CitationDocumentReader` 在模块内部读取所属会话的文档并解析 HTML，对外只返回文件信息、版本和不可变文本块。Search 通过 `DocumentReader` 接口消费该快照，不导入 Citations 的仓储或 HTML 解析实现。只读适配器的实现指纹参与执行身份，解析方式变化后不会沿用不兼容的旧进度。

Search 在用户应用内按会话互斥；`TenantApplications` 在根生命周期中统一提供模型调用容量，`SEARCH_MODEL_CONCURRENCY` 默认 2、范围 1—64，所有用户的 Search/Citations 共用该容量。等待模型容量不会锁住其他会话的元数据操作。这些锁与限流都属于单进程资源。

只有外部能力仍跨协议调用：Search 经 MCP 使用 Tools，模型经 `lunar_gateway` 请求外部 Gateway；可选检索配置仍可连接 Embedding/Qdrant。Tools 的 MCP 接口和 `capabilities/legal` 位于同一个独立服务内部，业务后端不安装其能力实现。

## 登录、权限与请求分派

用户可以自行注册。本地开发启动器默认为 API 开启 `AUTH_LOCAL_ADMIN`，在用户表为空时初始化 `admin` / `Abc123` 并认领现有工作区；API 配置本身默认关闭，也可用启动器 `--no-local-admin` 禁用。初始化在根应用的启动生命周期内执行，认证写事务复查空表；已有任何用户就跳过，不重置密码或启用状态，也不自动登录。未启用初始化时，空库首个注册账号在认证写事务中成为管理员。具体开关优先级及本地密码例外见 [Auth 本地初始化](../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。

后续注册账号为普通用户，私有工作区从空开始，同时可浏览已有共享资料。管理员可创建和管理账号，并管理共享 Data Bank 条目；至少保留一位启用的管理员，不能停用当前账号。共享资料管理不授予他人的会话、Run 或私有编辑工作区读取权，变更角色也不转移工作区所有权。

根认证中间件保护业务 `/api`、SSE、下载及 Swagger/OpenAPI。`/health`、注册状态的公开读取方法，以及注册、登录、退出的公开 POST 方法不要求已有会话；退出仍会撤销所带会话。`OPTIONS` 交由 CORS 策略处理。API 写请求必须带配置允许的 Origin，登录和注册也不例外；Host/Origin 与 CORS 负责 HTTP 访问边界，账号身份与权限由认证模块校验。

登录使用 `lunar_session` Cookie（HttpOnly、SameSite=Lax、Path=/），服务端仅存随机令牌的 SHA-256 摘要，密码使用 Argon2id。`AUTH_SESSION_HOURS` 默认 12，范围 1—168 小时，是固定有效期，读取当前用户不会续期；每个账号最多保留 10 个会话。退出撤销当前会话；改密保留当前会话、撤销其他会话；停用或角色变更撤销目标账号全部会话。HTTPS 应启用 `AUTH_COOKIE_SECURE`。具体字段、限速和接口见 [Auth 说明](../services/lunar-api/src/lunar_api/auth/README.md)。

每次受保护请求先从 Cookie 查询有效会话和启用用户；业务请求等待用户应用初始化完成后，再认证一次，防止等待期间注销、过期或停用的会话进入业务处理器。账号管理和改密在认证事务写锁内复核当前令牌、用户身份及实时权限，创建账号和改密的密码运算结束后也复核。未登录或失效会话返回 401，已登录但无管理权限返回 403；受认证中间件处理的响应带 `private, no-store` 和 `Vary: Cookie`。撤销不会追溯回滚已经提交的操作，也不等同于统一取消所有已开始的服务端流和后台任务。

前端 `AuthProvider` 先验证 `/api/auth/me`，路由守卫在确认登录前不挂载业务页面；只有最新一次身份校验可以更新状态。本标签页的登录、注册和退出按顺序完成 Cookie 写入。其他标签页的账号广播会先清除旧界面再核对当前 Cookie，聚焦、页面恢复和定时检查用于重新验证；初始验证失败显示重试，后台临时网络失败不直接等同于注销。身份改变时中止前端旧请求和流、重置 Redux 并清除旧会话选择，书签 ID 按用户保存；请求版本与 reducer 请求 ID 防止迟到结果写回旧账号文件或聊天状态。浏览器本地存储不保存会话令牌，前端路由守卫也不替代服务端校验。

## 数据与生命周期

Data Bank 沿用 `/files-center`，为所有登录用户聚合现有 Documents 文件和 MCP 快照。源文件、名称、类型、上传者及入库来源仍留在各自命名空间。不同归属用户下相同文件哈希、来源 ID 是独立条目，筛选、计数和分页在聚合后计算。服务端将 12 位资料 ID 映射到归属账号和本地资料标识，再从账号注册表读取真实存储前缀和文件根。

所有登录用户可读和下载，归属用户或当前管理员才可重命名、删除，并受原案例引用保护；权限依据每次请求的当前身份与实际命名空间归属，不依赖上传者显示快照。停用账号的已有共享资料仍可读。配对 PDF/HTML 显示一组。资料所有者和管理员可在 Human Loop 编辑和保存 HTML，管理员通过 Data Bank 写回资料所属工作区。原案例聊天仅所属账号可访问。Search/Citations 附件、聊天、Run 和检查点仍私有。范围和权限字段见 [Data Bank](DATA_BANK.md)。

Tools 使用 `legal-tools/v2` 契约，生产默认目录为空，原合成示例仅用于测试，尚未接入真实 MCP 资料源。已导入的演示快照已删除，对应 ID 返回 404，上传文件、审阅案例、聊天与备份保留。导入仅读取 `synthetic: false` 的 manifest 条目并复验整个目录，快照仍保存在归属用户的 Documents schema。资料入库不会替代 Assistant 现有检索源或自动执行 Embedding，默认空目录下 Search 检索返回空结果。

账号、密码哈希和会话摘要保存在全局 `<基础前缀>_auth`；私有业务数据依靠认证身份选择 PostgreSQL schema、文件根和可选向量 collection，并非数据库行级安全策略（RLS）。共享 Library 只通过已登记的归属用户访问资料。其他请求中的用户 ID、存储前缀、资源 ID 或额外请求头不能切换私有工作区，公开用户资料不暴露存储前缀；他人的私有业务资源仍返回 404。

正式业务元数据和 Agent 检查点统一使用 PostgreSQL，API 与当前业务文件清理必须配置 `DATABASE_URL`，全局基础前缀 `DATABASE_SCHEMA_PREFIX` 默认为 `lunar`。首用户沿用原前缀；后续用户使用不可由客户端修改的独立前缀，覆盖四个业务模块、检索缓存、文件根绑定和检查点。根应用管理全局认证池及按需初始化的用户资源与连接池，跨模块事务在同一用户的业务连接内完成。运行、维护和数据库测试共用 PostgreSQL 实现，不再保留 SQLite 驱动、存储分支或测试适配。各模块 schema 使用 `schema_migrations` 记录已应用版本；业务应用初始化时应用一次，Data Bank 共享读取使用只读 Store，不执行 DDL、不创建目录。缺少配置、连接或初始化失败都会报错。Tools 以独立的内存索引提供只读检索，不使用数据库文件。

原工作区内容仍位于仓库根 Git 忽略的 `data/documents/files/`，新账号的文件根由服务端在 `data/users/<用户 ID>/documents/` 下分配。显式 `DATA_DIR`、CLI `--data-dir` 或启动器绝对路径 `--data-root` 选择整个实例的文件数据根；相对路径仍以 API 项目目录解析，模板 `../../data` 指向仓库根。独立实例验收还需要独立数据库或全局前缀及对应初始化；已有用户的 Documents 文件根会与其数据库绑定，不能任意改目录。发行包找不到源码仓库时，默认文件根为工作目录下的 `data/`。

统一配置使用默认 `data/` 或显式文件根，不再扫描旧服务目录。已验证的历史数据、配置、迁移报告和退役工具代码归档在 `data/backups/`；它们不参与运行和测试。独有演示数据与浏览器评测证据保存在 `data/demos/` 和 `data/reports/`。

| 模块 | PostgreSQL schema 与持久内容 | 本地内容 |
| --- | --- | --- |
| auth | 全局 `lunar_auth`：账号、密码哈希与会话摘要 | 无本地会话令牌文件 |
| documents | `lunar_documents`：文件、案例与聊天元数据 | `documents/files/` |
| studio | `lunar_studio`：Run 与请求缓存；`lunar_retrieval`：Embedding 缓存和索引发布 | 无业务数据库文件 |
| search | `lunar_search`：会话、skill 与执行；`lunar_checkpoints`：可恢复图进度 | 无业务数据库文件 |
| citations | `lunar_citations`：HTML、所属会话、自动标注结果与识别进度 | 无业务数据库文件 |

表中展示默认基础前缀下的全局认证与原工作区业务 schema。新用户使用自己的服务端业务前缀，认证仍查询全局 schema；各工作区的文件根绑定保存在其 `<业务前缀>_metadata`。新用户文件位于 `data/users/<用户 ID>/documents/files/`；若启用 Qdrant，新用户使用独立 collection，原用户保留既有 collection。四个业务模块在各自用户工作区内保持数据所有权。PDF/HTML 按哈希保存在对应目录，元数据和图进度全部保存在 PostgreSQL；PG schema、文件分区、业务模块与部署进程分别定义。数据库迁移不会自动改用 pgvector。

项目独立 PostgreSQL 在 Windows 下载校验过的运行时，macOS/Linux 自动链接本机安装；二进制位于 `.runtime/postgresql/`，集群、连接凭据和日志位于 `data/postgres/`，均由 Git 忽略。`scripts/postgres.py` 显式管理安装、初始化、启停和 API 配置；统一启动器在正常启动 API 且连接匹配项目记录时按需启动本地 PG，`--check` 不启动，退出应用也不停止 PG。当前 SQLite 数据迁移已经完成，旧源快照、校验报告及退役工具归档保留在 `data/backups/`，运行目录中的旧库已移除。新工作副本执行 `init`、`configure` 后由 API 初始化 PostgreSQL 业务表。

Documents 的 `library_files` 持久引用保护 Data Bank 资料，不受临时上传租约或案例删除回收影响；已入库 HTML 编辑生成的新哈希也保留，原已入库版本不自动删除。资料归属用户或当前管理员删除共享审阅组时先保留两份源文件，再按原规则删除案例及聊天，解除分组后按独立文件显示；管理操作不提供私聊读取权。`library_references` 保存经 MCP 取得并复验目录身份的快照，导入成功后可离线查看；删除只影响目标归属工作区的指定来源，不改其他用户或 Tools 原文。对话附件、聊天、运行日志和检查点不作为资料条目移动。

法律对话页面先上传 HTML，再显式调用分析接口；后端校验引用位置后一次性接受并保存标注，聊天提供查看和下载入口，无需人工确认。单独调用上传 API 只保存文档，不会启动后台分析。上传并关联会话、从文件建立会话、删除会话并解除文件关联，由应用层在同一个 PostgreSQL 连接中跨 Search/Citations schema 提交或回滚，并共用事务级写锁域。各模块仍通过自己的仓储方法读写所属表。跨模块事务和并发回归同样直接使用 PostgreSQL。

删除法律会话清理 Search 业务存储中的会话、消息、执行和恢复元数据，解除附件关联；已上传 HTML 及 LangGraph 检查点中的图进度保留。删除文档审阅案例会级联删除 Documents 聊天，但不会自动删除独立的 Studio Run 历史。

Studio 和 Search 分别保存业务结果。Search 会话保留上下文和已确认的用户要求。两者的关键执行步骤另外写入[结构化执行日志](development/services.md#执行日志)，可按 `requestId` 或 `runId` 查询。

根生命周期管理全局数据库和用户应用管理器；每个用户应用持有自己的 HTTP client、业务任务、上传状态和仓储。首次业务访问按需初始化，成功后缓存到进程退出，退出登录不销毁工作区应用。初始化失败、请求取消或初始化遇到关闭时，未被运行生命周期接管的资源会被清理；同步数据库初始化通过 `run_blocking` 等待已开始的线程操作退出，再释放连接池。

原工作区复用主数据库连接池，后续用户各自的私有池最多 4 条连接，连接按需打开、空闲可回收，但池和业务应用本身没有用户级 LRU/TTL 回收。连接预算需累计所有活跃用户的池；项目本地 PostgreSQL 默认 `max_connections=60`，单用户 4 条不代表全平台上限。写事务保留既有串行读改写语义；业务会话锁、上传状态、后台任务、登录限速和模型容量仍由单 API 进程管理，不能仅因接入 PostgreSQL 就启动多个 uvicorn worker 操作同一份业务数据。

## 执行、人工处理与恢复

[Agent Run v1](../contracts/agent-run-v1/README.md) 定义 Studio 运行快照。搜索原始轨迹与 LangGraph checkpoint 归 Search 所有。Studio 使用 `studio-workflow`：同文档与 turn 是一个根 Run，并行摘要分块与 reduce 是步骤；浏览器仍规划分块，后端重启将未完成运行标记中断。

模型提案等待人工处理。接受、拒绝与自动失效分别记录；接受证明编辑器已校验并应用到 SourceDocument，HTML 持久化由单独保存操作完成。聊天历史保存 `runId`，可用它关联运行日志。

Search 运行和恢复测试统一使用官方 PostgreSQL `AsyncPostgresSaver` checkpoint，采用受限序列化设置，不启用 pickle 回退。SQLite Saver 与依赖已从当前项目移除。准备快照后的搜索可以显式恢复，已提交节点不重跑；模型响应尚未提交的节点可能重做。理解阶段在图外，准备前中断不能恢复。checkpoint 和业务结果分别提交，恢复逻辑负责幂等补交终态。

模型、实现或 Tools 资料身份变化后，旧执行进度不能直接沿用；历史指纹保持原值。Tools manifest 绑定其实际实现与保序资料，Search 在执行与恢复边界复核身份，不回退到本地检索副本。

## 配置和开发边界

唯一业务配置入口是 `services/lunar-api/.env`。公共 `AI_*` 提供默认配置，`STUDIO_`、`SEARCH_` 覆盖对应角色；模型凭据留在服务端。`lunar_gateway` 保留不同角色的响应策略：Studio 的 UTF-16 限额和连接前重试，Search 的码点限额、非空校验与零传输重试。共享源码与依赖参与执行身份。

统一开发启动器只管理默认三个进程和端口，不安装依赖，不管理生产部署；DEX 保持独立。当前提供平台账号登录、管理员权限和用户工作区隔离，HTTP 策略仍面向本机 Host/Origin。远程部署还需单独设计 TLS、代理与允许来源、Cookie 安全配置及运行容量，不能只放开监听地址。安装、端口、配置和测试见[服务开发说明](development/services.md)。

## 历史路径与演进条件

| 原业务项目 | 当前模块 |
| --- | --- |
| `services/core-service` | `services/lunar-api/src/lunar_api/documents` |
| `services/orchestrator` | `services/lunar-api/src/lunar_api/studio` |
| `services/legal-search` | `services/lunar-api/src/lunar_api/search` |

旧四个项目目录已从本机清理，包括其旧环境、缓存和重复数据。旧源及退役工具已归档至 `data/backups/`；当前代码不再发现旧项目配置或提供旧数据库导入器。日常数据入口为统一根或显式隔离根，模型配置来自统一 API `.env`。历史文档中的旧路径属于记录时的结构。

当前继续保持两个后端服务和一个进程内共享库。后续出现明确的独立资源与扩缩需求、权限隔离需求或独立发布节奏时，再评估拆分业务模块；届时需要同时设计数据所有权、跨进程一致性、锁与任务生命周期。PostgreSQL 已承接存储，应用的内存锁和任务调度仍按单实例运行。

当前安装和启动命令见[服务开发说明](development/services.md)，各模块的 HTTP 契约与数据规则见 [Lunar API](../services/lunar-api/README.md)。早期服务拆分、旧端口及验收数字保留在[历史阶段记录](SERVICES_ARCHITECTURE_PROGRESS.md)，用于追溯过程。
