# 后端项目

后端保持**两个服务和一个进程内共享库**。业务代码统一在 [Lunar API](lunar-api/README.md)：一个模块化 FastAPI 应用、一个端口、一份依赖清单和 uv 环境；[Tools](tools/README.md) 独立提供 MCP 能力；[Lunar Gateway](lunar-gateway/README.md) 作为 Python 库由 API 导入。

| 项目 | 类型与职责 | 运行方式 |
| --- | --- | --- |
| [lunar-api](lunar-api/README.md) | 业务服务：文件、AI 编辑、法律搜索和引用标注 | `uv run --directory services/lunar-api lunar-api`，端口 8000 |
| [tools](tools/README.md) | 能力服务：MCP 接口与只读资料检索，生产默认目录为空 | `uv run --directory services/tools tools`，HTTP 4322；可选 stdio |
| [lunar-gateway](lunar-gateway/README.md) | 共享库：模型 HTTP/SSE、显式配置辅助和实现指纹 | 发行名 `lunar-gateway`，导入 `lunar_gateway`，无独立进程或端口 |

Lunar API 的业务模块位于同一个 `src/lunar_api` 命名空间：

| 模块 | 职责 | API 前缀 |
| --- | --- | --- |
| [documents](lunar-api/src/lunar_api/documents/README.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [studio](lunar-api/src/lunar_api/studio/README.md) | 文档 Agent、摘要、修改提案、人工处理、检索和 Run | `/api/ai-editor` |
| [search](lunar-api/src/lunar_api/search/README.md) | 搜索会话、skill、LangGraph 与 checkpoint | `/api/legal` |
| [citations](lunar-api/src/lunar_api/citations/README.md) | HTML 引用识别、自动标注与导出，复用 Search 模型配置 | `/api/citations` |
| [auth](lunar-api/src/lunar_api/auth/README.md) | 注册、登录、会话及管理员账号管理 | `/api/auth` |

[Data Bank](../docs/DATA_BANK.md) 通过进程内共享目录聚合各归属用户的 `LibraryService`，接口为 `/api/library`，所有登录用户可读、可下载，归属用户或当前管理员可管理。源文件及元数据保留原处，不搬迁或复制；相同案例的 PDF/HTML 合为一条，他人只读审核不开放原私聊和编辑工作区。非演示检索来源按归属用户及来源 ID 分别管理，对话附件继续私有。Tools 生产默认目录为空，演示快照已删除，旧 ID 返回 404，真实 MCP 资料源尚未接入。服务划分及持久文件引用保护不变。

用户可以自行注册。本地启动器默认在空用户库初始化管理员；未启用该初始化时，首个注册账号成为管理员。原工作区归首个账号，后续用户分别拥有独立的 PostgreSQL schema、文件目录和可选 Qdrant collection，共享 Data Bank 不转移这些底层归属。默认账号及开关见 [Auth 本地初始化](lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。业务 API 与下载均需登录，管理员可管理共享资料，但原案例聊天、Search/Citations 会话、Studio Run 等仍私有。认证仍属于 Lunar API，不增加服务或端口。

生产入口 `create_app` 先校验服务端会话，再通过 `TenantApplications` 按已验证的用户身份选择内部业务应用；内部应用不单独监听端口。全局账号和会话使用 `<基础前缀>_auth`，各用户的业务 schema 与文件根由服务端决定。工作区初始化后再次认证，账号管理和改密在事务内复核会话与权限。公开端点、会话撤销和资源限制见 [Auth 说明](lunar-api/src/lunar_api/auth/README.md)。

Studio 直接调用异步文档聊天适配器。Studio 与 Search 保存各自的业务执行和恢复记录，并输出[结构化执行日志](../docs/development/services.md#执行日志)。业务模块通过接口协作。

`conversation_service.py` 负责跨模块会话与引用关联的事务编排；`storage/` 提供 PostgreSQL 连接池和事务适配，`common/` 提供公共错误、HTTP 协议、请求限制、会话锁、模型并发限制及线程卸载。Search 与 Citations 在同一个 PostgreSQL 数据库的不同 schema 中统一提交或回滚。会话级互斥与模型调用总并发分别控制。Search/Citations 的同步存储操作和 Studio 文档聊天适配器使用公共线程封装，同步路由由 FastAPI 线程池处理。

跨模块协调器在每个用户的业务应用中创建并注入，业务模块不负责装配应用层。Documents、Studio 和 Search 使用各自的 `module.py` 作为装配入口；HTTP 路由统一位于 `lunar_api/api/`，Search 业务逻辑位于 `search/services/`。附件问答通过只读 `DocumentReader` 接口取得当前用户工作区内的文本快照，HTML 解析和会话归属校验留在 Citations 内部。

Search 通过 MCP Client 使用 Tools，不导入 Tools 能力源码。Tools 生产默认目录为空，合成示例仅用于隔离测试，独立边界用于验证 MCP、独立发行及其他客户端复用。模型 Gateway 库只提供传输和响应策略，提示词、业务流程及持久化留在 Lunar API；外部模型 Gateway 是它访问的远端服务。

Documents、Studio、Search、Citations 的数据与会话协作保留在同一业务进程。当前按单实例运行；后续出现明确的独立资源、权限隔离或发布需求时，再评估新的服务边界。完整依据见[架构说明](../docs/ARCHITECTURE.md)。

统一开发入口为根目录 `uv run lunar-dev`，默认启动前端 5100、API 8000、Tools 4322。正式 API 及当前业务文件清理必须配置 PostgreSQL，通过 `DATABASE_URL` 和 `DATABASE_SCHEMA_PREFIX` 选择数据库与模块 schema；运行、维护和数据库测试均只使用 PostgreSQL，缺失或连接失败会明确报错。Windows 项目本地实例默认为 `127.0.0.1:55432`，启动器匹配项目数据库配置后按需启动它，退出应用时不停止数据库。文件内容仍保存在仓库根 Git 忽略的 `data/`，旧数据快照、迁移报告与退役工具归档保留在 `data/backups/`，运行目录中的旧库已清理。显式文件数据根不会自动隔离 PostgreSQL 元数据。Tools 使用内存索引提供只读检索，不使用数据库文件。配置、初始化、测试和独立启动见[服务开发说明](../docs/development/services.md)。DEX API 位于[实验区](../experiments/dex/api/README.md)，不进入主线启动组合。
