# lunar-agent

多应用工作区，集中维护文档审阅、钱包实验和 Agent 改进闭环。
当前包含 **3 个 React 前端、5 个独立 Python 服务**。各应用独立运行，统一安装和提交检查。

## 应用导航

| 应用 | 用途 | 前端地址 | 对应服务 |
| --- | --- | --- | --- |
| [Lunar Studio](frontend/apps/lunar-studio/README.md) | HTML 文档审阅、编辑与 AI 助手 | [localhost:5000](http://localhost:5000) | Core、Orchestrator |
| [DEX Lab](frontend/apps/dex-lab/README.md) | 浏览器钱包连接、Base 网络与余额实验 | [127.0.0.1:5173](http://127.0.0.1:5173) | DEX API |
| [Lunar Loop](frontend/apps/lunar-loop/README.md) | 法律资料搜索、执行流程查看与 RSI 改进 | [127.0.0.1:4318](http://127.0.0.1:4318) | Legal Search、RSI Memory |

Lunar Loop 的 `/search` 和 `/flows` 属于同一个 React 单页面应用。
三个应用通过 pnpm workspace 管理；后端各自维护 uv 环境与锁文件。

## 首次安装

准备 Git、uv、Python 3.12+、Node.js 22.13+ 和 pnpm 11.1.3，在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
```

该命令安装根目录开发工具、五个后端与前端工作区的锁定依赖，并启用 pre-commit。
不需要额外全局安装 pre-commit。CI、生产安装和不含 Git 信息的源码包跳过本地钩子安装。
后续修改依赖或开发工具后，重新执行同一命令即可同步。

## 按需启动

以下命令均在仓库根目录执行。每条持续运行的命令使用独立终端，只启动需要的应用及服务。

| 应用 | 后端命令 | 前端命令 |
| --- | --- | --- |
| Lunar Studio | `uv run --directory services/core-service core`<br>`uv run --directory services/orchestrator orchestrator` | `pnpm --dir frontend dev:lunar-studio` |
| DEX Lab | `uv run --directory services/dex-api dev` | `pnpm --dir frontend dev:dex-lab` |
| Lunar Loop | `uv run --directory services/legal-search legal`<br>`uv run --directory services/rsi-memory rsi` | `pnpm --dir frontend dev:lunar-loop` |

端口、环境变量和测试命令分别见[前端说明](frontend/README.md)与[服务说明](services/README.md)。
模型功能需要配置对应后端的 `.env`；安装依赖不会自动配置模型凭证。

## 仓库结构

```text
lunar-agentic/
|-- frontend/
|   |-- apps/
|   |   |-- lunar-studio/     文档审阅与 AI 编辑
|   |   |-- dex-lab/          钱包工作台
|   |   `-- lunar-loop/       搜索与 RSI 流程 SPA
|   `-- pnpm-lock.yaml       前端统一锁文件
|-- services/
|   |-- core-service/        文件、案例与聊天记录
|   |-- orchestrator/        文档 AI 与检索编排
|   |-- dex-api/             DEX 配置与健康检查
|   |-- legal-search/        搜索 Agent 与执行记录
|   `-- rsi-memory/          流程采集、改进验证与记忆
|-- contracts/               跨运行时协议与样例
|-- docs/                    设计、研究及历史记录
|-- scripts/setup.py         统一安装入口
|-- pyproject.toml           仓库开发工具
`-- uv.lock                  开发工具锁文件
```

## 配置与本地数据

| 应用 | 配置入口 | 默认数据目录 |
| --- | --- | --- |
| Lunar Studio | 前端 `.env`；Core / Orchestrator 的 `.env.example` | `services/core-service/data`、`services/orchestrator/data` |
| DEX Lab | `frontend/apps/dex-lab/.env.example` 中的公开 RPC 地址 | 当前后端不保存钱包或交易数据 |
| Lunar Loop | 前端 `.env.example`；Legal Search / RSI 的 `.env.example` | 两个服务各自的 `.data`，演示数据在 `.data-demo` |

本地 `.env`、数据库、上传文件、依赖和缓存均不提交。新克隆需要自行配置服务凭证，
不会获得本机已迁入的运行数据。`VITE_` 变量会进入浏览器，不用于保存秘密。

## 检查与文档

```powershell
uv run --locked pre-commit run --all-files
```

提交钩子按文件范围运行通用检查、Python 检查/测试及前端类型检查/单测，
不等同于所有应用的完整测试。构建和回归命令见对应应用 README。

迁移收尾与最近一次检查范围见[验收状态](docs/MIGRATION_STATUS.md)。
[文档导航](docs/README.md)区分当前运行说明、设计资料和历史证据。
编辑器架构图、旧性能数据和迁移记录已移至[归档](docs/archive/README.md)。
