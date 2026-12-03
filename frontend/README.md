# 统一前端

法律对话输入框提供“上传 HTML”；选择文件后自动识别并生成标注结果，聊天中只显示文件卡片、简短结果和查看、下载入口。“查看文件”在右侧打开原文预览，可预览引用高亮，直接下载标注 HTML。刷新和切换会话只读取已保存结果。

Studio、法律搜索与对话流程共用一个 React + TypeScript 项目、一个 HTML 入口、一个路由树与全局导航。开发默认地址为 `http://127.0.0.1:5100`，一次启动即可访问所有业务页面。

## 启动与路由

首次安装在仓库根目录运行 `uv run --locked scripts/setup.py`，以后启动前端只需：

```powershell
pnpm dev
```

同时启动本地平台可用根命令 `pnpm dev:platform`；启动器的 profiles、端口和私有数据目录参数见[启动器说明](../scripts/README.md)。它不重装前端依赖，也不修改本地配置文件。前端通过 `VITE_API_URL` 指定公共 API 基址，默认 `/api`；可按需覆盖 Core 或 AI 的单个 endpoint。

| 路由 | 模块 | 用途 |
| --- | --- | --- |
| `/files-center` | Studio | 文件与审阅案例 |
| `/human-loop/:id` | Studio | 编辑器、审阅与 AI 助手 |
| `/search` | Search | 法律资料对话、HTML 上传与引用标注 |
| `/flows` | 对话流程 | 业务会话流程图与节点详情 |
| `/flows?view=runs` | 任务运行 | Studio 与法律搜索执行记录 |
| `/citations`、`/citations/:id` | 旧链接兼容 | 转到法律对话，保留已有文件及标注结果 |

根路由进入文件中心。侧栏提供文档工作台、法律搜索和对话流程三个入口，通过 React 路由切换，不重新加载页面。RSI 改进、学习、记忆与发布功能已移除，未知路径返回文件中心；DEX 位于独立实验项目。

后端启动方式见[服务说明](../docs/development/services.md)。Lunar API 在默认 8000 端口承载 documents、studio、search 与 citations 模块；Tools 保持为独立的 4322 MCP 服务。Agent 通过 MCP 连接 Tools，浏览器只访问统一 HTTP API。Vite 将 `/api` 原样代理到 Lunar API；生产部署也需要该入口与 SPA 页面回退。

Studio 每轮聊天的运行链接打开 `/flows?view=runs&application=studio&task=…`。对话流程通过只读 `/api/flows` 查询源模块日志，不再经过 RSI 采集、改进或记忆服务。摘要分块与归并属于同一根任务；接受提案只表示写入编辑器，文件保存仍是独立操作。

## 目录

```text
frontend/
├── src/
│   ├── main.tsx       React、Redux 与主题入口
│   ├── app/           应用装配、路由与导航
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
├── test/              Studio 应用单测
├── tests/search/      法律搜索与恢复回归
├── tests/flows/       对话流程模型与只读浏览器回归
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

所有入口都可加 `--list` 预览选中的命令。单测模块为 `studio`、`search`、`flows`；浏览器模块为 `studio`、`search`、`flows`、`citations`、`navigation`，也可使用列表中的单个用例名称。编辑器参数直接传给 Jest，例如 `pnpm test editor --runTestsByPath src/editor/__tests__/ai/protocol.spec.ts`。

集合统一在 [scripts/test.mjs](scripts/test.mjs) 管理。应用单测自动发现对应目录中的 `.test.mjs`，搜索与流程浏览器测试自动发现 `.browser.mjs`；新增这些用例无需增加 npm 脚本。浏览器测试顺序执行，任一组失败即停止并返回失败状态。

`pnpm test:browser studio` 运行表格、AI 编辑、SSE、节点定位和本地运行详情。`studio-tables` 保留单元格空白处点击与完整表格两次验证；`studio-runs` 覆盖 RunStore、文档聊天存储、生成中只读查看、人工接受／拒绝、历史定位及 API 重启恢复。`app-navigation` 覆盖公共侧栏、移动端菜单、Escape 焦点返回及无整页重载的导航，并包含在完整浏览器回归中。

模型使用受控替身，不请求外部模型。测试服务使用独立数据目录；Windows 受限沙箱需要允许启动本地浏览器和子进程。

页面入口见 [pages](src/pages/README.md)，业务背景见 [Studio 集成](../docs/lunar-studio/ASSISTANT_INTEGRATION.md) 与 [搜索与历史资料](../docs/lunar-loop/README.md)，包联调方式见[本地组件包](../docs/lunar-studio/LOCAL_PACKAGES.md)。单一工作区锁文件在仓库根目录，勿在本目录生成第二份锁文件。

`pnpm --dir frontend lint` 保留原有检查基线；迁入的 Search/Flows/Runs 页面继续由类型检查、单测和浏览器回归验证，具体 ESLint 范围以配置为准。

`pnpm test:browser search` 验证法律聊天、中断恢复、会话管理及消息刻度导航；`pnpm test:browser flows` 验证会话切换、节点输入输出、缺失轨迹、只读刷新与移动端。
