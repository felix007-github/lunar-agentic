# 前端服务访问与请求编排

`services/` 集中公开 API 地址、HTTP/SSE 传输和请求编排，不是一个单独的 Loop 应用或后端服务。React 页面与组件通过这些边界访问统一 Lunar API；浏览器不直接连接模型 Gateway 或 MCP Tools。

| 入口 | 职责 |
| --- | --- |
| `api-config.ts` | 公共 API 基址与可选 endpoint 覆盖 |
| `documents-base.ts`、`http-client.ts` | 文档 API 地址与共享 HTTP 访问 |
| `documents-api.ts`、`chat-history-api.ts` | 文件、审阅案例和文档聊天访问 |
| `operations-api.ts` | 搜索／Loop 共用的请求与错误处理 |
| `search-api.ts`、`search-stream.mjs` | 搜索请求与流事件 |
| `flows-api.ts`、`runs-api.ts` | 轨迹、改进和通用运行的只读访问或显式操作 |
| `evaluations-api.ts` | 评测目录、历史、启动和取消 |
| `ai-editor/` | 编辑请求、检索、响应校验、上下文与分块摘要请求编排 |

默认 API 基址为 `/api`：文件与案例使用原路径，文档 AI 使用 `/api/ai-editor`，搜索使用 `/api/legal`，Loop 使用 `/api/rsi`。法律改进属于 `/api/rsi/legal`，与搜索路径不同。开发代理与端口配置见[前端开发](../../../docs/development/frontend.md)。

`VITE_` 变量只保存公开地址，不保存模型凭证。保留单 endpoint 覆盖是为了嵌入和测试，日常运行仍访问一个 Lunar API。客户端取消应传递 AbortSignal；读取历史、刷新和离开页面不自动重发模型任务。

AI 请求编排通过类型化编辑器接口获取上下文和展示提案，接受操作仍由编辑器完成版本、目标与权限校验后执行。服务层不绕过这些校验，也不把模型输出直接作为可执行编辑操作。

目录边界见 [src](../README.md)。业务背景见 [Studio 集成](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与 [Loop 专题](../../../docs/lunar-loop/README.md)，后端配置和数据位置见 [Lunar API](../../../services/lunar-api/README.md)。
