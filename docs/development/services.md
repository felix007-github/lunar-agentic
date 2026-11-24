# 后端开发

当前主线由一个 React 前端、一个 [Lunar API](../../services/lunar-api/README.md) 和一个独立 [Tools](../../services/tools/README.md) 服务组成。业务 API 内部包含 documents、studio、search、loop 四个模块。模型客户端 [lunar-gateway](../../services/lunar-gateway/README.md) 是库，无需启动。

## 统一开发启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`，随后：

```powershell
pnpm dev:platform
```

| 组合 | 命令 | 启动进程 |
| --- | --- | --- |
| 全平台 | `pnpm dev:platform` | Tools、Lunar API、前端 |
| 文档与运行观察 | `pnpm dev:platform --profile studio` | Lunar API、前端 |
| 搜索与 Loop | `pnpm dev:platform --profile loop` | Tools、Lunar API、前端 |
| 固定摘要评测 | `pnpm dev:platform --profile evaluations` | Lunar API、前端 |

启动器复用已有虚拟环境，不安装依赖；后端默认关闭自动重载，Vite 保留 HMR。先并行启动后端，健康检查通过后再启动前端，整个启动过程共用一次超时预算。`--no-web` 省略前端，`--check` 只检查环境与端口，`--smoke` 等待就绪后清理本次进程并退出。端口被占用时不会结束已有进程；退出与子进程失败均只回收本次启动的进程树。

默认地址为前端 `127.0.0.1:5100`、API `127.0.0.1:8000`、Tools `127.0.0.1:4322/mcp`。可用 `--web-port`、`--api-port`、`--tools-port` 覆盖，启动器同步子进程的公开地址和来源配置，不改 `.env`。

```powershell
pnpm dev:platform --profile evaluations --web-port 5100 --api-port 8100 --data-root C:/temp/lunar-evaluation
```

`--data-root` 必须是绝对路径；业务数据写入它的四个模块子目录。没有该参数时，由统一 Settings 解析配置，源码仓库默认根 `data/`。健康检查不调用模型；Tools 的 TCP 就绪检查不代替真实 MCP 协议验证。DEX 不进入这些组合。

## 独立命令

以下命令从仓库根目录执行，各持续运行进程使用独立终端：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

Lunar API 的 Swagger 位于 `http://127.0.0.1:8000/docs`，只读健康入口为 `/health`。API CLI 支持 `--port`、`--data-dir`、`--reload/--no-reload`；默认本机 8000 且不重载。Tools 默认 Streamable HTTP，可用 `--transport stdio` 供外部 MCP 客户端管理子进程。

## 配置与数据

业务配置统一读取 `services/lunar-api/.env`，模板为同目录 `.env.example`。公共 `AI_*` 提供默认值，`STUDIO_`、`SEARCH_`、`LOOP_` 前缀覆盖各角色；Studio 模型执行需启用 `STUDIO_AI_PROVIDER=gateway`。固定摘要评测使用 Studio 的 Gateway 与模型名单，例如 `STUDIO_EVALUATION_MODELS`。客户端不能提交任意 Gateway 地址或密钥。

`TOOLS_MCP_URL` 默认 `http://127.0.0.1:4322/mcp`。Search 总是经 MCP 访问 Tools；未启动 Tools 时历史仍可读，需要检索的新任务会返回工具不可用。其余模块可在未连接 Tools 时运行。

源码仓库默认数据位置为根 `data/{documents,studio,search,loop}`，由 Git 忽略。显式 `DATA_DIR`（或 CLI `--data-dir`）强制使用所选根下的四个模块目录，角色路径和旧配置不能覆盖该隔离根。相对路径仍以 API 项目目录解析，故 `services/lunar-api/.env` 模板使用 `DATA_DIR=../../data`；已安装包无源码仓库时，默认使用工作目录下的 `data/`。

没有显式总根时，角色 `*_DATA_DIR` 可指定独立位置；其余模块在统一根四目录齐全后优先读取统一根，不完整时才使用旧配置和数据的兼容发现。集中已有数据前先停止 API，再显式执行：

```powershell
uv run --directory services/lunar-api python -m lunar_api.migrate_data --apply --include-archives
```

迁移器复制数据并保留源，应用阶段将 API `.env` 的 `DATA_DIR` 固定为 `../../data`。它不自动删除旧目录或生成压缩备份；备份验证和旧布局清理需单独执行。本机数据已集中，旧四个服务目录和重复缓存已清理，原始数据和配置的已验证压缩备份保存在 Git 忽略的 `data/backups/`。

独有演示数据归档到 `data/demos/from-review/{search,loop}`，受控浏览器评测证据归档到 `data/reports/browser-evaluations`，不导入主评测库；纯测试缓存不迁移。普通启动和启动器不会自动复制或清理旧数据。完整规则及本机备份文件名见 [Lunar API README](../../services/lunar-api/README.md#配置与数据)。

业务数据所有权仍由模块维持：

| 模块 | 数据 |
| --- | --- |
| documents | `lunar-agent.db` 与 `files/` |
| studio | `runs.sqlite3`、可选 `retrieval.db` |
| search | `search.sqlite3`、`checkpoints.sqlite3` |
| loop | `chat-state.sqlite3`，包括记忆、审核、改进、实验和 Run 投影 |

进程内调用替代原四个业务服务间的 HTTP。Studio 聊天通过本地异步适配器访问 documents；Loop 调用本地搜索运行时和摘要执行器。持久 outbox 与接收幂等保留，模块之间没有跨库原子事务。当前仅支持单实例操作同一数据目录。

## 验证

```powershell
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-api pytest tests/documents tests/studio -q
uv run --directory services/lunar-api pytest tests/search tests/loop -q
uv run --directory services/lunar-api ruff check .
uv run --directory services/lunar-api ruff format --check .
uv run --directory services/lunar-api python scripts/sync_public_contracts.py --check
uv run --directory services/lunar-gateway pytest -q
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --directory services/tools python scripts/check_distribution.py
uv run --locked python -m unittest discover -s scripts/tests -q
```

模块单测使用模型替身和隔离数据。Search 的协议测试会启动隔离 Tools 进程；涉及真实模型的 smoke 或演示会产生调用，需按模块说明显式执行。构建、浏览器及发行安装检查与这些测试是不同验证范围。

API、模块结构和限制分别见 [Lunar API](../../services/lunar-api/README.md)、[架构说明](../ARCHITECTURE.md)与[前端开发说明](frontend.md)。DEX 的独立命令保留在[实验说明](../../experiments/dex/api/README.md)。
