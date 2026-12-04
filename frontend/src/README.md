# 前端源码目录

源码按前端职责组织，统一使用 `@/` 指向 `src/`。Studio 与法律搜索共用这些目录；不再建立 `features/`、`modules/` 或两套应用源码树。业务背景见 [Studio 集成说明](../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与 [法律搜索和附件问答](../../services/lunar-api/src/lunar_api/search/README.md)。

| 目录 | 职责 |
| --- | --- |
| `app/` | 应用入口装配、路由、Provider 与平台导航 |
| [pages/](pages/README.md) | 路由页面，组合组件、hooks、状态与服务调用 |
| [layouts/](layouts/README.md) | 页面框架、内容区域与面板布局 |
| `components/` | 可组合的 UI；页面展示片段也放在这里 |
| `hooks/` | React 生命周期、交互状态、请求取消和容器协调 |
| [services/](services/README.md) | API 地址、HTTP/SSE 访问、AI 传输和请求编排 |
| `store/` | Redux 配置、slice、selector 与异步 action |
| `types/` | 跨文件使用的 TypeScript 类型与接口 |
| `models/` | 会话、流程与编辑记录的转换、校验和推导 |
| `utils/` | 日期、DOM 就绪、Markdown 等辅助函数和库 |
| `assets/` | 字体等静态资源；全局与页面样式位于 `assets/styles/` |
| [editor/](editor/README.md) | 本产品的编辑器装配、插件、Schema、源码投影和编辑器测试 |

`main.tsx` 启动 React 并接入应用 Provider、主题与样式。路由只装配 `pages/` 中的页面，页面把可复用展示拆到 `components/`，把有状态协调拆到 `hooks/`。组件和 hooks 可以按用途设子目录，但不再把组件、服务、状态和样式复制成一个业务模块目录。

服务地址集中在 `services/api-config.ts`，网络请求经 `services/` 复用。Redux 保存可序列化的界面状态；编辑器实例、AbortController 与传输对象不放入 Redux。文档是否已应用修改、是否保存到文件仍是不同状态。

`editor/` 独立保留，因为它有自己的编辑协议、版本与事务约束；它不是第二个前端应用。通用引擎和公式、表格能力来自 `@mache-hangar` 发布包，产品插件留在本仓库。ProseMirror API 统一从 `@mache-hangar/lunar-editor-core/pm` 导入。

相邻样式可随组件或布局就近维护；跨页面样式与全局基础样式集中在 `assets/styles/`。新增文件先判断它负责渲染、生命周期、服务访问还是数据处理，再放入对应目录，不为迁移前的路径保留转发文件。

开发、配置和验证命令见[统一前端说明](../README.md)与[前端开发](../../docs/development/frontend.md)。
