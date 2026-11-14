# lunar-agent Frontend

审核应用位于 `apps/lunar-studio/`，钱包工作台位于 `apps/dex-lab/`。
两个应用使用 pnpm workspace 独立管理 React 版本，按应用运行开发和构建命令。
通用组件与 Lunar 编辑器从 npm 安装，
源码和发布工作统一在 [web-components](https://github.com/felix007-github/web-components) 维护。
本仓库不再保留组件副本、Stencil 构建、编辑器 watch 脚本、Turbo 或 Changesets。

## 目录与依赖

```text
frontend/
|-- apps/
|   |-- lunar-studio/             lunar-agent 页面、Assistant 与业务编辑扩展
|   `-- dex-lab/                  DEX 钱包工作台
|-- package.json                 应用命令入口
|-- pnpm-workspace.yaml          apps 工作区、测试依赖目录与安装策略
|-- pnpm-lock.yaml               npm 包版本与完整性锁定
`-- LUNAR_EDITOR_DATA_FLOW.md     编辑器数据流说明
```

| npm 包 | 当前固定版本 | 用途 |
|---|---|---|
| `@mache-hangar/components` | `0.1.4` | UI Web Components 与 React 适配 |
| `@mache-hangar/lunar-editor-core` | `0.0.1` | Source、Schema、编译、历史及扩展契约 |
| `@mache-hangar/lunar-editor-react` | `0.0.1` | React 编辑器及可选公式/表格扩展 |

图标实现随 components 发布产物提供，应用不重复安装 icons 源码。
App 的 `@stencil/core` 开发依赖满足已发布 React 适配层的 peer 要求，不运行本地 Stencil 构建。
React 组件自行按需注册，应用不再调用全量 loader；Vite 排除该 UI 包的依赖预编译，
保留 Logo 相对模块的图片路径。开发与生产页面均已验证 Logo 和图标加载正常。

组件库已发布新的样式入口，应用统一从 `@mache-hangar/components/styles.css` 引入，
不依赖包内部的输出目录名称。图标已随该版本的组件构建产物提供，无需在 App 重复声明依赖。
ProseMirror 依赖由 core 管理，业务插件从 `@mache-hangar/lunar-editor-core/pm` 导入；
MathLive 由可选公式扩展管理。lunar-agent 的修订、引文、PDF 页码和 AI 规则仍在
`apps/lunar-studio/src/editor`，不移入通用包。

## 启动

需要 Node.js `^20.19.0 || >=22.12.0`、pnpm `11.1.3`、Python 3.12+ 和 uv。
首次开发在仓库根目录运行 `uv run --locked scripts/setup.py`，统一安装前后端依赖及 Git 钩子。
在 `frontend` 执行：

```bash
pnpm install --frozen-lockfile
pnpm dev:lunar-studio
```

DEX 使用 `pnpm dev:dex-lab`（5173）和 `pnpm build:dex-lab`，后端为 `services/dex-api`（8002）。
具体配置和验收步骤见 [DEX Lab](apps/dex-lab/README.md)。

审核应用地址为 `http://localhost:5000`。npm 包已包含 JS、声明、样式和字体，
首次启动无需构建通用组件或编辑器。API 页面还需要 Core（8000）和 Orchestrator（8001）。

根目录统一安装入口会直接安装锁定的 pre-commit 及 Git 钩子运行环境，
无需额外全局安装，也不依赖 pnpm 生命周期脚本。`pnpm install` 本身只安装前端依赖。
安装失败会明确报错；CI、生产安装和不含 Git 信息的源码包跳过本地钩子。

## 构建与检查

```bash
pnpm build:lunar-studio
pnpm typecheck
pnpm lint
pnpm test
pnpm preview
```

开发和构建使用 `dev:lunar-studio` 与 `build:lunar-studio` 应用命令。
编辑器集成测试直接加载 npm 的 CJS 产物，不映射到本地组件源码。
已知测试基线及验证边界见[项目导航](../docs/README.md)。

修改通用包时，在 web-components 仓库开发、测试和发布，再在
[apps/lunar-studio/package.json](apps/lunar-studio/package.json) 更新明确版本并提交对应锁文件。
本项目的 pre-commit 继续检查 App ESLint 和 TypeScript。

## 文档

- [项目说明导航](../docs/README.md)
- [HTML、事务、历史与导出的完整数据流](LUNAR_EDITOR_DATA_FLOW.md)
- [应用运行说明](apps/lunar-studio/README.md)
- [lunar-agent 编辑扩展](apps/lunar-studio/src/editor/README.md)
- [通用编辑内核](https://github.com/felix007-github/web-components/tree/main/packages/lunar-editor-core)
- [通用 React 编辑器](https://github.com/felix007-github/web-components/tree/main/packages/lunar-editor-react)
- [Orchestrator](../services/orchestrator/README.md)
- [Core Service](../services/core-service/README.md)
