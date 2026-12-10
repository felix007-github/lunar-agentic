# 统一前端

法律对话输入框提供“上传 HTML”；选择文件后自动识别并生成标注结果，聊天中只显示文件卡片、简短结果和查看、下载入口。“查看文件”在右侧打开原文预览，可预览引用高亮，直接下载标注 HTML。刷新和切换会话只读取已保存结果。

Studio 与法律搜索共用一个 React + TypeScript 项目、一个 HTML 入口和一个路由树。开发默认地址为 `http://127.0.0.1:5100`。

## 启动与路由

首次安装在仓库根目录运行 `uv run --locked scripts/setup.py`。只安装主站前端依赖时，在 `frontend/` 执行 `pnpm install --frozen-lockfile`。从仓库根目录单独启动前端：

```powershell
pnpm --dir frontend dev
```

同时启动本地平台可用根命令 `uv run lunar-dev`；启动器的 profiles、端口和私有数据目录参数见[启动器说明](../scripts/README.md)。它不重装前端依赖，也不修改本地配置文件。前端通过 `VITE_API_URL` 指定公共 API 基址，默认 `/api`；可按需覆盖 Core 或 AI 的单个 endpoint。

| 路由 | 模块 | 用途 |
| --- | --- | --- |
| `/login` | Auth | 登录与自行注册，`mode=register` 切换注册表单 |
| `/files-center` | Studio | 文件与审阅案例 |
| `/human-loop/:id` | Studio | 编辑器、审阅与 AI 助手 |
| `/search` | Search | 法律资料对话、HTML 上传与引用标注 |
| `/users` | Auth | 浏览用户列表及管理员账号操作 |

登录确认后，根路由进入 `/files-center`。业务页面均经过 `RequireAuth`，未登录会转到 `/login`；登录后可返回经过同源路径校验的原页面。Data Bank、Assistant 和 Users 共用 `App` 的侧栏布局，Human Loop 使用并列的全屏布局。未知路径返回资料库。DEX 位于独立实验项目。

Data Bank 对所有登录用户共享展示 Documents 文件和非演示 MCP 检索快照，支持单文件入库、人工审核和下载。新增上传仍保存在上传者工作区，既有文件和元数据不搬迁或复制。Tools 生产默认资料目录为空，原合成示例仅用于测试，已导入的演示快照已删除，对应旧 ID 返回 404。后续接入的非演示检索来源按归属用户及来源分别展示，预览显示正文与来源信息；同步会跳过演示条目并提示数量。会话 HTML 附件与引用标注仍私有，不进入资料库。资料所有者和管理员可通过同一个 Human Loop 编辑和保存独立 HTML 与配对文档中的 HTML。其他用户只读查看，资料所有者的聊天仍为私有。删除审阅案例后保留资料文件。规则见[资料库说明](../docs/DATA_BANK.md)。

