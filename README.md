# Lunar Agentic

以统一 Agent 工作平台为方向的个人学习项目。Studio 提供文档审阅与 AI 编辑，法律搜索提供资料检索与会话恢复，法律对话内支持上传 HTML、AI 引用识别、自动标注与导出；各业务共用一个 React 前端。

后端保持**两个服务和一个进程内共享库**：业务服务 [Lunar API](services/lunar-api/README.md)、能力服务 [MCP Tools](services/tools/README.md)，以及模型传输库 [Lunar Gateway](services/lunar-gateway/README.md)。Lunar API 采用模块化单体，documents、studio、search、citations 四个业务模块和 Flows 只读查询层在同一 Python 环境和进程内协作。

默认开发组合共三个进程：前端 **5100**、Lunar API **8000**、MCP Tools **4322**。Gateway 库由 API 导入，无需启动。Tools 当前提供十条固定合成法律资料，保留独立边界用于 MCP 接入、独立发行和其他客户端复用。DEX 留在独立实验区。

## 应用入口

| 应用 | 用途 | 前端页面 |
| --- | --- | --- |
| [Studio](docs/lunar-studio/ASSISTANT_INTEGRATION.md) | PDF/HTML 文件、文档编辑、摘要与修改提案 | [文件中心](http://127.0.0.1:5100/files-center) |
| [法律搜索](docs/lunar-loop/README.md) | 合成资料检索、引用与会话恢复 | [搜索](http://127.0.0.1:5100/search) |
| 对话流程 | 会话流程图、节点输入输出与跨应用运行记录 | [流程](http://127.0.0.1:5100/flows) |
| [引用标注](services/lunar-api/src/lunar_api/citations/README.md) | 上传 HTML、AI 识别引用、自动标注并导出 | [法律对话](http://127.0.0.1:5100/search) |

Studio 与法律搜索的 [Agent Run v1](contracts/agent-run-v1/README.md) 执行详情位于 `/flows?view=runs`，直接读取源模块已保存的日志。Search 仍保留会话内上下文和已确认用户要求的记忆；已移除的是早期 RSI 的改进、学习、记忆治理与发布流程。接受文档提案表示已应用到编辑器，文件保存另行记录。

## 安装与启动

准备 Git、uv、Python 3.12+、Node.js 22.13+ 和 pnpm 11.1.3，在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
uv run lunar-dev
```

`uv run lunar-dev` 是平台启动器的正式入口；`pnpm dev:platform` 保留为等价别名，供前端优先的工作流使用。二者最终都运行 `scripts/dev.py`。

安装命令同步前后端锁定依赖，并在本仓 Git 工作副本的非 CI/production 环境安装本地 pre-commit；CI、production 或没有 Git 工作副本时跳过钩子安装。安装不创建 `.env` 或模型凭据，新安装需参考 [API 配置模板](services/lunar-api/.env.example) 创建本地配置。启动器使用已有环境，统一端口和公开地址，退出时清理本次创建的进程。

也可分别启动，每条命令使用独立终端：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

只用 Studio 时可通过 `uv run lunar-dev --profile studio` 省略 Tools。`--profile loop` 与全平台均启动 Tools。检查端口、隔离数据和自定义端口见[服务开发说明](docs/development/services.md)。

## 清理依赖与缓存

```powershell
uv run lunar-clean                         # 预览缓存和构建产物
uv run lunar-clean --apply                 # 删除缓存和构建产物
uv run lunar-clean --deps --apply          # 同时删除 node_modules 和 .venv
uv run lunar-clean --all --apply           # 依赖 + 缓存 + 构建产物
uv run lunar-clean --global --apply --yes  # 另清 pnpm store、uv cache 和浏览器下载
```

`data/`、`.git/`、`outputs/` 和 `.env` 永远不会被删除。删除依赖前请先停止平台；检测到 8000/5100/4322 被占用时脚本会拒绝 `--deps`（可用 `--force` 跳过）。等价入口是 `uv run --no-sync scripts/clean.py`。

## 代码地图

```text
lunar-agentic/
├── frontend/                         一个 React 应用，Studio / Search 共用壳层
├── services/
│   ├── lunar-api/                    唯一业务 FastAPI 项目、uv 环境与入口
│   │   └── src/lunar_api/
│   │       ├── documents/            文件、审阅案例与聊天持久化
│   │       ├── studio/               文档 AI、提案、检索和运行记录
│   │       ├── search/               法律搜索 Agent、LangGraph 与 checkpoint
│   │       ├── citations/            HTML 引用识别、自动标注和只读正文接口
│   │       ├── flows/                读取已保存运行记录，无独立存储
│   │       ├── application/          跨模块会话与文件关联事务
│   │       └── common/               协议、并发、线程卸载与共享契约
│   ├── tools/                        独立 MCP 服务，内部包含能力实现
│   └── lunar-gateway/                Python 模型 HTTP/SSE 库，无端口
├── data/                             三个数据分区；Citations 使用 search 分区
├── contracts/                        编辑与运行契约
├── docs/                             当前说明、研究与历史归档
├── scripts/                          安装、开发启动与全仓检查
└── experiments/dex/                  独立 web / API 实验
```

模块职责、调用方向与存储边界见[架构说明](docs/ARCHITECTURE.md)，后端入口见 [services 总览](services/README.md)。[DEX](experiments/dex/README.md) 不进入默认主线启动组合。

## 配置与数据

统一配置入口为 `services/lunar-api/.env`，模板见 [.env.example](services/lunar-api/.env.example)。公共 `AI_*` 提供模型默认值，`STUDIO_`、`SEARCH_` 前缀可覆盖对应角色；浏览器只接收公开地址。`VITE_` 变量会进入前端产物，不用于凭据。

源码仓库的默认业务数据根为 Git 忽略的 `data/`，包含 `documents/`、`studio/`、`search/` 三个子目录。显式 `DATA_DIR`、API 的 `--data-dir` 或启动器的绝对路径 `--data-root` 可选择另一份隔离数据；相对 `DATA_DIR` 以 `services/lunar-api` 为基准，模板中的 `../../data` 指向仓库根目录。

统一根的三个模块目录齐全后，默认读取优先于旧路径兼容发现。迁移器复制既有数据并保留源，旧布局清理由验证压缩备份后的独立操作完成，不是迁移命令的自动行为。本机业务数据已集中到统一根，旧业务服务目录及重复缓存已清理；原始数据和本地配置的已验证压缩备份位于 Git 忽略的 `data/backups/`。日常启动读取统一 API `.env` 中的 `DATA_DIR=../../data`。迁移步骤、路径优先级和归档说明见 [Lunar API](services/lunar-api/README.md#配置与数据)。

## 验证与资料

```powershell
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-gateway pytest -q
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --locked pre-commit run --all-files
```

钩子检查不代替全部浏览器与发行产物验证。完整入口见[服务开发说明](docs/development/services.md)与[前端说明](docs/development/frontend.md)。[文档导航](docs/README.md)区分当前说明、设计参考与历史证据；归档中的路径和测试数量只描述记录时的版本。
