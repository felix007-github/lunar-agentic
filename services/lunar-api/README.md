# Lunar API

Lunar API 是项目两个后端服务中的业务服务，采用模块化单体：一个生产入口 `lunar_api.app:create_app`、端口 **8000**、Python 命名空间、一份 uv 环境和锁文件。documents、studio、search、citations 四个业务模块和 Flows 只读查询层在同一进程内协作，引用标注沿用 Search 的配置和数据根。

另一后端服务是独立 [MCP Tools](../tools/README.md)，默认端口 **4322**；[Lunar Gateway](../lunar-gateway/README.md) 是进程内模型传输库，无独立进程或端口。当前划分保持不变，依据见[架构说明](../../docs/ARCHITECTURE.md)。

## 启动

先在仓库根目录运行 `uv run --locked scripts/setup.py`，然后选择统一启动器或单独后端：

```powershell
pnpm dev:platform
uv run --directory services/lunar-api lunar-api
```

两个命令是不同启动方式，不需同时运行。业务 CLI 默认 `127.0.0.1:8000` 且关闭 reload，支持 `--port`、`--data-dir`、`--reload/--no-reload`。Swagger 为 `/docs`；`GET /health` 返回应用状态及业务模块列表，不调用模型、Tools 或创建任务。前端默认 `http://127.0.0.1:5100`；搜索能力需另启 Tools，默认 `http://127.0.0.1:4322/mcp`。

默认开发组合关闭后端自动重载，修改 Python 源码后应重启开发启动器；启动器检测到任一子进程退出时会清理整组自有进程。单独运行 API 时可使用 `--reload`，或停止后重新启动该 API 进程。

## 模块与 API

