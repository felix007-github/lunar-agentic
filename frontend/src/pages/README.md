# 路由页面

`pages/` 只放路由入口与页面组合。路由声明在 `app/router/`，页面复用 `layouts/`、`components/`、`hooks/`、`services/` 和 `store/`，不在这里重新建立组件或网络访问子树。

公开的登录／注册页面 `/login` 位于 `auth/LoginPage.tsx`；下表业务路由均在 `RequireAuth` 之下。会话加载或校验失败时显示登录状态界面，未登录时跳转到登录页，不先挂载业务页面。登录成功后只接受安全的同源站内返回路径；身份切换按用户 ID 重建业务路由内容。具体规则见[前端用户模块](../auth/README.md)。

| 页面 | 路由 | 用途 |
| --- | --- | --- |
| `DocumentLibraryPage.tsx` | `/files-center` | 文件上传、审阅案例列表与分页 |
| `DocumentWorkspacePage.tsx` | `/human-loop/:id` | 文档编辑、AI 助手、提案处理与保存 |
| `SearchPage.tsx` | `/search` | 搜索会话、流式回答、HTML 上传、自动引用标注、右侧文件预览与显式恢复 |
| `CitationsPage.tsx` | `/citations`、`/citations/:id` | 旧引用链接转到 `/search`，复用已保存文件 |

文档工作区隐藏平台侧栏，桌面编辑器在左、助手在右，窄屏按编辑器、助手的顺序排列。关闭操作由页面处理，确认后直接关闭当前页。编辑器模式、预览是否仍有效、人工决定和文件保存保持原有约束。

页面不根据浏览器刷新、路由切换或读取历史自动重新调用模型。搜索恢复需要显式操作；运行视图读取到的历史提案不会再次应用到编辑器。

源码职责总览见 [src](../README.md)。业务行为与协议见 [Studio 集成](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)、[法律搜索和附件问答](../../../services/lunar-api/src/lunar_api/search/README.md)和 [Agent Run](../../../contracts/agent-run-v1/README.md)。启动与测试见[前端说明](../../README.md)。
