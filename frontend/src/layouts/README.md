# 页面布局

`layouts/` 负责内容容器、页面框架与面板排列，不承载独立路由、业务存储或 API 协议。

| 布局 | 职责 |
| --- | --- |
| `DocumentLayout.tsx` | 文档页面的公共容器与样式作用域 |
| `HumanLoopLayout.tsx` | Human Loop 独立全屏路由的容器与加载占位 |
| `OperationsLayout.tsx` | Assistant 页面的容器与样式作用域 |
| `EditorWorkspaceLayout.tsx` | 工作区标题、编辑区域、分隔条、助手与加载／错误展示 |

平台导航由 `app/` 管理，具体路由页位于 `pages/`。编辑器工作区桌面排列为编辑器、分隔条、右侧助手；窄屏按同一 DOM 顺序纵向排列。面板宽度、拖拽、键盘与持久化逻辑放在 `hooks/editor/useAssistantPanelResize.ts`，布局只接收相应属性和回调。

文档加载、保存、提案接受／拒绝、预览失效和当前编辑模式由页面及 hooks 协调。布局不复制这些状态，也不从历史记录重新应用提案。

登录状态和访问控制由布局之外的 `AuthProvider`、`RequireAuth` 及服务端处理。平台账号菜单位于公共导航中；不在布局内另建会话缓存或通过隐藏菜单代替权限校验。身份变化后的请求取消、状态清理和业务内容重新挂载见[前端用户模块](../auth/README.md)。

职责总览见 [src](../README.md)，相关入口见[路由页面](../pages/README.md)、[编辑器装配](../editor/README.md)与[助手组件](../components/assistant/README.md)。业务设计见 [Studio 编辑器数据流](../../../docs/lunar-studio/EDITOR_DATA_FLOW.md)与 [法律搜索和附件问答](../../../services/lunar-api/src/lunar_api/search/README.md)。
