# Lunar API

唯一业务 FastAPI 应用：一个生产入口 `lunar_api.app:create_app`、端口 **8000**、Python 命名空间、一份 uv 环境和锁文件。内部以 documents、studio、search、loop 四个模块协作，Tools 保持独立 MCP 服务，`lunar_gateway` 是模型传输库。

## 启动

先在仓库根目录运行 `uv run --locked scripts/setup.py`，然后选择统一启动器或单独后端：

```powershell
pnpm dev:platform
uv run --directory services/lunar-api lunar-api
```

两个命令是不同启动方式，不需同时运行。业务 CLI 默认 `127.0.0.1:8000` 且关闭 reload，支持 `--port`、`--data-dir`、`--reload/--no-reload`。Swagger 为 `/docs`；`GET /health` 返回应用与模块状态，不调用模型、Tools 或创建任务。前端默认 `http://127.0.0.1:5100`；搜索能力需另启 Tools，默认 `http://127.0.0.1:4322/mcp`。

## 模块与 API

| 模块 | 职责 | API |
| --- | --- | --- |
| [documents](src/lunar_api/documents/README.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [studio](src/lunar_api/studio/README.md) | 文档 Agent、提案、摘要、人工处理、检索与 Run | `/api/ai-editor` |
| [search](src/lunar_api/search/README.md) | 法律搜索会话、skill、LangGraph 和恢复 | `/api/legal` |
| [loop](src/lunar_api/loop/README.md) | 跨应用 Run、固定评测、审核改进、发布与记忆 | `/api/rsi` |

四组路由直接注册到同一个应用，没有嵌套旧服务。Studio 使用本地 ChatStore，Loop 使用搜索 Runtime 和摘要 LocalExecutor；后台投递调用本地 sink，保留持久 outbox 与接收幂等。模块私有存储保持独立，不直接读取另一模块数据库。生产仅启动根 CLI；模块 `create_app` 工厂用于隔离测试。

## 配置与数据

统一入口是本项目 `.env`，模板见 [.env.example](.env.example)。新安装可参考模板创建配置；已有本地文件请按需编辑。公共 `AI_GATEWAY_ENDPOINT`、`AI_GATEWAY_TENANT_KEY`、`AI_MODEL` 等作为默认值，`STUDIO_`、`SEARCH_`、`LOOP_` 前缀覆盖对应角色，例如：

```dotenv
STUDIO_AI_PROVIDER=gateway
STUDIO_AI_MODEL=approved-document-model
SEARCH_AI_MODEL=approved-search-model
LOOP_AI_MODEL=approved-learning-model
STUDIO_EVALUATION_MODELS=approved-comparison-model
STUDIO_EVALUATION_MODEL_REVISION=unspecified
```

地址与凭据由服务端配置。摘要评测只能选择目录中服务端允许的模型；`unspecified` 不保证同名模型权重固定。共享模型实现纳入运行与评测身份，改名或实现变化后旧报告仍可读，旧验证、发布或恢复必须通过当前版本检查。

进程环境覆盖文件配置；每层的角色前缀值覆盖同层公共值，显式构造参数覆盖对应配置。`AI_ENV_FILE` 的文件内相对引用以声明文件解析，支持最多四层并拒绝循环。

源码 checkout 默认使用仓库根 `data/`，整个目录由 Git 忽略。业务数据按模块保存：

```text
data/
├── documents/  lunar-agent.db、files/
├── studio/     runs.sqlite3、可选 retrieval.db
├── search/     search.sqlite3、checkpoints.sqlite3
└── loop/       chat-state.sqlite3
```

显式 `DATA_DIR` 或 CLI `--data-dir` 强制使用所选根下的四个子目录，角色路径和旧配置不能覆盖该隔离根。相对值以 API 项目目录 `services/lunar-api` 解析，而非仓库根或启动命令的工作目录；模板 `DATA_DIR=../../data` 因此指向仓库根 `data/`。启动器 `--data-root` 要求绝对路径，并将其传入 `DATA_DIR`。

未提供显式总根时，仍可用 `DOCUMENTS_DATA_DIR`、`STUDIO_DATA_DIR`、`SEARCH_DATA_DIR`、`LOOP_DATA_DIR` 单独指定模块位置。其余模块只有在统一根四个子目录全部存在后才优先使用统一根；目录尚不完整时，Settings 可发现旧四个业务目录的配置和已有数据，作为迁移前兜底，避免部分迁移覆盖旧数据的选择。兼容发现本身不复制或删除文件。已安装包找不到源码仓库时，默认使用当前项目目录（即该场景的工作目录）下的 `data/`。

### 集中已有数据

以下命令供仍有旧布局、尚未集中数据的工作副本使用。先停止正在读写业务数据的 API，再显式运行迁移器：

```powershell
uv run --directory services/lunar-api python -m lunar_api.migrate_data --apply --include-archives
```

默认目标为上述统一数据根。迁移器保留旧源，应用阶段将本机 `services/lunar-api/.env` 的 `DATA_DIR` 写为 `../../data`，让日常启动固定读取统一根。迁移器不删除源目录、不自动压缩备份；启动器和普通 API 启动也不会自动执行复制或清理。

`--include-archives` 同时保留独有的演示数据到 `data/demos/from-review/{search,loop}`，以及受控浏览器评测证据到 `data/reports/browser-evaluations`。这些是归档，不导入主评测实验库；其余纯测试缓存不迁移。显式隔离数据根继续适用于新测试和新演示。

本机业务数据已集中到根 `data/`。原始数据和当时的本地配置另行压缩保存在 `data/backups/legacy-layout-56002d743e1b43849fc883547ab6355e.zip`，已逐项完成 SHA/CRC 校验。随后单独清理了旧四个服务目录（含旧 `.env`、虚拟环境、缓存和重复数据）、原 `frontend/.cache/evaluations-browser/` 以及已归档的 API `.env.before-data-migration-*` 副本。备份与清理不是迁移命令的自动行为。

统一 API `.env` 保留现有模型配置，并使用 `DATA_DIR=../../data`；日常启动无需旧服务 `.env`。压缩包包含本地配置，随整个 `data/` 保持 Git 忽略。

本地 `.env`、根 `data/`、数据库、内容文件与缓存均不提交。旧四个服务目录不再提供独立项目或 CLI。当前只支持单实例操作同一份数据，多 uvicorn worker 无法共享现有内存锁和任务调度。

## 执行语义

Studio 的 `agent-run/v1` 日志记录并行摘要分块、提案和人工处理；接受表示编辑器已应用，保存 HTML 是独立动作。服务重启将未完成 Studio Run 标记中断；当前不提供浏览器工作流 checkpoint 续跑。

Search 的已准备聊天搜索使用 SQLite LangGraph checkpoint，可显式恢复。模型或 Tools 身份不兼容时拒绝沿用旧进度。Loop 的固定摘要评测直接调用 Studio 的真实摘要链路，预算、实际尝试和中断证据持久化，不写用户文档、不自动发布策略。

Studio/Search 的业务提交与 Loop 投影仍属于不同事务。本地 sink 失败会留下 outbox 并重试；同进程部署不等于跨库原子事务。

## 验证与构建

```powershell
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-api ruff check .
uv run --directory services/lunar-api ruff format --check .
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
uv build --project services/lunar-api
```

测试按 `tests/documents`、`tests/studio`、`tests/search`、`tests/loop` 分组，使用 importlib 收集避免重名冲突。模型测试使用替身，MCP 测试使用隔离的真实 Tools 进程。实际模型 smoke 需单独显式执行，会产生模型调用。

公共编辑 Schema 维护入口为[契约目录](../../contracts/lunar-ai-edit-v1/README.md)，包内副本位于 `studio/schemas/contracts`；运行时只读包内资源，不依赖仓库相对路径。wheel/sdist 包含模块资源，发行安装需同时提供声明版本的 `lunar-gateway` 包。

全平台命令与端口见[开发说明](../../docs/development/services.md)，模块依赖方向见[架构说明](../../docs/ARCHITECTURE.md)。
