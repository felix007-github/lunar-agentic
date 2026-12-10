# 后端开发

当前后端保持**两个服务和一个进程内共享库**：[Lunar API](../../services/lunar-api/README.md) 为业务服务，[Tools](../../services/tools/README.md) 为独立 MCP 能力服务，[Lunar Gateway](../../services/lunar-gateway/README.md) 为无独立端口的模型传输库。配合 React 前端，默认开发组合共三个应用进程；PostgreSQL 作为数据基础设施单独管理。

业务 API 采用模块化单体，包含 documents、studio、search、citations 四个业务模块。模块职责见[架构说明](../ARCHITECTURE.md)。

## 统一开发启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`，再完成下文的 PostgreSQL 初始化及配置。已配置项目独立实例的日常启动：

```powershell
uv run lunar-dev
```

| 组合 | 命令 | 启动进程 |
| --- | --- | --- |
| 全平台 | `uv run lunar-dev` | Tools、Lunar API、前端 |
| 文档工作台 | `uv run lunar-dev --profile studio` | Lunar API、前端 |

启动器复用已有虚拟环境，不安装依赖；后端默认关闭自动重载，Vite 保留 HMR。先并行启动后端，健康检查通过后再启动前端，整个启动过程共用一次超时预算。`--no-web` 省略前端，`--check` 只检查环境与端口，`--smoke` 等待就绪后清理本次进程并退出。端口被占用时不会结束已有进程；退出与子进程失败均只回收本次启动的进程树。

默认组合下修改 Python 源码后需重启开发启动器加载改动。单独运行 API 时可使用 `--reload`；Tools 的资料与实现身份在创建服务时冻结，修改后同样需要重启。

默认地址为前端 `127.0.0.1:5100`、API `127.0.0.1:8000`、Tools `127.0.0.1:4322/mcp`。可用 `--web-port`、`--api-port`、`--tools-port` 覆盖，启动器同步子进程的公开地址和来源配置，不改 `.env`。

```powershell
uv run lunar-dev --profile studio --web-port 5100 --api-port 8100 --data-root C:/temp/lunar-studio
```

`--data-root` 必须是绝对路径；内容文件使用它的三个模块子目录。没有该参数时，由统一 Settings 解析配置，源码仓库默认根 `data/`。独立验收需先准备独立 PostgreSQL 数据库或 schema 前缀及匹配的文件根；已迁移库会校验绑定的 Documents 目录，单改 `--data-root` 不会切换或隔离元数据，也不能任意搬迁文件根。该目录不提供文件数据库替代。健康检查不调用模型；Tools 的 TCP 就绪检查不代替真实 MCP 协议验证。DEX 不进入这些组合。

## 独立命令

以下命令从仓库根目录执行，各持续运行进程使用独立终端：

```powershell
pnpm --dir frontend dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

Lunar API 的 Swagger 位于 `http://127.0.0.1:8000/docs`，只读健康入口为 `/health`。API CLI 支持 `--port`、`--data-dir`、`--reload/--no-reload`；默认本机 8000 且不重载。Tools 默认 Streamable HTTP，可用 `--transport stdio` 供外部 MCP 客户端管理子进程。

## 登录、权限与排查

