# 统一前端

法律对话输入框提供“上传 HTML”；选择文件后自动识别并生成标注结果，聊天中只显示文件卡片、简短结果和查看、下载入口。“查看文件”在右侧打开原文预览，可预览引用高亮，直接下载标注 HTML。刷新和切换会话只读取已保存结果。

Studio 与法律搜索共用一个 React + TypeScript 项目、一个 HTML 入口、一个路由树与全局导航。开发默认地址为 `http://127.0.0.1:5100`。

## 启动与路由

首次安装在仓库根目录运行 `uv run --locked scripts/setup.py`，以后启动前端只需：

```powershell
pnpm dev
```

同时启动本地平台可用根命令 `uv run lunar-dev`；启动器的 profiles、端口和私有数据目录参数见[启动器说明](../scripts/README.md)。它不重装前端依赖，也不修改本地配置文件。前端通过 `VITE_API_URL` 指定公共 API 基址，默认 `/api`；可按需覆盖 Core 或 AI 的单个 endpoint。

| 路由 | 模块 | 用途 |
| --- | --- | --- |
| `/login` | Auth | 登录与自行注册，`mode=register` 切换注册表单 |
| `/files-center` | Studio | 文件与审阅案例 |
| `/human-loop/:id` | Studio | 编辑器、审阅与 AI 助手 |
| `/search` | Search | 法律资料对话、HTML 上传与引用标注 |
| `/citations`、`/citations/:id` | 旧链接兼容 | 转到法律对话，保留已有文件及标注结果 |

登录确认后，根路由进入文件中心。业务页面均经过 `RequireAuth`，未登录会转到 `/login`；登录后可返回经过同源路径校验的原页面。侧栏提供 Workstation 和 Assistant，通过 React 路由切换。未知路径返回文件中心。DEX 位于独立实验项目。

后端启动方式见[服务说明](../docs/development/services.md)。Lunar API 在默认 8000 端口承载 documents、studio、search 与 citations 模块；Tools 保持为独立的 4322 MCP 服务。Agent 通过 MCP 连接 Tools，浏览器只访问统一 HTTP API。Vite 将 `/api` 原样代理到 Lunar API；生产部署也需要该入口与 SPA 页面回退。

