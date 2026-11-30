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
pnpm --dir frontend test:unit
pnpm --dir frontend test:editor
pnpm --dir frontend test:e2e:app-navigation
pnpm --dir frontend test:browser:studio
pnpm --dir frontend test:e2e:runs
pnpm --dir frontend test:browser:search
pnpm --dir frontend test:browser:flows
pnpm --dir frontend test:e2e:citations
```

`test:browser:studio` 顺序运行编辑器表格、AI 编辑、SSE、节点定位与Studio 本地运行详情 共五组浏览器回归。`test:e2e:runs` 可单独验证真实统一 Lunar API 的 Studio RunStore、documents 聊天存储与本地运行 API：摘要 Map/Reduce 同一根运行、生成中只读查看、人工接受／拒绝／预览失效、历史重载定位，以及 本地记录的整个 API 重启恢复。模型使用受控替身，不请求外部模型。测试服务使用独立数据目录；Windows 受限沙箱需要允许启动本地浏览器和子进程。

`test:e2e:tables` 先检查单元格空白处的真实点击，再运行完整表格编辑回归。`lunar-editor-react@0.0.4` 已包含单元格定位修复，使用正式发布包即可。

`test:e2e:app-navigation` 单独验证公共侧栏：桌面折叠与展开、四个侧栏入口无整页重载、移动端菜单和 Escape 焦点返回，以及横向布局与编辑器挂载保持。业务 API 使用只读本地替身，并断言导航不发送模型或写入请求。

页面入口见 [pages](src/pages/README.md)，业务背景见 [Studio 集成](../docs/lunar-studio/ASSISTANT_INTEGRATION.md) 与 [搜索与历史资料](../docs/lunar-loop/README.md)，包联调方式见[本地组件包](../docs/lunar-studio/LOCAL_PACKAGES.md)。单一工作区锁文件在仓库根目录，勿在本目录生成第二份锁文件。

`pnpm --dir frontend lint` 保留原有检查基线；迁入的 Search/Flows/Runs 页面继续由类型检查、单测和浏览器回归验证，具体 ESLint 范围以配置为准。

`test:browser:search` 验证法律聊天、真实执行记录的流程查看与中断恢复；`test:browser:flows` 验证会话切换、节点输入输出、缺失轨迹、只读刷新与移动端。