未登录访问业务页面会进入前端 `/login`。`uv run lunar-dev` 默认在空用户库创建 `admin` / `Abc123` 并沿用现有数据；已有账号时不新增或重置。可用 `--no-local-admin` 关闭初始化；直接启动 API 默认关闭，规则见 [Auth 本地默认管理员](../../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。未启用时，空库首个注册账号成为管理员；后续账号私有工作区从空开始，但可浏览和下载共享 Data Bank。归属用户或当前管理员可管理共享资料，原案例、聊天和运行记录仍私有。业务 API、SSE、下载及 Swagger/OpenAPI 均要求登录，`/health` 仍公开；注册状态及注册、登录、退出允许匿名调用，写请求仍要求允许的 `Origin`，CORS 预检不读取业务数据。

公开注册、管理员创建账号和改密仍要求 10—128 个字符，本地默认密码仅在空库初始化时例外。会话使用 HttpOnly Cookie，`AUTH_SESSION_HOURS=12` 为默认固定有效期，不因页面活动自动续期；`AUTH_COOKIE_SECURE=false` 用于本地 HTTP，经 HTTPS 提供页面时应设为 `true`。退出撤销当前会话，改密撤销其他会话，停用或角色变化撤销该账号全部会话。重新启用账号不会恢复旧会话。

私有业务请求认证后按用户初始化资源，初始化后再次校验会话；共享 Data Bank 从认证注册表定位目标 Documents/Library 窄资源，不初始化他人整套应用。账号管理、改密及共享资料写入各自复核当前身份和权限。前端菜单、路由守卫和状态清理不替代后端授权。撤销会话阻止后续认证通过，不表示自动终止所有已启动的流或后台任务。

| 响应 | 排查方向 |
| --- | --- |
| `401` | Cookie 缺失、会话过期或已撤销；重新登录，不将存储前缀或用户 ID 当作凭据 |
| `403` | 当前账号缺少管理权限，例如普通用户修改他人共享资料；也可能为 Host/Origin 不符合策略，写 API 需配置允许的页面来源 |
| `404` | 资源不存在或私有资源不属于当前用户；共享 Library 使用完整共享 ID，旧未限定 ID 只查本人范围 |
| `503` | 认证数据库或用户工作区初始化暂不可用，查看服务端状态；不通过跳过认证绕过错误 |

HTTP 契约、账号规则和实现边界以 [Auth 说明](../../services/lunar-api/src/lunar_api/auth/README.md)为准；前端会话同步见[前端开发说明](frontend.md)。

日常开发使用前端同源 `/api` 代理，并保持浏览器主机名一致，`localhost` 和 `127.0.0.1` 的 Cookie 不互通。当前 Settings 与 HTTP 策略只允许配置端口下的本机 HTTP 来源和 Host；HTTPS 或远程部署还需相应的来源、代理及 Host 设计，不能仅修改 `AUTH_COOKIE_SECURE` 或监听地址。

## 配置与数据

业务配置统一读取 `services/lunar-api/.env`，模板为同目录 `.env.example`。公共 `AI_*` 提供默认值，`STUDIO_`、`SEARCH_` 前缀覆盖各角色；Studio 模型执行需启用 `STUDIO_AI_PROVIDER=gateway`。客户端不能提交任意 Gateway 地址或密钥。

`TOOLS_MCP_URL` 默认 `http://127.0.0.1:4322/mcp`。Search 的资料检索经 MCP 访问 Tools；无附件的新聊天在进入意图判断前也需要工具 manifest，包括问候消息。未启动 Tools 时历史仍可读，已完成请求可命中缓存；文档编辑、HTML 引用识别和有附件的文档问答可以在 Tools 离线时运行。Tools 生产默认资料目录为空，不调用模型；原合成示例已移入测试夹具，不随服务启用，默认检索正常返回空结果。

`SEARCH_MODEL_CONCURRENCY` 控制整个平台 Search 与 Citations 共享的模型调用容量，默认 `2`，范围 `1`—`64`，不会按注册用户数放大。私有会话锁和任务资源仍按用户隔离；共享 Data Bank 只改变资料授权可见性。当前仍按单个 API 进程管理后台任务和登录限速。

### PostgreSQL 与本地文件

正式 API 与当前业务文件清理命令必须配置 PostgreSQL `DATABASE_URL`，`DATABASE_SCHEMA_PREFIX` 默认为 `lunar`。Documents、Studio、Search、Citations、检索缓存和 LangGraph 检查点使用同一个数据库中的独立 schema，HTTP API 和模块所有权保持不变。运行、维护和数据库测试均只使用 PostgreSQL，缺少配置或连接失败会阻止启动或当前操作。模块测试工厂必须显式提供测试配置和隔离 PostgreSQL 数据库。

项目独立实例使用 PostgreSQL 18.7：Windows 下载校验过的运行时，macOS/Linux 自动链接本机安装（macOS 优先 Homebrew `postgresql@18`）。运行文件在 `.runtime/postgresql/`，集群与私有连接配置在 `data/postgres/`，默认仅监听 `127.0.0.1:55432`。这些路径由 Git 忽略，不安装系统服务。首次准备：

```powershell
uv run scripts/postgres.py install
uv run scripts/postgres.py init
```

`init` 初始化并启动本地数据库，准备业务库 `lunar_agentic` 和独立测试库 `lunar_agentic_test`，生成私有连接配置，不修改 API `.env`。随后执行：

```powershell
uv run scripts/postgres.py configure
```

`configure` 写入项目独立实例的服务端配置。已有迁移状态时继续核对数据库内的验证记录；无迁移状态只接受空业务库，再由 API 初始化业务表。已有迁移数据不再需要执行 SQLite 导入命令。完整规则见 [API 初始化与备份说明](../../services/lunar-api/README.md#初始化与备份)。

日常 `uv run lunar-dev` 将启动 API 时，会先核对 `DATABASE_URL` 是否匹配本项目记录的 `127.0.0.1`、端口和数据库，仅匹配时自动确保本地 PG 已启动；`--check` 不启动，远程或其他 PostgreSQL 实例不由它启停。仍可独立使用 `uv run scripts/postgres.py start`、`status`、`stop` 管理实例。PG 不纳入应用子进程生命周期，启动器退出或 Ctrl+C 不停止数据库。其他平台可自行准备 PostgreSQL 并配置 `DATABASE_URL`；连接凭据只保留在服务端本地配置中。

源码仓库默认文件根为 Git 忽略的 `data/`：原工作区 PDF/HTML 在 `data/documents/files/`，后续用户分别在 `data/users/<用户 ID>/documents/files/`。显式 `DATA_DIR`（或 CLI `--data-dir`）选择整个实例的文件根，角色路径不能覆盖它。相对路径以 API 项目目录解析，故模板使用 `DATA_DIR=../../data`；已安装包无源码仓库时，默认使用工作目录下的 `data/`。这些设置不改变 PostgreSQL 目标或用户身份，也不能替换已绑定的用户文件根。

### 已完成迁移与备份

主业务数据和 LangGraph 检查点已经迁入 PostgreSQL。运行目录不再保留旧数据库文件；源快照、文件内容备份和校验报告继续保存在 `data/backups/postgres-*`，旧布局压缩备份不变。退役的 SQLite 存储及导入工具代码另存为 `data/backups/retired-sqlite-code-*.zip`，不进入当前安装或测试。

统一配置不再发现旧业务服务目录。普通启动和启动器不会复制、备份或清理业务数据。需要更换 PostgreSQL 目标或绑定文件根时，应按完整数据恢复或搬迁操作处理，不能仅修改 `DATA_DIR`。

### 数据所有权

账号与会话位于全局 `<基础前缀>_auth`。各用户保留四个模块、检索缓存、文件根绑定和检查点 schema；首用户沿用原前缀和 `data/documents/files/`，后续用户使用 `user_<24 位十六进制>` 前缀、`data/users/<32 位账号 ID>/documents/files/` 及可选 Qdrant collection。共享 Data Bank 聚合既有归属，不复制文件或元数据；通过认证注册表将共享 ID 的归属用户映射到真实存储，不接受客户端 schema 或路径。其他私有接口仍按当前身份选择工作区，这是应用层隔离而非 RLS。下面展示原工作区默认名称：

| 模块 | PostgreSQL | 本地内容 |
| --- | --- | --- |
| documents | `lunar_documents` | `documents/files/` |
| studio | `lunar_studio`、`lunar_retrieval` | 无业务数据库文件 |
| search | `lunar_search`、`lunar_checkpoints` | 无业务数据库文件 |
| citations | `lunar_citations` | 无业务数据库文件 |
| 文件根绑定 | `lunar_metadata` | 登记当前用户 Documents 目录 |

四个业务模块在同一 API 进程内协作。Studio 聊天通过本地异步适配器访问 documents，应用层协调 Search 与 Citations 在同一 PostgreSQL 连接中的跨 schema 事务，附件问答通过只读接口取得 Citations 文本快照。跨模块提交、回滚与并发测试直接验证 PostgreSQL。文档运行状态、会话历史和搜索恢复记录由各自模块保存。数据库迁移未改变内存会话锁、模型容量和后台任务的进程边界，当前仍使用单个 API 实例。

用户业务应用按需创建并缓存至 API 进程退出。原工作区复用主连接池，后续用户各有最大 4 条连接的私有池；空闲连接可回收，但应用及池对象不会按退出登录自动销毁。初始化失败、取消或遇到服务关闭时，会等待已开始的同步初始化结束再释放所拥有的资源。多个用户的连接预算需要合计，不能按单个池上限估算整个平台容量；完整限制见 [Auth 运行边界](../../services/lunar-api/src/lunar_api/auth/README.md)。

## 按用户维护文件

文件回收是服务端维护命令，需使用可信终端中的数据库配置，不是开放的 HTTP 接口。不传 `--user-id` 时只处理原工作区；为其他账号维护时，用账号管理列表中的实际 ID 替换示例。默认仅预览，确认结果后再加 `--apply`：

```powershell
uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files
uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files --user-id '0123456789abcdef0123456789abcdef'
```

命令从既有全局账号记录解析用户的存储前缀和目录，不接受任意 schema。未知账号、未初始化的业务元数据或文件根不匹配时拒绝执行，不会新建空库后清理文件。`--data-dir` 只能与选中用户的配置目录一致；备份不参与该维护命令。

## 执行日志

API 进程将关键业务事件以单行 JSON 写到标准输出。日志包含时间、应用、事件名和可用的关联 ID。用 `requestId` 查询一次请求，用 `runId` 查询 Studio 同一轮任务下的多次请求。引用标注可用 `documentId` 和 `conversationId` 查询。

默认开发启动器为 API 输出加上 `[api]` 前缀。本地可保存输出，再按关联 ID 查找：

```powershell
uv run lunar-dev | Tee-Object -FilePath data/lunar-dev.log
# 在另一终端替换为实际的请求或运行 ID
rg -F '<requestId 或 runId>' data/lunar-dev.log
```

日志记录步骤状态、耗时、计数和错误类别。应用正文、模型提示词和凭据由各业务模块受控处理。会话历史、Studio 运行状态与 Search checkpoint 仍由各自的业务存储负责。

## 验证

```powershell
uv run scripts/postgres.py test
uv run --directory services/lunar-api ruff check .
uv run --directory services/lunar-api ruff format --check .
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
uv run --directory services/lunar-gateway pytest -q
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --directory services/tools python scripts/check_distribution.py
uv run --locked python -m unittest discover -s scripts/tests -q
```

模块单测使用模型替身和隔离数据。Search 的协议测试会启动隔离 Tools 进程；涉及真实模型的 smoke 或演示会产生调用，需按模块说明显式执行。构建、浏览器及发行安装检查与这些测试是不同验证范围。

项目本地推荐 `uv run scripts/postgres.py test`：它将 `TEST_DATABASE_URL` 指向独立的 `lunar_agentic_test`，同时清空子进程的业务 `DATABASE_URL` 后运行 API 全量 pytest。数据库测试再创建随机前缀 schema，并只清理自己的数据。运行数据库用例需要可用的独立测试连接，不能再用 SQLite 替代。手动运行模块子集时，也需沿用相同的测试环境隔离配置。

pre-commit 的 `lunar-api-tests` 同样执行完整 PG 回归，并验证与运行时相同的 PostgreSQL 实现。先准备项目实例：首次执行 `postgres.py install` 和 `init`，后续测试会按需启动已初始化的实例。修改 `scripts/postgres.py` 也会触发 API 与启动器相关检查；模块子集通过不替代完整提交检查。

API、模块结构和限制分别见 [Lunar API](../../services/lunar-api/README.md)、[架构说明](../ARCHITECTURE.md)与[前端开发说明](frontend.md)。DEX 的独立命令保留在[实验说明](../../experiments/dex/api/README.md)。
