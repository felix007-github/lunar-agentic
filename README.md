# Lunar Agentic

以统一 Agent 工作平台为方向的个人学习项目。Studio 提供文档审阅与 AI 编辑，Loop 提供法律资料搜索、运行观察和改进评测；两者共用一个 React 前端。

业务后端是一个模块化 FastAPI 应用：[Lunar API](services/lunar-api/README.md)。文件与聊天、文档 Agent、搜索 Agent、Loop 在同一项目、Python 环境和进程内协作。默认主线只有三个进程：前端 **5000**、业务 API **8000**、独立 MCP Tools **4322**。[Lunar Gateway](services/lunar-gateway/README.md) 是进程内模型客户端库，无需启动。DEX 留在独立实验区。

## 应用入口

| 应用 | 用途 | 前端页面 |
| --- | --- | --- |
| [Studio](frontend/src/modules/studio/README.md) | PDF/HTML 文件、文档编辑、摘要与修改提案 | [文件中心](http://127.0.0.1:5100/files-center) |
| [Loop](frontend/src/modules/loop/README.md) | 法律搜索、执行详情、反馈改进与固定任务对照 | [搜索](http://127.0.0.1:5100/search)、[流程](http://127.0.0.1:5100/flows)、[评测](http://127.0.0.1:5100/evaluations) |

Studio 与搜索任务使用共同的 [Agent Run v1](contracts/agent-run-v1/README.md) 进入运行视图。接受文档提案表示已应用到编辑器，文件保存另行记录。固定摘要评测比较提示词、配置模型与实际 direct/map_reduce 策略，不修改用户文档或自动发布策略，边界见 [Agent Evaluation v1](contracts/agent-evaluation-v1/README.md)。

## 安装与启动

准备 Git、uv、Python 3.12+、Node.js 22.13+ 和 pnpm 11.1.3，在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
pnpm dev:platform
```

安装命令同步锁定依赖并设置本地 pre-commit；启动器使用已有环境，统一端口和公开地址，退出时清理本次创建的进程。模型凭证需自行配置，不随安装生成。

也可分别启动，每条命令使用独立终端：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

只用 Studio 或固定摘要评测时可省略 Tools：`pnpm dev:platform --profile studio` 或 `--profile evaluations`。`--profile loop` 与全平台均启动 Tools。检查端口、隔离数据和自定义端口见[服务开发说明](docs/development/services.md)。

## 代码地图

```text
lunar-agentic/
├── frontend/                         一个 React 应用，Studio / Loop 共用壳层
├── services/
│   ├── lunar-api/                    唯一业务 FastAPI 项目、uv 环境与入口
│   │   └── src/lunar_api/
│   │       ├── documents/            文件、审阅案例与聊天持久化
│   │       ├── studio/               文档 AI、提案、检索和运行记录
│   │       ├── search/               法律搜索 Agent、LangGraph 与 checkpoint
│   │       └── loop/                 运行采集、评测、改进、发布与记忆
│   ├── tools/                        独立 MCP 服务，内部包含能力实现
│   └── lunar-gateway/                Python 模型 HTTP/SSE 库，无端口
├── data/                             本机业务数据，Git 忽略，按四个模块分目录
├── contracts/                        编辑、运行与评测契约、固定数据集
├── docs/                             当前说明、研究与历史归档
├── scripts/                          安装、开发启动与全仓检查
└── experiments/dex/                  独立 web / API 实验
```

模块职责、调用方向与存储边界见[架构说明](docs/ARCHITECTURE.md)，后端入口见 [services 总览](services/README.md)。[DEX](experiments/dex/README.md) 不进入默认主线启动组合。

## 配置与数据

统一配置入口为 `services/lunar-api/.env`，模板见 [.env.example](services/lunar-api/.env.example)。公共 `AI_*` 提供模型默认值，`STUDIO_`、`SEARCH_`、`LOOP_` 前缀可覆盖对应角色；浏览器只接收公开地址。`VITE_` 变量会进入前端产物，不用于凭据。

源码仓库的默认业务数据根为 Git 忽略的 `data/`，包含 `documents/`、`studio/`、`search/`、`loop/` 四个子目录。显式 `DATA_DIR`、API 的 `--data-dir` 或启动器的绝对路径 `--data-root` 可选择另一份隔离数据；相对 `DATA_DIR` 以 `services/lunar-api` 为基准，模板中的 `../../data` 指向仓库根目录。

统一根的四个模块目录齐全后，默认读取优先于旧路径兼容发现。迁移器复制既有数据并保留源，旧布局清理由验证压缩备份后的独立操作完成，不是迁移命令的自动行为。本机业务数据已集中到统一根，旧四个服务目录及重复缓存已清理；原始数据和本地配置的已验证压缩备份位于 Git 忽略的 `data/backups/`。日常启动读取统一 API `.env` 中的 `DATA_DIR=../../data`。迁移步骤、路径优先级和归档说明见 [Lunar API](services/lunar-api/README.md#配置与数据)。

## 验证与资料

```powershell
uv run --directory services/lunar-api pytest -q
uv run --directory services/lunar-gateway pytest -q
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --locked pre-commit run --all-files
```

钩子检查不代替全部浏览器与发行产物验证。完整入口见[服务开发说明](docs/development/services.md)与[前端说明](docs/development/frontend.md)。[文档导航](docs/README.md)区分当前说明、设计参考与历史证据；归档中的路径和测试数量只描述记录时的版本。
