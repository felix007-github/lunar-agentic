# 后端开发

当前后端保持**两个服务和一个进程内共享库**：[Lunar API](../../services/lunar-api/README.md) 为业务服务，[Tools](../../services/tools/README.md) 为独立 MCP 能力服务，[Lunar Gateway](../../services/lunar-gateway/README.md) 为无独立端口的模型传输库。配合 React 前端，默认开发组合共三个进程。

业务 API 采用模块化单体，包含 documents、studio、search、citations 四个业务模块。模块职责见[架构说明](../ARCHITECTURE.md)。

## 统一开发启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`，随后：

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

`--data-root` 必须是绝对路径；业务数据写入它的三个模块子目录。没有该参数时，由统一 Settings 解析配置，源码仓库默认根 `data/`。健康检查不调用模型；Tools 的 TCP 就绪检查不代替真实 MCP 协议验证。DEX 不进入这些组合。

## 独立命令

以下命令从仓库根目录执行，各持续运行进程使用独立终端：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

Lunar API 的 Swagger 位于 `http://127.0.0.1:8000/docs`，只读健康入口为 `/health`。API CLI 支持 `--port`、`--data-dir`、`--reload/--no-reload`；默认本机 8000 且不重载。Tools 默认 Streamable HTTP，可用 `--transport stdio` 供外部 MCP 客户端管理子进程。

## 配置与数据

业务配置统一读取 `services/lunar-api/.env`，模板为同目录 `.env.example`。公共 `AI_*` 提供默认值，`STUDIO_`、`SEARCH_` 前缀覆盖各角色；Studio 模型执行需启用 `STUDIO_AI_PROVIDER=gateway`。客户端不能提交任意 Gateway 地址或密钥。

`TOOLS_MCP_URL` 默认 `http://127.0.0.1:4322/mcp`。Search 的资料检索经 MCP 访问 Tools；无附件的新聊天在进入意图判断前也需要工具 manifest，包括问候消息。未启动 Tools 时历史仍可读，已完成请求可命中缓存；文档编辑、HTML 引用识别和有附件的文档问答可以在 Tools 离线时运行。Tools 当前只提供十条固定合成资料，不调用模型。

`SEARCH_MODEL_CONCURRENCY` 控制 Search 与 Citations 共享的模型调用容量，默认 `2`，范围 `1`—`64`。同会话互斥与模型容量分别控制，不同会话可以独立操作；当前仍按单个 API 进程管理锁和任务。

源码仓库默认数据位置为根 `data/{documents,studio,search}`，由 Git 忽略。显式 `DATA_DIR`（或 CLI `--data-dir`）强制使用所选根下的三个模块目录，角色路径和旧配置不能覆盖该隔离根。相对路径仍以 API 项目目录解析，故 `services/lunar-api/.env` 模板使用 `DATA_DIR=../../data`；已安装包无源码仓库时，默认使用工作目录下的 `data/`。

没有显式总根时，角色 `*_DATA_DIR` 可指定独立位置；其余模块在统一根三目录齐全后优先读取统一根，不完整时才使用旧配置和数据的兼容发现。集中已有数据前先停止 API，再显式执行：

```powershell
uv run --directory services/lunar-api python -m lunar_api.migrate_data --apply --include-archives
```

迁移器默认仅输出计划，添加 `--apply` 才复制、校验并切换配置。已有非空目标会被拒绝覆盖；来源已与目标一致时返回 `already-configured`。默认目标下 API `.env` 的 `DATA_DIR` 写为 `../../data`，自定义 `--target` 会写入对应路径；切换前另存已有 `.env` 原文备份。源目录保留，数据压缩备份与旧布局清理需单独执行。本机数据已集中，迁移时的旧业务服务目录已清理，原始数据和配置的已验证压缩备份保存在 Git 忽略的 `data/backups/`。

`--include-archives` 会将独有的搜索演示数据归档到 `data/demos/from-review/search`。纯测试缓存不迁移。普通启动和启动器不会自动复制或清理旧数据。完整规则及本机备份文件名见 [Lunar API README](../../services/lunar-api/README.md#配置与数据)。

业务数据所有权仍由模块维持：

| 模块 | 数据 |
| --- | --- |
| documents | `lunar-agent.db` 与 `files/` |
| studio | `runs.sqlite3`、可选 `retrieval.db` |
| search | `search.sqlite3`、`checkpoints.sqlite3` |
| citations | Search 数据根内的 `citations.sqlite3`，保存 HTML 与自动标注结果 |

四个业务模块在同一 API 进程内协作。Studio 聊天通过本地异步适配器访问 documents，应用层协调 Search 与 Citations 的跨库事务，附件问答通过只读接口取得 Citations 文本快照。文档运行状态、会话历史和搜索恢复记录由各自模块保存。当前按单实例操作同一数据目录。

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
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-api pytest tests/documents tests/studio -q
uv run --directory services/lunar-api pytest tests/search -q
uv run --directory services/lunar-api pytest tests/citations -q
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
