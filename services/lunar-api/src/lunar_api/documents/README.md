# Documents

Documents 是 [Lunar API](../../../README.md) 同一业务进程内的文档持久化模块，负责 PDF/HTML 文件、审阅案例、保存后的 HTML 与文档聊天记录。它与 Studio、Search、Citations 共用生产入口和端口，不单独部署；通过 `module.install()` 注册路由、`module.resources()` 创建存储。`app.py` 仅作为隔离测试工厂。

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

数据目录由 `lunar_api.config.Settings` 的 documents 路径提供，默认是仓库根 `data/documents/`，包含 `lunar-agent.db` 与 `files/<sha256>`。Store 每次操作使用独立 SQLite 连接。文件内容按哈希去重；更新 HTML 或删除案例后，只清理不再被其他案例引用且没有有效待配对租约的内容。新上传文件的租约为 24 小时，重复上传会续期；显式清理工具默认只预览。

允许 `.pdf`、`.html`、`.htm`。不支持的扩展名进入上传结果的 `skipped`；HTML 上传与保存移除 script/style 和审阅导航 UI，未闭合的相关标签会使该文件进入 `skipped` 或使保存返回 400，不会把整个上传批次都视为失败。文件与案例引用关系校验继续保留。案例列表默认每页 10 条，最多 100 条；删除案例同时级联删除其文档聊天，不自动删除 Studio 的运行日志。

## 聊天与编辑边界

每个案例有一组按 sequence 排序的聊天消息。稳定 ID 重复保存只更新正文、状态与 metadata，不改变原 sequence/创建时间；分页默认 100 条、最多 200 条，可用 before 读取更早记录。

状态包括 complete、error、stopped、pending、accepted、rejected、obsolete。文档聊天由客户端先通过 Studio 的轮次接口创建 pending 用户消息，再关联轮次发起模型请求，随后保存最终回复、提案说明或失败/停止状态；未关联轮次的独立 AI 请求不自动写入本模块，SSE 预览片段也不作为完整回复落库。消息写入接口允许正文最多 200000 字符、序列化 metadata 最多 100000 字符；用于模型上下文的有界历史由 Studio 另外构建。Studio 通过本地异步 ChatStore 访问本模块；该适配器在线程中运行同步存储，取消时等待已开始操作退出后释放轮次锁。

接受 AI 提案表示编辑器已应用修改，不是保存 HTML。用户保存操作才调用 HTML 写入接口；历史消息和 Run 不具有再次执行编辑操作的权限。

本模块拥有文档文件、案例与文档聊天的数据；Studio 拥有模型执行日志，Search 与 Citations 分别拥有法律会话和上传 HTML 标注副本。Flows 是同进程的只读运行查询层，不执行编辑或写入本模块。Search/Citations 的会话事务和共享模型容量不属于 Documents；独立 MCP Tools 提供外部能力，`lunar-gateway` 是无端口的模型传输库。

## 验证

从仓库根目录执行：

```powershell
uv run --directory services/lunar-api pytest tests/documents -q
```

覆盖文件、案例、历史幂等、失效状态、清理租约与原数据库兼容。配置及已有数据路径选择见 [Lunar API](../../../README.md#配置与数据)，通用编辑器仍在独立 web-components 仓库维护。

清理孤立内容可运行 `uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files`；确认预览后添加 `--apply` 才会删除过期且无引用的文件。它是维护命令，不是独立服务。
