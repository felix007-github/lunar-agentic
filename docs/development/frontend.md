# 前端开发

平台使用一个 React + TypeScript 项目 `frontend/`，共用入口、路由、依赖与构建产物。DEX 是独立实验项目。两者使用根 pnpm 工作区与同一份 `pnpm-lock.yaml`。

## 安装与启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`。以后可用 `pnpm dev:platform` 启动平台，或分别运行：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

平台前端默认 `http://127.0.0.1:5100`，统一 API 为 8000，Tools 为 4322。文档编辑可以省略 Tools；法律搜索需要它提供 MCP 能力。启动组合、私有数据根和自定义端口见[服务开发](services.md)。DEX 使用 `pnpm dev:dex-lab`，默认 `127.0.0.1:5173`，不进入平台默认组合。

前端以 `VITE_API_URL` 指定公开 API 基址，默认 `/api`。Vite 将 `/api` 原样代理到 Lunar API；生产部署同样需要 API 代理和 SPA 路由回退。`VITE_CORE_API_URL` 和各 AI／搜索 endpoint 可用于显式嵌入覆盖，但不代表需要恢复旧的多个业务后端进程。模型凭证只放服务端，不能写入 `VITE_`。

只同步前端时可在根目录执行 `pnpm install --frozen-lockfile`，不要在子目录生成第二份锁文件。通用编辑器由 [web-components](https://github.com/felix007-github/web-components) 维护；当前 React 适配器使用正式发布的 0.0.4。临时联调规则见[本地组件包](../lunar-studio/LOCAL_PACKAGES.md)。

## 源码职责

`src/` 按技术职责组织，不按 Studio／Search 建立 `features/` 或 `modules/`：

```text
src/
├── main.tsx
├── app/         入口装配、路由、Provider、导航
├── pages/       路由页面
├── layouts/     页面框架与面板布局
├── components/  UI 组件
├── hooks/       React 生命周期与交互协调
├── services/    API、HTTP/SSE、请求编排
├── store/       Redux 配置、状态与 action
├── types/       类型定义
├── models/      记录转换、校验与推导
├── utils/       通用辅助函数
├── assets/
│   ├── styles/  全局与页面样式
│   └── fonts/   字体资源
└── editor/      产品编辑器、插件、投影与测试
```

统一别名 `@/` 指向 `src/`。页面负责组合，服务负责协议边界，组件与 hooks 复用各自职责；组件自身样式可就近维护。`editor/` 独立保留本产品的编辑与源码事务约束，通用 core、React 公式和表格能力继续使用发布包。具体放置规则见[源码总览](../../frontend/src/README.md)与[编辑器说明](../../frontend/src/editor/README.md)。

## 验证

以下命令从仓库根目录执行：

| 范围 | 命令 |
| --- | --- |
| 类型与生产构建 | `pnpm typecheck`、`pnpm build` |
| ESLint | `pnpm --dir frontend lint` |
| 应用单测与编辑器集成 | `pnpm test` |
| 应用单测 | `pnpm test:unit`，可附加 `studio`、`search`、`flows` |
| 编辑器集成 | `pnpm test editor` |
| 全部浏览器回归 | `pnpm test:browser` |
| 平台导航 | `pnpm test:browser app-navigation` |
| 文档浏览器回归 | `pnpm test:browser studio` |
| 搜索与恢复浏览器回归 | `pnpm test:browser search` |
| 对话流程只读回归 | `pnpm test:browser flows` |
| 列出浏览器测试命令 | `pnpm test:browser --list` |
| DEX 类型检查 | `pnpm --filter dex-lab typecheck` |

ESLint 保留既有基线；迁入的 Search/Flows/Runs 页面仍由类型、单测与浏览器验证，具体范围以 `frontend/eslint.config.js` 为准。测试命令中的 Studio／Search 名称用于区分验证集合，不表示源码目录按业务拆分。

浏览器测试使用本机受控服务或 API 替身和隔离数据，不访问用户业务数据或真实模型。完整组说明见[统一前端](../../frontend/README.md)，业务背景见 [Studio 集成](../lunar-studio/ASSISTANT_INTEGRATION.md)与 [搜索与历史资料](../lunar-loop/README.md)。
