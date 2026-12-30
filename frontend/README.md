# 统一前端

Assistant 支持检索 Data Bank 资料和追问原文，点击回答中的引用可跳到 Human Loop 的对应位置。通过“上传 HTML”添加会话附件，打开文件卡片可在右侧预览；提交问题后可以基于附件原文继续问答。刷新和切换会话时直接读取已保存的消息和文件，旧的标注产物在对应文件卡片上仍可查看和下载。

Studio 与 Assistant 共用一个 React + TypeScript 项目、一个 HTML 入口和一个路由树。开发默认地址为 `http://127.0.0.1:5100`。

## 启动与路由

首次安装在仓库根目录运行 `uv run --locked scripts/setup.py`。只安装主站前端依赖时，在 `frontend/` 执行 `pnpm install --frozen-lockfile`。从仓库根目录单独启动前端：

```powershell
pnpm --dir frontend dev
```

同时启动本地平台可用根命令 `uv run lunar-dev`；启动器的 profiles、端口和私有数据目录参数见[启动器说明](../scripts/README.md)。它不重装前端依赖，也不修改本地配置文件。前端通过 `VITE_API_URL` 指定公共 API 基址，默认 `/api`；可按需覆盖 Core 或 AI 的单个 endpoint。

| 路由 | 模块 | 用途 |
| --- | --- | --- |
| `/login` | Auth | 登录与自行注册，`mode=register` 切换注册表单 |
| `/files-center` | Studio | Data Bank 资料列表 |
| `/human-loop/:id` | Studio | 编辑器、审阅与 AI 助手 |
| `/assistant` | Assistant | Data Bank 检索与原文问答、HTML 附件预览和问答 |
| `/users` | Auth | 浏览用户列表及管理员账号操作 |

登录确认后，根路由进入 `/files-center`。业务页面均经过 `RequireAuth`，未登录会转到 `/login`；登录后可返回经过同源路径校验的原页面。Data Bank、Assistant 和 Users 共用 `App` 的侧栏布局，Human Loop 使用并列的全屏布局。未知路径返回资料库。DEX 位于独立实验项目。

Data Bank 对所有登录用户共享展示 Documents 文件和既有非演示检索快照，支持单文件入库、已有文档同步、人工审核和下载。新增上传保存在上传者工作区。PDF 可通过自己的资料行打开和下载。HTML 在 Human Loop 中使用同一个资料 ID 打开和编辑，编辑锁和保存版本归属该资料。资料所有者可查看自己的历史聊天。文本预览显示正文与来源信息，会话 HTML 附件保存在私有对话中。规则见[资料库说明](../docs/DATA_BANK.md)。