Data Bank 上传前需选择文档类型：法律法规、判例文书、合同协议、研究报告、业务文档或其他，同批及配对文件共用所选类型。列表将“文件格式”“文档类型”和“上传者”分列，上传者由后端认证会话确定。历史资料分别显示“原始文档”和“未分类”，前端不以当前登录用户或文件名补填历史信息。上传请求发送必填 `document_type`，条目读取 `documentType` 和 `uploaderName`，枚举约定见[资料库说明](../docs/DATA_BANK.md#上传与导入)。

列表的「更多操作」菜单按 `canRename`、`canDelete`、`canDeleteReview` 展示重命名和删除，仅归属用户或当前管理员可管理，原业务引用保护继续生效。重命名保留原内容、格式、类型与上传者；刷新、名称筛选及下载使用新名称，重复上传或导入不会覆盖用户命名。「资料名称」「文档类型」「入库来源」组合筛选、计数和分页在聚合所有资料后统一计算。共享 ID 作为完整字符串使用，不自行解析为私有接口的资源 ID。名称与授权约定见[资料重命名](../docs/DATA_BANK.md#资料重命名)。

后端启动方式见[服务说明](../docs/development/services.md)。Lunar API 在默认 8000 端口承载 documents、studio、search 与 citations 模块；Tools 保持为独立的 4322 MCP 服务。Agent 通过 MCP 连接 Tools，浏览器只访问统一 HTTP API。Vite 将 `/api` 原样代理到 Lunar API；生产部署也需要该入口与 SPA 页面回退。

Studio 的摘要分块与归并属于同一根任务。接受提案表示已应用到编辑器，文件保存是独立操作。执行排障可按 `requestId` 或 `runId` 查询[结构化日志](../docs/development/services.md#执行日志)。

## 登录与个人工作区

本地开发启动器默认在空用户库初始化管理员，凭据与关闭方式见 [Auth 本地初始化](../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。未启用初始化时，空库首个注册账号成为管理员并接收已有工作区；后续账号私有工作区从空开始，登录后仍可浏览共享资料库。已有用户时继续使用原凭据，前端不自动登录。账号菜单提供退出登录，管理员另有用户管理入口和共享资料管理权限，不因此获得他人的会话、标注结果或私有编辑工作区读取权。后端逐请求校验实际身份、资源链接和管理权限。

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
├── config/            Vite 开发插件
├── scripts/
│   └── test.mjs        统一测试入口
├── tests/
│   ├── *.test.mjs      Studio、登录状态与请求隔离应用单测
│   ├── editor-setup.cjs 编辑器 Jest 初始化
│   ├── browser/        浏览器回归
│   │   ├── fixtures/   隔离 API、模型及浏览器测试辅助文件
│   │   └── search/     法律搜索、会话及恢复浏览器回归
│   └── search/         搜索 Markdown 与 SSE 单测
├── package.json        主站前端依赖和命令
├── pnpm-workspace.yaml 主站 pnpm 配置
└── pnpm-lock.yaml      主站依赖锁文件
```

源码按前端技术职责分类，不设置 `features/`、`modules/` 或独立的 Studio／Search 源码树。统一 `@/` 指向 `src/`，具体边界见[源码目录说明](src/README.md)。页面组合组件、hooks、状态和服务；编辑器能力独立保留在 `editor/`。样式保留现有容器作用域，平台只有一套 React 根节点和 Router。

## 验证

在 `frontend/` 运行以下命令。从仓库根目录执行同一检查时使用 `pnpm --dir frontend <命令>`。

```powershell
pnpm typecheck
pnpm build
pnpm test
pnpm test:unit
pnpm test:browser
```

`test` 运行应用单测与编辑器集成测试。`test:unit` 运行应用单测，也是 pre-commit 的快速检查入口。`test:browser` 运行浏览器回归。具体范围通过参数选择：

```powershell
pnpm test:unit search
pnpm test editor
pnpm test:browser studio
pnpm test:browser search
pnpm test:browser studio-runs
pnpm test:browser data-bank
pnpm test:browser --list
```

所有入口都可加 `--list` 预览选中的命令。单测模块为 `studio`、`search`，浏览器模块为 `studio`、`search`、`citations`、`navigation`，也可使用列表中的单个用例名称。编辑器参数直接传给 Jest，例如 `pnpm test editor --runTestsByPath src/editor/__tests__/ai/protocol.spec.ts`。

集合统一在 [scripts/test.mjs](scripts/test.mjs) 管理。应用单测自动发现 `tests/` 根目录与 `tests/search/` 中的 `.test.mjs`；应用单测文件串行执行，避免同时初始化多个 Vite 实例，搜索单测保留共享进程策略。编辑器 Jest 初始化位于 `tests/editor-setup.cjs`。浏览器脚本位于 `tests/browser/`，搜索浏览器测试自动发现其 `search/` 子目录中的 `.browser.mjs`，共享辅助文件位于 `tests/browser/fixtures/`。浏览器测试顺序执行，任一组失败即停止并返回失败状态。Vite 开发插件单独位于 `config/vite-plugins.ts`，由 `vite.config.ts` 引入。

`pnpm test:browser studio` 运行表格、AI 编辑、SSE、节点定位和任务状态回归。`studio-tables` 验证单元格空白处点击与完整表格。`studio-runs` 覆盖 RunStore、文档聊天存储和人工接受／拒绝。`app-navigation` 覆盖公共侧栏、移动端菜单、Escape 焦点返回及站内导航。

`pnpm test:browser data-bank` 验证资料来源列表、安全预览、实际下载、独立上传、手动同步提示及资料和审阅案例的分别删除；它也属于 `navigation` 浏览器集合，使用受控账号和资料，不访问真实工作区。

`pnpm test:unit studio` 同时包含登录 Provider、请求取消、迟到响应、账号缓存及文件列表归属回归。`pnpm test:browser citations` 使用真实 Cookie 验证注册、登录、退出、会话重启恢复、私有文件下载及跨用户资源访问。

模型使用受控替身，不请求外部模型。浏览器回归按用例使用 API 替身或独立 PostgreSQL 测试库及随机 schema，并使用隔离文件目录，不创建真实工作区账号。真实 API 夹具需要先准备项目 PostgreSQL；入口见[后端开发](../docs/development/services.md#验证)。Windows 受限沙箱需要允许启动本地浏览器和子进程。

页面入口见 [pages](src/pages/README.md)，业务背景见 [Studio 集成](../docs/lunar-studio/ASSISTANT_INTEGRATION.md) 与 [法律搜索和附件问答](../services/lunar-api/src/lunar_api/search/README.md)，包联调方式见[本地组件包](../docs/lunar-studio/LOCAL_PACKAGES.md)。依赖版本以本目录的 `pnpm-lock.yaml` 为准。

`pnpm lint` 按 ESLint 配置检查。Search 页面由类型检查、单测和浏览器回归验证覆盖。

`pnpm test:browser search` 验证法律聊天、中断恢复、会话管理及消息刻度导航。
