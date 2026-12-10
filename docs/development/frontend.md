# 前端开发

平台使用一个 React + TypeScript 项目 `frontend/`，共用入口、路由、依赖与构建产物。DEX 是独立实验项目。两者使用根 pnpm 工作区与同一份 `pnpm-lock.yaml`。

## 安装与启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`。以后可用 `uv run lunar-dev` 启动平台，或分别运行：

```powershell
pnpm dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

平台前端默认 `http://127.0.0.1:5100`，统一 API 为 8000，Tools 为 4322。文档编辑可以省略 Tools；法律搜索需要它提供 MCP 能力。启动组合、私有数据根和自定义端口见[服务开发](services.md)。DEX 使用 `pnpm dev:dex-lab`，默认 `127.0.0.1:5173`，不进入平台默认组合。

前端以 `VITE_API_URL` 指定公开 API 基址，默认 `/api`。Vite 将 `/api` 原样代理到 Lunar API；生产部署同样需要 API 代理和 SPA 路由回退。`VITE_CORE_API_URL` 和各 AI／搜索 endpoint 可用于显式嵌入覆盖，但不代表需要恢复旧的多个业务后端进程。模型凭证只放服务端，不能写入 `VITE_`。

只同步前端时可在根目录执行 `pnpm install --frozen-lockfile`，不要在子目录生成第二份锁文件。通用编辑器由 [web-components](https://github.com/felix007-github/web-components) 维护，使用正式发布包，版本以 `frontend/package.json` 和根锁文件为准。临时联调规则见[本地组件包](../lunar-studio/LOCAL_PACKAGES.md)。

## 登录与请求边界

`/login` 提供登录和自行注册，业务路由统一经过 `RequireAuth`。本地启动器默认在空用户库初始化管理员，默认凭据、开关及已有账号保留规则见 [Auth 本地初始化](../../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。未启用初始化时，空库首个注册账号成为管理员并接收原工作区，其他账号拥有独立数据；前端不预填密码或自动登录。管理员的用户管理入口不授予跨用户业务读取权。前端仅根据角色展示入口，直接 API、文件下载和复制的资源链接仍由后端校验。

`main.tsx` 在应用 Provider 内接入 `AuthProvider`，先核对 `/api/auth/me` 再挂载业务页面。身份变化会清空 Redux、关闭旧提示、取消旧 HTTP/SSE 请求；页面从 bfcache 恢复和收到账号广播时先隐藏旧业务内容，再核对 Cookie。标签页聚焦、重新可见和可见页面的定时校验只采纳最新结果，同标签页的登录、注册和退出 Cookie 写入按顺序执行。完整流程和临时网络错误的处理见[前端用户模块](../../frontend/src/auth/README.md)。

会话使用服务端 HttpOnly Cookie，不在 localStorage 保存令牌。书签 ID 按用户命名空间保留，退出不清除布局偏好；这些浏览器偏好不构成数据访问授权。业务请求使用共享的认证 Fetch／Axios 边界，并保留状态层的请求归属检查。默认同源 `/api` 代理可直接携带 Cookie；显式覆盖 API 地址时，还需与服务端允许来源及 HTTPS Cookie 配置一致，不能只替换 URL。

## 源码职责

`src/` 按技术职责组织，不按 Studio／Search 建立 `features/` 或 `modules/`：

```text
src/
├── main.tsx
├── app/         入口装配、路由、Provider、导航
├── auth/        登录与注册、会话状态、路由守卫、账号管理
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
| 应用单测 | `pnpm test:unit`，可附加 `studio`、`search` |
| 编辑器集成 | `pnpm test editor` |
| 全部浏览器回归 | `pnpm test:browser` |
| 平台导航 | `pnpm test:browser app-navigation` |
| 文档浏览器回归 | `pnpm test:browser studio` |
| 搜索与恢复浏览器回归 | `pnpm test:browser search` |
| 真实 Cookie 与跨用户文件隔离浏览器回归 | `pnpm test:browser citations` |
| 列出浏览器测试命令 | `pnpm test:browser --list` |
| DEX 类型检查 | `pnpm --filter dex-lab typecheck` |

Search 页面由类型检查、单测与浏览器验证覆盖。ESLint 的检查范围以 `frontend/eslint.config.js` 为准。测试命令中的 Studio 和 Search 用于选择验证集合。

登录 Provider、请求版本、会话缓存和 Redux 文件列表归属回归位于 `frontend/test/auth-*.test.mjs`，由 `pnpm test:unit studio` 自动收集。`citations` 浏览器用例在隔离 API 中实际注册、登录和退出账号，检查 Cookie 撤销、私有下载、跨用户资源拒绝和 API 重启后的会话恢复。

浏览器测试使用本机受控服务或 API 替身和隔离数据，不访问用户业务数据或真实模型。真实 API 夹具需要项目 PostgreSQL 的独立测试库，按用例使用随机 schema 和独立文件目录；数据库准备见[后端验证](services.md#验证)。完整组说明见[统一前端](../../frontend/README.md)，业务背景见 [Studio 集成](../lunar-studio/ASSISTANT_INTEGRATION.md)与 [法律搜索和附件问答](../../services/lunar-api/src/lunar_api/search/README.md)。
