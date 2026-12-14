# 路由页面

`pages/` 只放路由入口与页面组合。路由声明在 `app/router/`，页面复用 `layouts/`、`components/`、`hooks/`、`services/` 和 `store/`，不在这里重新建立组件或网络访问子树。

公开的登录／注册页面 `/login` 位于 `auth/LoginPage.tsx`；下表业务路由均在 `RequireAuth` 之下。会话加载或校验失败时显示登录状态界面，未登录时跳转到登录页，不先挂载业务页面。登录成功后只接受安全的同源站内返回路径；身份切换按用户 ID 重建业务路由内容。具体规则见[前端用户模块](../auth/README.md)。

| 页面 | 路由 | 用途 |
| --- | --- | --- |
| `DocumentLibraryPage.tsx` | `/files-center` | Data Bank 资料列表、筛选、入库、下载与人工审核入口 |
| `DocumentWorkspacePage.tsx` | `/human-loop/:id` | 有文档编辑权限的用户取得编辑锁后可修改及保存 HTML，也可使用 AI 助手。所有者可查看该资料的私有聊天历史。检索资料和无编辑权限的 HTML 可只读查看 |
| `AssistantPage.tsx` | `/assistant` | Data Bank 检索与原文问答、流式回答、HTML 附件上传与右侧预览 |

会话附件可用于直接预览和原文问答。既有标注结果随文件卡片载入并可下载。

Data Bank 分别显示 PDF 和 HTML。PDF 用浏览器新标签页打开，HTML 的资料 ID 在首次编辑和保存后保持稳定。会话附件保存在原对话中。

文档工作区隐藏平台侧栏，桌面编辑器在左、助手在右，窄屏按编辑器、助手的顺序排列。关闭操作由页面处理，确认后直接关闭当前页。编辑器模式、预览是否仍有效、人工决定和文件保存保持原有约束。

Human Loop 同时只允许一个页面编辑同一份 HTML 资料。其他页面可只读查看，并在页头看到当前编辑者。编辑页通过带会话认证的 SSE 连接续期，连接中断时通过续期接口恢复。等待页通过 SSE 接收编辑锁获取、释放和自然到期的通知，在需要时核对编辑权，接手时载入最新保存的正文。通知连接不可用时，等待页通过定期检查恢复。关闭页面会尝试释放锁，意外断线后的锁由服务端超时释放。

浏览器刷新和路由切换只载入已保存的历史。编辑器聊天历史会展示历史提案和人工决定。

源码职责总览见 [src](../README.md)。业务行为与协议见 [Studio 集成](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)、[Assistant 资料检索与问答](../../../services/lunar-api/docs/search.md)和 [Agent Run](../../../contracts/agent-run-v1/README.md)。启动与测试见[前端说明](../../README.md)。