Studio 的摘要分块与归并属于同一根任务。接受提案表示已应用到编辑器，文件保存是独立操作。执行排障可按 `requestId` 或 `runId` 查询[结构化日志](../docs/development/services.md#执行日志)。

## 登录与个人工作区

本地开发启动器默认在空用户库初始化管理员，凭据与关闭方式见 [Auth 本地初始化](../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。未启用初始化时，空库首个注册账号成为管理员并接收已有工作区；后续账号从独立的空工作区开始。已有用户时继续使用原凭据，前端不自动登录或预填密码。账号菜单提供退出登录，管理员另有用户管理入口。管理员管理账号的权限不包含读取其他人的文档、会话或标注结果，后端也会校验直接 API 请求、资源链接和文件下载。

登录由服务端 HttpOnly Cookie 维持，前端不保存登录令牌。启动及页面恢复时先核对会话，确认身份前不挂载业务界面；退出、失效或切换账号时清空旧界面状态，并取消旧会话的 HTTP/SSE 请求。消息书签 ID 继续按用户命名空间保存，布局偏好保留。多标签页通知、迟到响应和请求归属处理见[前端用户模块](src/auth/README.md)，账号规则与服务端隔离见[用户与会话](../services/lunar-api/src/lunar_api/auth/README.md)。

## 目录

```text
frontend/
├── src/
│   ├── main.tsx       React、Redux 与主题入口
│   ├── app/           应用装配、路由与导航
│   ├── auth/          登录页、会话生命周期、路由守卫与账号管理
│   ├── pages/         路由页面
│   ├── layouts/       页面框架与面板布局
│   ├── components/    UI 组件
│   ├── hooks/         React 生命周期与交互协调
│   ├── services/      API、HTTP/SSE 与请求编排
│   ├── store/         Redux 配置、状态与 action
│   ├── types/         类型定义
│   ├── models/        记录转换、校验与推导
│   ├── utils/         通用辅助函数
│   ├── assets/        字体与 assets/styles 下的全局、页面样式
│   └── editor/        产品编辑器、插件、源码投影与测试
├── scripts/           Studio 浏览器回归
├── test/              Studio、登录状态与请求隔离应用单测
├── tests/search/      法律搜索与恢复回归
└── package.json       统一前端依赖和命令
```

源码按前端技术职责分类，不设置 `features/`、`modules/` 或独立的 Studio／Search 源码树。统一 `@/` 指向 `src/`，具体边界见[源码目录说明](src/README.md)。页面组合组件、hooks、状态和服务；编辑器能力独立保留在 `editor/`。样式保留现有容器作用域，平台只有一套 React 根节点和 Router。

## 验证

在仓库根目录运行：

```powershell
pnpm typecheck
pnpm build
pnpm test
pnpm test:unit
pnpm test:browser
```

前端和根目录的 `package.json` 都只提供三个测试入口：`test` 运行应用单测与编辑器集成测试；`test:unit` 运行应用单测，也继续作为 pre-commit 的快速检查；`test:browser` 运行浏览器回归。具体范围通过参数选择：

```powershell
pnpm test:unit search
pnpm test editor
pnpm test:browser studio
pnpm test:browser search
pnpm test:browser studio-runs
pnpm test:browser --list
```

所有入口都可加 `--list` 预览选中的命令。单测模块为 `studio`、`search`，浏览器模块为 `studio`、`search`、`citations`、`navigation`，也可使用列表中的单个用例名称。编辑器参数直接传给 Jest，例如 `pnpm test editor --runTestsByPath src/editor/__tests__/ai/protocol.spec.ts`。

集合统一在 [scripts/test.mjs](scripts/test.mjs) 管理。应用单测自动发现对应目录中的 `.test.mjs`，搜索浏览器测试自动发现 `.browser.mjs`。浏览器测试顺序执行，任一组失败即停止并返回失败状态。

`pnpm test:browser studio` 运行表格、AI 编辑、SSE、节点定位和任务状态回归。`studio-tables` 验证单元格空白处点击与完整表格。`studio-runs` 覆盖 RunStore、文档聊天存储和人工接受／拒绝。`app-navigation` 覆盖公共侧栏、移动端菜单、Escape 焦点返回及站内导航。

`pnpm test:unit studio` 同时包含登录 Provider、请求取消、迟到响应、账号缓存及文件列表归属回归。`pnpm test:browser citations` 使用真实 Cookie 验证注册、登录、退出、会话重启恢复、私有文件下载及跨用户资源访问。

模型使用受控替身，不请求外部模型。浏览器回归按用例使用 API 替身或独立 PostgreSQL 测试库及随机 schema，并使用隔离文件目录，不创建真实工作区账号。真实 API 夹具需要先准备项目 PostgreSQL；入口见[后端开发](../docs/development/services.md#验证)。Windows 受限沙箱需要允许启动本地浏览器和子进程。

页面入口见 [pages](src/pages/README.md)，业务背景见 [Studio 集成](../docs/lunar-studio/ASSISTANT_INTEGRATION.md) 与 [法律搜索和附件问答](../services/lunar-api/src/lunar_api/search/README.md)，包联调方式见[本地组件包](../docs/lunar-studio/LOCAL_PACKAGES.md)。单一工作区锁文件在仓库根目录，勿在本目录生成第二份锁文件。

`pnpm --dir frontend lint` 按 ESLint 配置检查。Search 页面由类型检查、单测和浏览器回归验证覆盖。

`pnpm test:browser search` 验证法律聊天、中断恢复、会话管理及消息刻度导航。
