# Assistant HTML 附件

在 `/assistant` 上传 HTML 后，文件保存在所属会话中，可预览、下载和作为后续问答的资料。新附件上传时保存文档及会话消息，模型在用户提出原文问题时才参与。既有的引用标注仍可预览和下载。

## 上传、查看和追问

1. 选择 UTF-8 的 `.html` 或 `.htm` 文件，单文件最多 2 MiB，正文最多 120,000 字符和 6,000 个文本块。上传时过滤脚本、事件处理器和活动嵌入。
2. 附件卡片读取标注摘要。点击「查看文件」时加载右侧只读富文本预览。下载会保留原文和已有标注，响应附带内容安全策略。
3. 提出与文档相关的问题。API 校验当前会话和文件归属，再为 Assistant 提供文件版本和原文文本块。回答中的原文引用沿用会话附件的定位能力。

全部附件 API 均需登录，其他用户的附件和会话在当前工作区返回 404。上传并关联会话、从文件建立会话，以及删除对话后解除关联，由 `ConversationService` 在当前用户的 Search/Citations schema 之间提交一个 PostgreSQL 事务。解除关联后仍保留 HTML。工作区权限见 [Auth](auth.md)。

Citations 模块将 HTML、会话归属及既有标注保存在 `<用户存储前缀>_citations`，默认 `lunar_citations`。上传、查看、建立会话和下载只访问当前用户的业务存储。旧自动识别入口已退役。数据库初始化及备份见 [Lunar API](../README.md#初始化与备份)。

| API | 用途 |
| --- | --- |
| `POST /api/citations/documents` | multipart 单 HTML 上传，可通过 `conversationId` 绑定已有会话，查询参数 `include_preview=false` 返回摘要 |
| `POST /api/citations/documents/{id}/conversation` | 将原有文件关联到会话，重复调用复用有效关联 |
| `GET /api/citations/documents/{id}` | 查看附件和已有标注，查询参数 `include_preview=false` 只读取摘要 |
| `GET /api/citations/documents/{id}/export` | 下载 HTML，包含原有标注 |

## 验证

从仓库根目录运行 `uv run scripts/postgres.py test` 验证后端。前端浏览器入口及隔离数据库规则见[前端开发](../../../docs/development/frontend.md)。