Data Bank 上传前需选择文档类型，同批文件共用所选类型。可选法律法规、判例文书、合同协议、研究报告、业务文档和其他。列表将 File Type（文件格式）、Document Type（文档类型）和 Uploader（上传者）分列，上传者由后端认证会话确定。历史资料分别显示“原始文档”和“未分类”。上传请求发送必填 `document_type`，条目读取 `documentType` 和 `uploaderName`，枚举约定见[资料库说明](../docs/DATA_BANK.md#上传与导入)。

列表的「更多操作」菜单按 `canRename` 和 `canDelete` 展示重命名和删除，仅归属用户或当前管理员可管理。PDF 按资料 ID 删除。删除 HTML 时，该资料的编辑状态和聊天一并删除。重命名保留原内容、格式、类型与上传者；刷新、名称筛选及下载使用新名称，重复上传或导入不会覆盖用户命名。「资料名称」「文档类型」「入库来源」组合筛选、计数和分页在聚合所有资料后统一计算。共享 ID 作为完整字符串使用，不自行解析为私有接口的资源 ID。名称与授权约定见[资料重命名](../docs/DATA_BANK.md#资料重命名)。

Lunar API 在默认 8000 端口承载权限、资料、编辑器与会话附件。Assistant 在 Lunar API 中检索用户有权读取的 Data Bank 资料，原文问答使用授权资料或附件的正文快照。Lunar AI 默认使用 8100 端口承载模型能力。浏览器通过统一的 `/api` 入口访问 Lunar API，生产部署需要配置该入口与 SPA 页面回退。启动方式见[服务说明](../docs/development/services.md)。

Studio 的摘要分块与归并属于同一根任务。接受提案表示已应用到编辑器，文件保存是独立操作。执行排障可按 `requestId` 或 `runId` 查询[结构化日志](../docs/development/services.md#执行日志)。

Human Loop 编辑页显示“已保存／未保存／版本冲突”，支持 Ctrl/Cmd+S。保存替换当前资料的正文，Data Bank 保留同一条资料和最新 HTML，不逐次新增历史副本；防冲突版本号继续更新。保存会校验读取时的持久版本，其他用户或标签页已保存时返回冲突，保留当前修改，可下载留存并加载最新版本核对。离开、返回、刷新和关闭前提示未保存的修改；没有修改时直接关闭。正文草稿自动保存到当前浏览器的 localStorage，按账号和文档隔离，重新打开后需主动恢复或放弃；退出账号不会将草稿展示给其他账号。它不是服务器备份，清理浏览器存储或存储空间不足会影响恢复，失败时页面会提示。未接受的 AI 建议不会写入正文草稿，恢复旧版本草稿也不能绕过保存冲突校验。用 `pnpm test:browser studio-persistence` 运行隔离的保存与恢复回归。

## 登录与个人工作区

本地开发启动器默认在空用户库初始化管理员，凭据与关闭方式见 [Auth 本地初始化](../services/lunar-api/docs/auth.md#本地默认管理员)。未启用初始化时，空库首个注册账号成为管理员并接收已有工作区；后续账号私有工作区从空开始，登录后仍可浏览共享资料库。已有用户时继续使用原凭据，前端不自动登录。账号菜单提供退出登录，管理员另有用户管理入口和共享资料管理权限，不因此获得他人的会话、标注结果或私有编辑工作区读取权。后端逐请求校验实际身份、资源链接和管理权限。

登录由服务端 HttpOnly Cookie 维持，前端不保存登录令牌。启动及页面恢复时先核对会话，确认身份前不挂载业务界面；退出、失效或切换账号时清空旧界面状态，并取消旧会话的 HTTP/SSE 请求。消息书签 ID 继续按用户命名空间保存，布局偏好保留。多标签页通知、迟到响应和请求归属处理见[前端用户模块](src/auth/README.md)，账号规则与服务端隔离见[用户与会话](../services/lunar-api/docs/auth.md)。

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
│   │   └── search/     Assistant 问答、引用及会话管理浏览器回归
│   └── search/         Assistant Markdown 与 SSE 单测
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

集合统一在 [scripts/test.mjs](scripts/test.mjs) 管理。应用单测自动发现 `tests/` 根目录与 `tests/search/` 中的 `.test.mjs`；应用单测文件串行执行，避免同时初始化多个 Vite 实例，搜索单测保留共享进程策略。编辑器 Jest 初始化位于 `tests/editor-setup.cjs`。浏览器脚本位于 `tests/browser/`，搜索浏览器测试自动发现其 `search/` 子目录中的 `.browser.mjs`，共享辅助文件位于 `tests/browser/fixtures/`。浏览器测试顺序执行，任一组失败即停止并返回失败状态。开发服务器的就绪探针插件定义在 [Vite 配置](vite.config.ts)中。

`pnpm test:browser studio` 运行表格、AI 编辑、SSE、节点定位和任务状态回归。`studio-tables` 验证单元格空白处点击与完整表格。`studio-runs` 覆盖 RunStore、文档聊天存储和人工接受／拒绝。`app-navigation` 覆盖公共侧栏、移动端菜单、Escape 焦点返回及站内导航。

`pnpm test:browser data-bank` 验证资料来源列表、安全预览、实际下载、独立上传、手动同步提示及资料删除；它也属于 `navigation` 浏览器集合，使用受控账号和资料，不访问真实工作区。

`pnpm test:browser risk-devices` 用两个独立浏览器登录隔离的 Admin 和 Able，验证分派、取消分派、提醒连接共享和断线补读。默认使用合成合同，分别模拟服务端返回 503 和浏览器离线，记录网络恢复后建立提醒连接和更新两处页面的耗时。运行 `node tests/browser/risk-devices-e2e.mjs --pdf "<本地 PDF 绝对路径>"` 可用一份能识别出逾期条款的 PDF 副本测试分派与 503 恢复。测试只在本机临时资料库中执行，并核对原文件、合同版本和修改时间。

`pnpm test:unit studio` 同时包含登录 Provider、请求取消、迟到响应、账号缓存及文件列表归属回归。`pnpm test:browser citations` 使用真实 Cookie 验证 HTML 附件上传、预览、重启后追问、私有文件导出及跨用户资源隔离。

模型使用受控替身，不请求外部模型。浏览器回归按用例使用 API 替身或独立 PostgreSQL 测试库及随机 schema，并使用隔离文件目录，不创建真实工作区账号。真实 API 夹具需要先准备项目 PostgreSQL；入口见[后端开发](../docs/development/services.md#验证)。Windows 受限沙箱需要允许启动本地浏览器和子进程。

页面入口和组件包联调分别见[路由页面](src/pages/README.md)及[本地组件包](../docs/lunar-studio/LOCAL_PACKAGES.md)。业务背景见 [Studio 集成](../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与 [Assistant 资料检索与问答](../services/lunar-api/docs/search.md)。依赖版本以本目录的 `pnpm-lock.yaml` 为准。

`pnpm lint` 按 ESLint 配置检查。Assistant 页面由类型检查、单测和浏览器回归验证覆盖。

`pnpm test:browser search` 验证 Assistant 流式问答、Data Bank 检索和原文追问、引用链接、会话管理及消息导航。
