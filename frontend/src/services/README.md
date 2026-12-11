# 前端服务访问与请求编排

`services/` 集中公开 API 地址、HTTP/SSE 传输和请求编排。React 页面与组件通过这些边界访问统一 Lunar API；浏览器不直接连接 AI 服务或模型 Gateway。

| 入口 | 职责 |
| --- | --- |
| `api-config.ts` | 公共 API 基址与可选 endpoint 覆盖 |
| `documents-base.ts`、`http-client.ts` | 文档 API 地址与共享 HTTP 访问 |
| `authenticated-fetch.mjs` | Cookie 请求、会话取消、响应版本检查及 401 通知 |
| `library-api.ts` | Data Bank 共享列表、上传、导入、改名、删除及下载 |
| `documents-api.ts` | 私有审阅案例详情、HTML 保存和文件下载地址 |
| `chat-history-api.ts` | 文档聊天历史访问 |
| `operations-api.ts` | Assistant 的请求与错误处理 |
| `search-api.ts`、`search-stream.mjs` | Assistant 会话、资料问答请求与流事件 |
| `citations-api.ts` | 通过 `/api/citations` 上传和预览会话 HTML 附件，兼容已有文件链接和导出 |
| `ai-editor/` | 编辑请求、检索、响应校验、上下文与分块摘要请求编排 |

默认 API 基址为 `/api`。文档 AI 使用 `/api/ai-editor`，Assistant 会话和问答使用 `/api/legal`。开发代理与端口配置见[前端开发](../../../docs/development/frontend.md)。

账号接口由 [`auth/auth-api.ts`](../auth/auth-api.ts) 封装，登录生命周期由 [`AuthProvider`](../auth/README.md) 管理。业务 Fetch 请求携带 Cookie、禁用响应缓存并合并调用方与会话级 AbortSignal；共享 Axios 使用 `withCredentials` 和同一个会话版本。身份变化会取消旧请求，迟到的成功响应不能进入当前会话；旧版本的 Axios 401 也不能使新账号退出。当前会话的业务 401 通知登录边界，403 则作为权限错误处理，不自动退出。

登录、注册、退出和 `/auth/me` 使用专门的账号请求流程：同一标签页的 Cookie 写操作串行完成，Provider 控制状态归属和重校验。它们不通过业务 401 通知相互触发退出。后端仍对业务资源与下载独立认证和隔离，前端的取消、路由守卫及菜单展示不能替代权限校验。文件列表和聊天 reducer 还需保留请求归属检查，防止已解析的旧响应在 Redux 重置后写回。

`VITE_` 变量只保存公开地址，不保存模型凭证。保留单 endpoint 覆盖是为了嵌入和测试，日常运行仍访问一个 Lunar API。客户端取消应传递 AbortSignal；读取历史、刷新和离开页面不自动重发模型任务。

AI 请求编排通过类型化编辑器接口获取上下文和展示提案，接受操作仍由编辑器完成版本、目标与权限校验后执行。服务层不绕过这些校验，也不把模型输出直接作为可执行编辑操作。

目录边界见 [src](../README.md)。业务背景见 [Studio 集成](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与 [Assistant 资料检索与问答](../../../services/lunar-api/docs/search.md)，后端配置和数据位置见 [Lunar API](../../../services/lunar-api/README.md)。
