# 前端工作区

Studio 与 Loop 合并为一个 React + TypeScript 项目 `frontend/`，共用入口、路由、依赖与构建产物。DEX 保留为独立实验项目。两者通过根 pnpm 工作区与一份 `pnpm-lock.yaml` 管理。

## 应用与命令

以下命令均在仓库根目录执行：

| 应用 | 开发 | 构建 | 地址 |
| --- | --- | --- | --- |
| [平台前端](../../frontend/README.md)（Studio + Loop） | `pnpm dev` | `pnpm build` | [127.0.0.1:5000](http://127.0.0.1:5000) |
| [DEX Lab](../../experiments/dex/web/README.md) | `pnpm dev:dex-lab` | `pnpm build:dex-lab` | [127.0.0.1:5173](http://127.0.0.1:5173) |

Lunar Studio 依赖 Core（8000）和 Orchestrator（8001）；DEX Lab 使用 DEX API（8002）；
Lunar Loop 通过开发代理访问 Legal Search（4321）和 RSI（4319）。服务启动见[后端说明](services.md)。

`pnpm dev:platform` 可同时启动主线后端和前端，组合与端口参数见[统一开发启动](services.md#统一开发启动)。Studio 的 `VITE_CORE_API_URL` 可覆盖 Core API 地址，默认值保持原开发／生产配置；启动器会连同 AI 地址一起注入公开 URL。

## 安装

首次开发从仓库根目录执行 `uv run --locked scripts/setup.py`，统一安装依赖和 Git 钩子。
环境要求见[根 README](../../README.md)。

仅同步前端依赖时，在仓库根目录执行：

```powershell
pnpm install --frozen-lockfile
```

此命令只安装前端依赖，不代替统一安装入口。不要在子应用生成额外的 npm/pnpm 锁文件。

## 检查范围

| 范围 | 命令（在仓库根目录执行） |
| --- | --- |
| 统一前端类型检查 | `pnpm typecheck` |
| Studio 与公共壳层 Lint | `pnpm --dir frontend lint` |
| 应用单测 / 编辑器回归 | `pnpm --dir frontend test:unit` / `pnpm --dir frontend test:editor` |
| Studio 隔离浏览器回归 | `pnpm --dir frontend test:browser:studio` |
| DEX Lab 类型检查 | `pnpm --filter dex-lab typecheck` |
| Loop 单测 | `pnpm --dir frontend test:loop` |
| Loop 隔离浏览器回归 | `pnpm --dir frontend test:browser:loop` |

根脚本 `pnpm dev`、`pnpm build`、`pnpm test`、`pnpm preview`、`pnpm typecheck` 指向统一平台前端；DEX 使用自己的命令。完整入口见[统一前端说明](../../frontend/README.md)。

## 目录与共享依赖

```text
仓库根目录/
|-- frontend/
|-- experiments/dex/web/
|-- package.json
|-- pnpm-workspace.yaml
`-- pnpm-lock.yaml
```

通用 UI 和编辑器以 `@mache-hangar` 包安装，源码与发布在
[web-components](https://github.com/felix007-github/web-components) 维护。
本仓库保留业务装配，不维护通用组件副本或共享包发布流程。
版本以各应用 `package.json` 和工作区锁文件为准。Lunar Studio 的表格增强版当前使用
[临时本地包](../lunar-studio/LOCAL_PACKAGES.md)联调，产物放在 Git 忽略的根目录 `.tmp/packages/`；
验证并发布 npm 后切回正式版本，再提交依赖配置和锁文件。

Lunar Studio 的编辑器集成细节见[编辑器 README](../../frontend/src/modules/studio/editor/README.md)和
[数据流](../lunar-studio/EDITOR_DATA_FLOW.md)；Lunar Loop 的会话/流程模型保留在该应用内部。
