# 前端源码目录

源码按前端职责组织，统一使用 `@/` 指向 `src/`。Studio 与 Assistant 共用这些目录。业务背景见 [Studio 集成说明](../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与 [Assistant 资料检索与问答](../../services/lunar-api/docs/search.md)。

| 目录 | 职责 |
| --- | --- |
| `app/` | 应用入口装配、路由、Provider 与平台导航 |
| [auth/](auth/README.md) | 登录、注册、会话生命周期、路由守卫和账号管理 |
| [pages/](pages/README.md) | 路由页面，组合组件、hooks、状态与服务调用 |
| [layouts/](layouts/README.md) | 页面框架、内容区域与面板布局 |
| `components/` | 可组合的 UI；页面展示片段也放在这里 |
| `hooks/` | React 生命周期、交互状态、请求取消和容器协调 |
| [services/](services/README.md) | API 地址、HTTP/SSE 访问、AI 传输和请求编排 |
| `store/` | Redux 配置、slice、selector 与异步 action |
| `types/` | 跨文件使用的 TypeScript 类型与接口 |
| `models/` | 会话、流程与编辑记录的转换、校验和推导 |
| `utils/` | 日期、Markdown 等辅助函数和库 |
| `assets/` | 字体等静态资源；全局与页面样式位于 `assets/styles/` |
| [editor/](editor/README.md) | 本产品的编辑器装配、插件、Schema、源码投影和编辑器测试 |

`main.tsx` 按 `AppProviders`（Redux、AntD 主题）、`AuthProvider`、`RouterProvider` 的顺序装配应用。业务路由组合 `pages/` 中的页面，公开登录页和守卫放在 `auth/`；`RequireAuth` 在身份确认前阻止业务界面挂载，账号变更后按用户 ID 重新挂载路由内容。页面把可复用展示拆到 `components/`，把有状态协调拆到 `hooks/`。组件和 hooks 可以按用途设子目录，但不再把组件、服务、状态和样式复制成一个业务模块目录。

服务地址集中在 `services/api-config.ts`，网络请求经 `services/` 复用。Redux 保存可序列化的界面状态；编辑器实例、AbortController 与传输对象不放入 Redux。文档是否已应用修改、是否保存到文件仍是不同状态。

`hooks/editor/useDocument.ts` 协调服务端保存版本、正文脏状态和本机草稿；`models/document-drafts.ts` 按账号、文档与编辑窗口保存独立草稿，避免一个标签页清理另一个标签页的修改。编辑器通过非破坏性的正文快照通知同步已接受的修改，读取源码草稿不会重置撤销记录。`useDocumentNavigation` 统一处理路由离开和浏览器关闭提示；草稿恢复、冲突提示与保存状态展示位于 `components/editor/DocumentPersistenceNotice.tsx`。

用户状态集中在 `auth/`，退出或身份变化会重置 Redux 并取消旧请求。传输层检查会话版本，文件列表与聊天状态再检查请求归属，避免迟到响应回写其他账号的界面。令牌只通过 HttpOnly Cookie 传递；localStorage 中的书签 ID 按用户命名空间保存，不作为权限依据。具体约束见[前端用户模块](auth/README.md)。

`editor/` 独立保留，因为它有自己的编辑协议、版本与事务约束；它不是第二个前端应用。通用引擎和公式、表格能力来自 `@mache-hangar` 发布包，产品插件留在本仓库。ProseMirror API 统一从 `@mache-hangar/lunar-editor-core/pm` 导入。

相邻样式可随组件或布局就近维护；跨页面样式与全局基础样式集中在 `assets/styles/`。新增文件先判断它负责渲染、生命周期、服务访问还是数据处理，再放入对应目录，不为迁移前的路径保留转发文件。

开发、配置和验证命令见[统一前端说明](../README.md)与[前端开发](../../docs/development/frontend.md)。