| 模块 | 职责 | API |
| --- | --- | --- |
| [documents](src/lunar_api/documents/README.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [studio](src/lunar_api/studio/README.md) | 文档 Agent、提案、摘要、人工处理、检索与 Run | `/api/ai-editor` |
| [search](src/lunar_api/search/README.md) | 法律搜索会话、skill、LangGraph 和恢复 | `/api/legal` |
| [citations](src/lunar_api/citations/README.md) | HTML 引用识别、自动标注和结果导出，复用 Search 配置 | `/api/citations` |
| `flows` 查询层 | 会话流程与跨应用运行记录的只读查询，无独立存储 | `/api/flows` |

业务路由及只读 `/api/flows` 查询路由直接注册到同一个应用，没有嵌套旧服务。Studio 使用本地 ChatStore。早期 RSI 改进、发布与记忆治理模块已移除；Search 的会话上下文和已确认用户要求记忆继续保留。对话流程与任务运行查看通过 `/api/flows` 提供，没有事件转发或投递 worker。模块私有存储保持独立，不直接读取另一模块数据库。生产仅启动根 CLI；模块 `create_app` 工厂用于隔离测试。

根 `app.py` 负责跨模块依赖装配。Documents、Studio、Search 通过各自的 `module.py` 提供资源与路由；Search 的 `api/routes.py`、`services/`、`runtime.py` 分别维护 HTTP 契约、业务流程和执行身份，隔离测试工厂位于 `search/app.py`。

### Flows 只读查询

| 方法与路径 | 内容 |
| --- | --- |
| `GET /api/flows/state` | Search 会话索引与业务在线标识 |
| `GET /api/flows/records` | 已保存 Search 执行的会话流程摘要 |
| `GET /api/flows/records/{id}` | 单次 Search 执行的消息与步骤 |
| `GET /api/flows/runs` | Studio 与 Search 的统一运行记录列表 |
| `GET /api/flows/runs/{id}` | 按来源读取单个运行详情 |

`runs` 列表可用 `application=studio` 或 `application=legal-search` 筛选，不传时合并两个来源；详情请求必须携带该参数。`records` 端点只展示 Search 流程，跨应用运行记录使用 `runs` 端点。所有查询读取已保存记录，不调用模型或发起恢复。

## 配置与数据

统一入口是本项目 `.env`，模板见 [.env.example](.env.example)。新安装可参考模板创建配置；已有本地文件请按需编辑。模板的模型字段为空，`STUDIO_AI_PROVIDER=none`，可以启动服务和读取历史，但尚不能执行模型任务。启用 Studio 时需设置 `gateway` 并提供非空端点、租户密钥和模型；Search/Citations 根据端点和模型配置判断是否可调用。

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

地址与凭据由服务端配置。共享模型实现纳入执行身份，历史报告保留原版本，执行与恢复按当前版本校验。

进程环境覆盖文件配置；每层的角色前缀值覆盖同层公共值，显式构造参数覆盖对应配置。`AI_ENV_FILE` 的文件内相对引用以声明文件所在目录解析，环境变量中该路径相对当前工作目录解析；每条引用链包含入口文件在内最多四个文件，拒绝循环引用。

源码 checkout 默认使用仓库根 `data/`，整个目录由 Git 忽略。业务数据按模块保存：

```text
data/
├── documents/  lunar-agent.db、files/
├── studio/     runs.sqlite3、可选 retrieval.db
└── search/     search.sqlite3、checkpoints.sqlite3、citations.sqlite3
```

显式 `DATA_DIR` 或 CLI `--data-dir` 强制使用所选根下的三个子目录，角色路径和旧配置不能覆盖该隔离根。相对值以 API 项目目录 `services/lunar-api` 解析，而非仓库根或启动命令的工作目录；模板 `DATA_DIR=../../data` 因此指向仓库根 `data/`。启动器 `--data-root` 要求绝对路径，并将其传入 `DATA_DIR`。

未提供显式总根时，仍可用 `DOCUMENTS_DATA_DIR`、`STUDIO_DATA_DIR`、`SEARCH_DATA_DIR` 单独指定模块位置。其余模块只有在统一根三个子目录全部存在后才优先使用统一根；目录尚不完整时，Settings 可发现旧三个业务目录的配置和已有数据，作为迁移前兜底，避免部分迁移覆盖旧数据的选择。兼容发现本身不复制或删除文件。已安装包找不到源码仓库时，默认使用当前项目目录（即该场景的工作目录）下的 `data/`。

### 集中已有数据

以下命令供仍有旧布局、尚未集中数据的工作副本使用。不带 `--apply` 仅输出计划；执行迁移前先停止正在读写业务数据的 API：

```powershell
uv run --directory services/lunar-api python -m lunar_api.migrate_data --include-archives
uv run --directory services/lunar-api python -m lunar_api.migrate_data --apply --include-archives
```

默认目标为上述统一数据根，`--target` 可选择其他目标。迁移器拒绝覆盖或合并已有非空目标；若当前三个来源已与目标对应，则返回 `already-configured`，不再复制或切换配置。执行时保留旧源，复制与校验完成后才更新本机 `services/lunar-api/.env` 的 `DATA_DIR`；使用默认目标时为 `../../data`，自定义目标写入对应的相对或绝对路径。

更新已有 `.env` 前会先保存 `.env.before-data-migration-<UTC 时间>` 原文备份；数据压缩备份需另行制作。迁移器不删除源目录；启动器和普通 API 启动也不会自动执行迁移或清理。

`--include-archives` 同时保留独有的演示数据到 `data/demos/from-review/search`，以及旧浏览器评测证据到 `data/reports/browser-evaluations`。其余纯测试缓存不迁移。显式隔离数据根继续适用于新测试和新演示。

本机业务数据已集中到根 `data/`。原始数据和当时的本地配置另行压缩保存在 `data/backups/legacy-layout-56002d743e1b43849fc883547ab6355e.zip`，已逐项完成 SHA/CRC 校验。随后单独清理了旧业务服务目录（含旧 `.env`、虚拟环境、缓存和重复数据）、原 `frontend/.cache/evaluations-browser/` 以及已归档的 API `.env.before-data-migration-*` 副本。备份与清理不是迁移命令的自动行为。

统一 API `.env` 保留现有模型配置，并使用 `DATA_DIR=../../data`；日常启动无需旧服务 `.env`。压缩包包含本地配置，随整个 `data/` 保持 Git 忽略。

本地 `.env`、根 `data/`、数据库、内容文件与缓存均不提交。旧业务服务目录不再提供独立项目或 CLI。当前只支持单实例操作同一份数据，多 uvicorn worker 无法共享现有内存锁和任务调度。

## 执行语义

跨模块会话操作由 `application/conversations.py` 统一编排。上传 HTML 并关联会话、从文件建立会话、删除会话并解除文件关联，都使用同一个 SQLite 附加数据库事务；失败时两份存储一起回滚。模块仓储继续维护各自的数据表，服务划分和数据文件位置保持不变。该事务要求磁盘数据库及默认回滚日志模式，检测到 WAL 等不支持跨文件原子提交的模式时会在业务写入前拒绝操作。

根应用创建该协调器和共享会话锁，再注入 Search 与 Citations 所需的接口。Search 附件问答仅依赖 `DocumentReader` 契约；Citations 的只读适配器负责文件归属检查、存储读取与 HTML 解析，返回不可变文本快照。解析实现指纹也参与 Search 执行身份，避免实现变化后继续不兼容的旧进度。

法律对话页面上传 HTML 后由前端显式调用分析接口，实现自动标注；上传 API 本身只保存初始文档，不创建后台分析任务。删除法律会话会清理业务库中的消息、执行和恢复元数据并解除文件关联，已上传 HTML 和独立的 LangGraph checkpoint 数据保留。

Search 使用会话级锁：同一会话的发送、恢复、重命名、删除和文件关联互斥，不同会话可以独立操作。任务结束或 SSE 取消并完成收尾时释放会话锁；同步存储操作即使收到取消，也会先完成提交或回滚，再释放所有权。取消发生在建立消息、恢复认领或最终提交期间时，分别关闭尚未开始的回复、恢复中断状态或保留已完成结果。

`SEARCH_MODEL_CONCURRENCY` 控制 Search 与 Citations 共享的模型调用并发，默认 `2`，允许 `1`—`64`。等待模型容量不占用事件循环，也不会锁住其他会话的元数据操作。它是单进程并发限制，现有单实例要求不变。

通用错误、JSON/SSE 协议、请求体限制、并发控制和线程卸载位于 `common/`。Search、Citations 和 Studio 文档聊天适配器复用 `run_blocking`，卸载这些链路中的同步存储操作；Search/Citations 的 HTML 解析也在线程中执行，普通同步路由由 FastAPI 线程池处理。Studio Run 日志仍有同步存储调用。源码、测试与浏览器夹具直接导入公共实现，HTTP 响应格式不变。

Studio 的 `agent-run/v1` 日志记录并行摘要分块、提案和人工处理；接受表示编辑器已应用，保存 HTML 是独立动作。服务重启将未完成 Studio Run 标记中断；当前不提供浏览器工作流 checkpoint 续跑。

Search 的已准备聊天搜索使用 SQLite LangGraph checkpoint，可显式恢复。模型或 Tools 身份不兼容时拒绝沿用旧进度。

Studio 与 Search 的执行结果只写入各自的本地日志和业务存储。`flows` 查询层调用模块的仓储方法展示会话步骤和运行记录，不创建数据库、不调用模型，也不执行改进或发布。已有历史 RSI 数据不再读取，原数据与备份保持原状。

## 验证与构建

```powershell
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-api ruff check .
uv run --directory services/lunar-api ruff format --check .
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
uv build --project services/lunar-api
```

业务测试按 `tests/documents`、`tests/studio`、`tests/search`、`tests/citations` 分组，跨模块事务、并发、Flows 与平台入口测试位于 `tests/` 根层，使用 importlib 收集避免重名冲突。模型测试使用替身，MCP 测试使用隔离的真实 Tools 进程。实际模型 smoke 需单独显式执行，会产生模型调用。

公共编辑 Schema 维护入口为[契约目录](../../contracts/lunar-ai-edit-v1/README.md)，包内副本位于 `studio/schemas/contracts`；运行时只读包内资源，不依赖仓库相对路径。wheel/sdist 包含模块资源，发行安装需同时提供声明版本的 `lunar-gateway` 包。

全平台命令与端口见[开发说明](../../docs/development/services.md)，模块依赖方向见[架构说明](../../docs/ARCHITECTURE.md)。
