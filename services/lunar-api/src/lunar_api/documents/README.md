# Documents

Lunar API 的文档持久化模块，负责 PDF/HTML 文件、审阅案例、保存后的 HTML 与聊天记录。它和 Studio 共用业务进程，通过 `module.install()` 注册路由、`module.resources()` 创建存储；生产统一启动 [Lunar API](../../../README.md)。

## API 与存储

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/api/files` | 批量上传 PDF/HTML |
| GET | `/api/files/{id}/download` | 下载存储内容 |
| GET / POST | `/api/review-cases` | 列表与创建 PDF/HTML 配对 |
| GET / DELETE | `/api/review-cases/{id}` | 读取或删除案例 |
| PUT | `/api/review-cases/{id}/html` | 保存 HTML |
| GET | `/api/review-cases/{id}/chat-messages` | 分页聊天记录 |
| GET / PUT | `/api/review-cases/{id}/chat-messages/{message_id}` | 稳定 ID 读取与更新消息 |

数据目录由统一 Settings 的 documents 路径提供，包含 `lunar-agent.db` 与 `files/<sha256>`。Store 每次操作使用独立 SQLite 连接。文件内容按哈希去重；更新 HTML 或删除案例后，只清理不再被其他案例引用的内容。新上传文件有待配对租约，显式清理工具保留 dry-run 默认行为。

允许 `.pdf`、`.html`、`.htm`。不支持的扩展名进入上传结果的 `skipped`；HTML 上传与保存移除 script/style 和审阅导航 UI，未闭合的相关标签会拒绝。文件与案例引用关系校验继续保留。

## 聊天与编辑边界

每个案例有一组按 sequence 排序的聊天消息。稳定 ID 重复保存只更新正文、状态与 metadata，不改变原 sequence/创建时间；分页默认 100 条、最多 200 条，可用 before 读取更早记录。

状态包括 complete、error、stopped、pending、accepted、rejected、obsolete。只保存最终消息与有界历史摘要，SSE 片段不落为完整回复。Studio 通过本地异步 ChatStore 访问本模块；同步 SQLite/文件操作在线程中运行，取消时等待已开始操作退出后释放轮次锁。

接受 AI 提案表示编辑器已应用修改，不是保存 HTML。用户保存操作才调用 HTML 写入接口；历史消息和 Run 不具有再次执行编辑操作的权限。

## 验证

从仓库根目录执行：

```powershell
uv run --directory services/lunar-api pytest tests/documents -q
```

覆盖文件、案例、历史幂等、失效状态、清理租约与原数据库兼容。配置及已有数据路径选择见 [Lunar API](../../../README.md#配置与数据)，通用编辑器仍在独立 web-components 仓库维护。
