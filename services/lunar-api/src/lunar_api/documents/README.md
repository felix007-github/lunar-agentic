# Documents

Documents 是 [Lunar API](../../../README.md) 同一业务进程内的文档持久化模块，负责 PDF/HTML 文件、审阅案例、保存后的 HTML 与文档聊天记录。它与 Studio、Search、Citations 共用生产入口和端口，不单独部署；路由由统一 `lunar_api/api/` 注册，`module.resources()` 创建存储。`app.py` 仅作为隔离测试工厂，必须显式传入测试文件目录和 PostgreSQL 数据库。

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

所有文件、案例、聊天接口（包括下载）都经过生产根应用认证。业务请求被分派到当前用户的 Documents Store，客户端提供文件或案例 ID 不会改变存储选择；其他用户的资源在当前工作区查询不到，管理员也没有跨用户读取权。公开认证接口、会话撤销和权限复验规则见 [Auth](../auth/README.md)。

正式运行必须配置 `DATABASE_URL`。文件元数据、审阅案例和文档聊天写入 PostgreSQL 的 `<用户存储前缀>_documents` schema；首个账号沿用 `DATABASE_SCHEMA_PREFIX`，默认为 `lunar_documents`，后续用户的前缀由服务端分配。Store 每次操作从该用户的连接池借用连接，完成提交或回滚后归还。生产、维护和数据库测试均使用同一 PostgreSQL 实现，不再提供文件数据库分支。

PDF/HTML 内容按用户级 `lunar_api.config.Settings` 的 documents 路径保存。首个账号沿用仓库根 `data/documents/files/<sha256>`，后续用户为 `data/users/<32 位十六进制用户 ID>/documents/files/<sha256>`；数据库记录绑定相应文件根。内容哈希去重和引用清理都限定在用户工作区，相同内容不代表跨用户共享物理文件。更新 HTML 或删除案例后，只清理该用户不再被其他案例引用且没有有效待配对租约的内容。新上传文件的租约为 24 小时，重复上传会续期；显式清理工具默认只预览。迁移保留原工作区 ID、聊天 sequence 和内容文件位置。

允许 `.pdf`、`.html`、`.htm`。不支持的扩展名进入上传结果的 `skipped`；HTML 上传与保存移除 script/style 和审阅导航 UI，未闭合的相关标签会使该文件进入 `skipped` 或使保存返回 400，不会把整个上传批次都视为失败。文件与案例引用关系校验继续保留。案例列表默认每页 10 条，最多 100 条；删除案例同时级联删除其文档聊天，不自动删除 Studio 的运行日志。

## 聊天与编辑边界

每个案例有一组按 sequence 排序的聊天消息。稳定 ID 重复保存只更新正文、状态与 metadata，不改变原 sequence/创建时间；分页默认 100 条、最多 200 条，可用 before 读取更早记录。

状态包括 complete、error、stopped、pending、accepted、rejected、obsolete。文档聊天由客户端先通过 Studio 的轮次接口创建 pending 用户消息，再关联轮次发起模型请求，随后保存最终回复、提案说明或失败/停止状态；未关联轮次的独立 AI 请求不自动写入本模块，SSE 预览片段也不作为完整回复落库。消息写入接口允许正文最多 200000 字符、序列化 metadata 最多 100000 字符；用于模型上下文的有界历史由 Studio 另外构建。Studio 通过本地异步 ChatStore 访问本模块；该适配器在线程中运行同步存储，取消时等待已开始操作退出后释放轮次锁。

接受 AI 提案表示编辑器已应用修改，不是保存 HTML。用户保存操作才调用 HTML 写入接口；历史消息和 Run 不具有再次执行编辑操作的权限。

本模块管理文档文件、案例和文档聊天。Studio 管理模型运行记录，Search 与 Citations 分别管理法律会话和上传 HTML 标注副本。

## 验证

从仓库根目录执行：

```powershell
uv run scripts/postgres.py test
```

使用隔离的 PostgreSQL 测试库及随机命名空间覆盖文件、案例、历史幂等、失效状态与清理租约；用户隔离回归另验证跨账号读改删、下载、同内容文件及用户文件回收。配置及已有数据路径选择见 [Lunar API](../../../README.md#配置与数据)，通用编辑器仍在独立 web-components 仓库维护。

清理孤立内容可运行 `uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files`。不传用户参数时只处理首个账号对应的原工作区；其他用户需加 `--user-id '0123456789abcdef0123456789abcdef'`，并将示例替换为账号列表中的实际 ID。命令只读既有全局账号记录以解析该用户的 PostgreSQL 前缀和文件根，不接受任意 schema；不存在的账号、未初始化的业务元数据或文件根不匹配时拒绝执行，不会创建空业务库。

默认只预览，确认结果后添加 `--apply` 才会删除选中用户过期且无引用的文件。`--data-dir` 只能与该账号的配置目录一致，不能用其他用户的目录配当前元数据；备份不会参与清理。它是可信服务端终端中的维护命令，不是独立服务或开放 HTTP 接口。PostgreSQL 初始化与备份规则见 [API 说明](../../../README.md#初始化与备份)。
