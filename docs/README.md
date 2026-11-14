# 项目说明导航

## lunar-agentic 迁移验证（2026-11-14）

已将原项目的源码、契约、测试和说明迁入当前仓库，并保留当前仓库 Git 历史。
移除被 React/npm 编辑器替代的 Stencil `html-editor`、Changesets、Turborepo 配置，
并将根目录旧数据流说明归并到 `frontend/LUNAR_EDITOR_DATA_FLOW.md`。
历史资料保留六份 Excel 任务板，删除重复 PNG 预览、NDJSON 输出和旧生成脚本。
依赖缓存和虚拟环境不从旧项目复制，前后端依赖在当前目录独立安装。

数据迁移已完成：8 个上传文件、4 个审核案例、29 条聊天记录，以及 5 条向量缓存和
1 条检索索引记录已导入当前项目。迁移使用 SQLite 一致性快照和事务导入，
文件逐个核对 SHA-256，数据库完整性及外键检查通过；原项目数据保留。
缺失的 Orchestrator 和前端开发环境本地配置已恢复，数据和配置均由 Git 忽略。
Qdrant 仍使用原配置指向的独立服务。

验证结果：前端冻结锁文件离线安装、生产构建、TypeScript、ESLint 通过；
普通单测 62/62，编辑器回归 326/327。唯一失败仍为下文记录的摘要分块范围断言，
未修改断言或忽略测试。Core 53/53、Orchestrator 113/113 通过，两个服务的
Ruff 检查与格式检查通过。前后端依赖已在当前目录独立安装。
提交钩子的 Python 检查统一从服务目录运行，避免根目录执行时误判导入分组。

依赖布局核对日期：2026-11-14。这里负责文档导航和维护口径，不替代各模块的运行说明。

## 当前架构

