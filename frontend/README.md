# 前端工作区

三个 React + TypeScript 应用共享 pnpm workspace 和一个 `pnpm-lock.yaml`。
各应用有自己的入口、依赖和构建产物，可以独立开发与部署。

## 应用与命令

以下命令在 `frontend` 目录执行：

| 应用 | 开发 | 构建 | 地址 |
| --- | --- | --- | --- |
| [Lunar Studio](apps/lunar-studio/README.md) | `pnpm dev:lunar-studio` | `pnpm build:lunar-studio` | [localhost:5000](http://localhost:5000) |
| [DEX Lab](apps/dex-lab/README.md) | `pnpm dev:dex-lab` | `pnpm build:dex-lab` | [127.0.0.1:5173](http://127.0.0.1:5173) |
| [Lunar Loop](apps/lunar-loop/README.md) | `pnpm dev:lunar-loop` | `pnpm build:lunar-loop` | [127.0.0.1:4318](http://127.0.0.1:4318) |

Lunar Studio 依赖 Core（8000）和 Orchestrator（8001）；DEX Lab 使用 DEX API（8002）；
Lunar Loop 通过开发代理访问 Legal Search（4321）和 RSI（4319）。服务启动见[后端说明](../services/README.md)。

## 安装

首次开发从仓库根目录执行 `uv run --locked scripts/setup.py`，统一安装依赖和 Git 钩子。
环境要求见[根 README](../README.md)。

仅同步前端依赖时，在本目录执行：

```powershell
pnpm install --frozen-lockfile
```

此命令只安装前端依赖，不代替统一安装入口。不要在子应用生成额外的 npm/pnpm 锁文件。

## 检查范围

| 范围 | 命令（在 `frontend` 执行） |
| --- | --- |
| 所有提供类型检查的应用 | `pnpm typecheck` |
| Lunar Studio Lint | `pnpm --filter lunar-studio lint` |
| Lunar Studio 应用单测 / 编辑器回归 | `pnpm --filter lunar-studio test:unit` / `pnpm --filter lunar-studio test:editor` |
| Lunar Studio 隔离浏览器回归 | `pnpm test:browser:lunar-studio` |
| DEX Lab 类型检查 | `pnpm --filter dex-lab typecheck` |
| Lunar Loop 单测 | `pnpm test:lunar-loop` |
| Lunar Loop 隔离浏览器回归 | `pnpm test:browser:lunar-loop` |

当前根脚本 `pnpm lint`、`pnpm test`、`pnpm preview` 仅指向 Lunar Studio，
不代表整个工作区；使用上表中的明确范围执行命令。
Lunar Studio 浏览器回归已适配当前审阅路由与 Python Orchestrator，范围见其[应用说明](apps/lunar-studio/README.md)。

## 目录与共享依赖

```text
frontend/
|-- apps/
|   |-- lunar-studio/
|   |-- dex-lab/
|   `-- lunar-loop/
|-- package.json
|-- pnpm-workspace.yaml
|-- pnpm-lock.yaml
`-- LUNAR_EDITOR_DATA_FLOW.md
```

通用 UI 和编辑器以 `@mache-hangar` 包安装，源码与发布在
[web-components](https://github.com/felix007-github/web-components) 维护。
本仓库保留业务装配，不维护通用组件副本或共享包发布流程。
版本以各应用 `package.json` 和工作区锁文件为准。Lunar Studio 的表格增强版当前使用
[临时本地包](../docs/lunar-studio/LOCAL_PACKAGES.md)联调，产物放在 Git 忽略的 `frontend/.tmp/packages/`；
验证并发布 npm 后切回正式版本，再提交依赖配置和锁文件。

Lunar Studio 的编辑器集成细节见[编辑器 README](apps/lunar-studio/src/editor/README.md)和
[数据流](LUNAR_EDITOR_DATA_FLOW.md)；Lunar Loop 的会话/流程模型保留在该应用内部。
