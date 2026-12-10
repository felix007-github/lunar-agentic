# 路由页面

`pages/` 只放路由入口与页面组合。路由声明在 `app/router/`，页面复用 `layouts/`、`components/`、`hooks/`、`services/` 和 `store/`，不在这里重新建立组件或网络访问子树。

公开的登录／注册页面 `/login` 位于 `auth/LoginPage.tsx`；下表业务路由均在 `RequireAuth` 之下。会话加载或校验失败时显示登录状态界面，未登录时跳转到登录页，不先挂载业务页面。登录成功后只接受安全的同源站内返回路径；身份切换按用户 ID 重建业务路由内容。具体规则见[前端用户模块](../auth/README.md)。

| 页面 | 路由 | 用途 |
| --- | --- | --- |
| `DocumentLibraryPage.tsx` | `/files-center` | Data Bank 资料列表、筛选、入库、下载与人工审核入口 |
| `DocumentWorkspacePage.tsx` | `/human-loop/:id` | 所有者和管理员编辑及保存 HTML，所有者可使用自己的 AI 助手。PDF、检索资料和无编辑权限的共享资料均使用同一个入口查看 |
| `SearchPage.tsx` | `/search` | 搜索会话、流式回答、HTML 上传、自动引用标注、右侧文件预览与显式恢复 |

引用标注通过 `/search` 的对话上传与文件卡片使用，已保存结果随会话载入。

Data Bank 保留用户上传的 PDF/HTML，同一审阅案例只显示一条资料。原演示检索快照已从业务库删除，旧 ID 返回 404；Tools 生产默认目录为空，合成示例仅用于测试。会话附件仍留在原对话，不进入资料库。

文档工作区隐藏平台侧栏，桌面编辑器在左、助手在右，窄屏按编辑器、助手的顺序排列。关闭操作由页面处理，确认后直接关闭当前页。编辑器模式、预览是否仍有效、人工决定和文件保存保持原有约束。

页面不根据浏览器刷新、路由切换或读取历史自动重新调用模型。搜索恢复需要显式操作；运行视图读取到的历史提案不会再次应用到编辑器。

源码职责总览见 [src](../README.md)。业务行为与协议见 [Studio 集成](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)、[法律搜索和附件问答](../../../services/lunar-api/src/lunar_api/search/README.md)和 [Agent Run](../../../contracts/agent-run-v1/README.md)。启动与测试见[前端说明](../../README.md)。