| 模块 | 负责 | 入口 |
|---|---|---|
| Core Service | 文件、审核案例、最终 HTML、聊天记录的持久化 | [服务说明](../services/core-service/README.md) |
| Orchestrator | Python/uv 对话、可信目标绑定、摘要、校验及混合检索 | [运行与配置](../services/orchestrator/README.md) |
| DEX Lab / DEX API | 独立钱包工作台及 Base 配置接口 | [前端](../frontend/apps/dex-lab/README.md)、[后端](../services/dex-api/README.md) |
| lunar-editor-core | 基础 HTML 编辑引擎、SourceDocument/SourceMap、编译、历史与扩展契约 | [内核说明](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md) |
| lunar-editor-react | 通用 React 适配器及可选公式/表格扩展 | [组件说明](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-react/README.md) |
| App editor | lunar-agent 修订、引文、PDF 页码、AI 和产品组件装配 | [产品装配](../frontend/apps/lunar-studio/src/editor/README.md) |
| components / icons | 共享 Stencil UI、图标及已有框架适配 | [组件库](https://github.com/felix007-github/web-components/blob/main/packages/components/readme.md)、[图标库](https://github.com/felix007-github/web-components/blob/main/packages/icons/readme.md) |

原 Node AI 服务和旧 Stencil `html-editor` 包已删除。Stencil 仍用于通用 UI 与图标，
不再用于编辑内核或产品编辑器。ProseMirror 依赖统一由 core 管理，扩展从
`@mache-hangar/lunar-editor-core/pm` 导入；MathLive 由共享公式扩展管理。

通用组件与编辑器均使用 npm 的 `@mache-hangar` 包，源码与包内测试在
[web-components](https://github.com/felix007-github/web-components) 维护。
本仓库不再保留 `frontend/packages`、共享包构建/监听及发布工具。
固定版本与应用命令见[前端说明](../frontend/README.md)。

组件库已升级到线上 `@mache-hangar/components@0.1.4`，全局样式统一使用
`@mache-hangar/components/styles.css`。旧命名样式入口已删除，图标实现由组件发布产物提供。
本次升级已验证冻结锁文件离线安装、peer 依赖、应用类型与生产构建；开发和生产页面的
三种环境 Logo、空默认文案、图标注册及上传弹窗均通过浏览器检查。

Embedding 与 Qdrant 是独立的可选下游服务，Orchestrator 不内置模型，也不自动下载。
手动编辑、Code/Rich 切换和导出不依赖它们；请求检索时若依赖缺失会明确失败。

## 按任务阅读

| 要做什么 | 文档 |
|---|---|
| 了解产品、架构和本地启动 | [根 README](../README.md)、[服务总览](../services/README.md) |
| 开发或构建前端 | [工作区](../frontend/README.md)、[App](../frontend/apps/lunar-studio/README.md) |
| 理解 HTML 到编辑、历史与导出 | [完整数据流](../frontend/LUNAR_EDITOR_DATA_FLOW.md) |
| 编写编辑器扩展 | [core 扩展契约](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md)、[Schema](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/src/schema/README.md) |
| 了解 AI 当前支持范围 | [AI 编辑能力清单](LUNAR_AI_EDITOR_CAPABILITIES.md) |
| 修改 wire 协议、校验或提案 | [跨运行时契约](../contracts/lunar-ai-edit-v1/README.md)、[App AI 实现](../frontend/apps/lunar-studio/src/editor/plugins/ai/README.md) |
| 开发聊天或审阅页面 | [Assistant](../frontend/apps/lunar-studio/src/components/Assistant/README.md)、[Human Loop](../frontend/apps/lunar-studio/src/pages/human-loop/README.md) |
| 验证局部编译与大文档性能 | [Source 性能与回归](LUNAR_SOURCE_PERFORMANCE.md) |
| 排查模型、检索或持久化 | [Orchestrator](../services/orchestrator/README.md)、[Core](../services/core-service/README.md) |

## 验证入口

前端命令在 `frontend` 执行，测试直接加载已发布的 npm 产物：

```powershell
pnpm install --frozen-lockfile
pnpm build:app
pnpm --filter lunar-studio test:unit
pnpm --filter lunar-studio test:editor
```

后端在各自目录运行 `uv sync --locked`，再按对应 README 运行 pytest/Ruff。
修改通用包时在 web-components 验证 core/React，发布后在本仓库运行 App 回归；
只改文档时检查路径、链接、命令和格式。

最近一次编辑器实现验证记录（2026-11-03）：core 33 项、通用 React 3 项、App 单测
62 项通过；编辑集成回归 323 项中 322 项通过。已知失败为
`ai/context-builder.spec.ts` 的单 chunk 摘要范围断言，迁移前已复现。
构建、类型和提交前检查通过。此记录不是后端、浏览器或每次文档变更的重新验收。

2026-11-14 npm 接入验证：本地四个通用包及共享构建/发布工具已移除，固定版本的
线上依赖可冻结锁文件离线安装，peer 检查通过；App 单测 62 项通过。
编辑集成回归 27 个 suite、327 项中 326 项通过，与切换前完全相同，唯一失败仍为
上述摘要范围断言。Jest 直接运行发布的 CJS，并启用 VM modules 执行异步格式化；
投影规模监测保留原断言。生产构建通过，开发与生产浏览器均验证了 Logo、图标资源；
开发页面同时验证了上传弹窗。此次浏览器检查不代替完整编辑、后端或检索验收。

`pnpm test:e2e:ai` 仍使用已删除的详情页路由；`pnpm test:e2e:sse` 仍引用已删除的
Node 服务。二者需要迁移，不能作为当前可用的端到端验证命令。
真实生产文档、IME、浏览器堆内存和端到端检索验收仍需独立验证。

## 历史设计与阶段证据

- Source：[原设计](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/docs/source-aware-mutation-engine-rfc.md)、[阶段记录](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/docs/source-aware-mutation-progress.md)、[SourceUnit 迁移](LUNAR_SOURCE_UNIT_MIGRATION.md)。
- 智能定位：[P4 RFC](LUNAR_AI_SMART_CONTEXT_RFC.md)、[P4 进度](LUNAR_AI_SMART_CONTEXT_PROGRESS.md)。
- 全文字面批次：[P5 RFC](LUNAR_AI_BATCH_REPLACE_RFC.md)、[P5 进度](LUNAR_AI_BATCH_REPLACE_PROGRESS.md)。
- 跨段编辑：[进度与边界](LUNAR_AI_CROSS_PARAGRAPH_PROGRESS.md)。
- 混合检索：[P6 RFC](LUNAR_AI_HYBRID_RETRIEVAL_RFC.md)、[P6 进度](LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)。
- 服务拆分：[阶段记录](SERVICES_ARCHITECTURE_PROGRESS.md)。

这些文档中的旧目录、运行器、测试数量和远程环境是对应阶段的历史证据。
[开发阶段归档](archive/README.md)保存六份原任务板，不是启动依赖；旧的完成率不能代替当前测试结果。

## 维护规则

1. 目录或公开 API 变化时，同步更新模块 README、数据流和引用它的当前入口。
2. AI 能力只在能力清单维护完整状态；协议细节留在契约与 App AI README。
3. 启动、配置和资源限制以服务/包 README 为准；RFC 保留决策背景，Progress 保留带日期的证据。
4. 后续修复应追加新的验证记录，保留历史命令和结果的原始语境，避免把历史描述伪装成当前实现。
5. 通用组件 API 与源码说明在 web-components 维护，本仓库只记录固定 npm 版本和业务集成。
