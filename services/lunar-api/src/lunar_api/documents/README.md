# Documents

Documents 是 [Lunar API](../../../README.md) 同一业务进程内的文档持久化模块，负责 PDF/HTML 文件、审阅案例、保存后的 HTML 与文档聊天记录。它与 Studio、Search、Citations 共用生产入口和端口，不单独部署；路由由统一 `lunar_api/api/` 注册，`module.resources()` 创建存储。`app.py` 仅作为隔离测试工厂，必须显式传入测试文件目录和 PostgreSQL 数据库。

## API 与存储

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/api/files` | 批量上传 PDF/HTML |
| GET / POST | `/api/library`、`/api/library/files`、`/api/library/import` | Data Bank 统一目录、持久文件上传及现有资料导入 |
| PATCH | `/api/library/items/{id}` | 归属用户或当前管理员修改共享资料逻辑名称，保留原文件及业务元数据 |
| GET | `/api/files/{id}/download` | 下载存储内容 |
| GET / POST | `/api/review-cases` | 列表与创建 PDF/HTML 配对 |
| GET / DELETE | `/api/review-cases/{id}` | 读取或删除案例 |
| PUT | `/api/review-cases/{id}/html` | 保存 HTML |
| GET | `/api/review-cases/{id}/chat-messages` | 分页聊天记录 |
| GET / PUT | `/api/review-cases/{id}/chat-messages/{message_id}` | 稳定 ID 读取与更新消息 |

所有文件、案例、聊天接口（包括下载）都经过生产根应用认证。原 `/api/files`、`/api/review-cases` 和文档聊天接口仍分派到当前用户的 Documents Store，他人资源返回 404，管理员也不获得他人的私有聊天或编辑工作区读取权。Data Bank 的 `/api/library` 另行提供所有登录用户可读、可下载的共享资料入口，管理操作限资料归属用户或当前管理员，并保留引用约束。公开认证接口、会话撤销和权限复验规则见 [Auth](../auth/README.md)。

正式运行必须配置 `DATABASE_URL`。文件元数据、审阅案例和文档聊天写入 PostgreSQL 的 `<用户存储前缀>_documents` schema；首个账号沿用 `DATABASE_SCHEMA_PREFIX`，默认为 `lunar_documents`，后续用户的前缀由服务端分配。Store 每次操作从该用户的连接池借用连接，完成提交或回滚后归还。生产、维护和数据库测试均使用同一 PostgreSQL 实现，不再提供文件数据库分支。

PDF/HTML 内容按用户级 `lunar_api.config.Settings` 的 documents 路径保存。首个账号沿用仓库根 `data/documents/files/<sha256>`，后续用户为 `data/users/<32 位十六进制用户 ID>/documents/files/<sha256>`；数据库记录绑定相应文件根。内容哈希去重和引用清理都限定在用户工作区，相同内容不代表跨用户共享物理文件。更新 HTML 或删除案例后，只清理该用户不再被其他案例引用且没有有效待配对租约的内容。新上传文件的租约为 24 小时，重复上传会续期；显式清理工具默认只预览。迁移保留原工作区 ID、聊天 sequence 和内容文件位置。

允许 `.pdf`、`.html`、`.htm`。不支持的扩展名进入上传结果的 `skipped`；HTML 上传与保存移除 script/style 和审阅导航 UI，未闭合的相关标签会使该文件进入 `skipped` 或使保存返回 400，不会把整个上传批次都视为失败。文件与案例引用关系校验继续保留。案例列表默认每页 10 条，最多 100 条；删除案例同时级联删除其文档聊天，不自动删除 Studio 的运行日志。

## 聊天与编辑边界

每个案例有一组按 sequence 排序的聊天消息。稳定 ID 重复保存只更新正文、状态与 metadata，不改变原 sequence/创建时间；分页默认 100 条、最多 200 条，可用 before 读取更早记录。

状态包括 complete、error、stopped、pending、accepted、rejected、obsolete。文档聊天由客户端先通过 Studio 的轮次接口创建 pending 用户消息，再关联轮次发起模型请求，随后保存最终回复、提案说明或失败/停止状态；未关联轮次的独立 AI 请求不自动写入本模块，SSE 预览片段也不作为完整回复落库。消息写入接口允许正文最多 200000 字符、序列化 metadata 最多 100000 字符；用于模型上下文的有界历史由 Studio 另外构建。Studio 通过本地异步 ChatStore 访问本模块；该适配器在线程中运行同步存储，取消时等待已开始操作退出后释放轮次锁。

接受 AI 提案表示编辑器已应用修改，不是保存 HTML。用户保存操作才调用 HTML 写入接口；历史消息和 Run 不具有再次执行编辑操作的权限。

本模块管理文档文件、案例和文档聊天。Studio 管理模型运行记录，Search 与 Citations 分别管理法律会话和上传 HTML 标注副本。

Data Bank 共享目录聚合各用户的 `LibraryService`，Documents 仍在原归属 schema 保存 `library_files` 持久文件引用和 `library_references` 检索快照，不复制文件或迁移上传元数据。新增上传仍保存到操作者工作区。资料库上传无需配对；恰好一份 PDF 与一份 HTML 仍可建立审阅案例，并按一组显示。资料所有者和管理员可在同一 Human Loop 编辑独立 HTML 或配对案例中的 HTML。管理员的修改写回资料所属工作区，私有聊天仅由所属用户访问。非演示检索来源按归属用户和来源 ID 分别管理；原演示快照已删除，对应 ID 返回 404，Tools 生产默认目录为空。对话附件与 Citations 结果仍留在原会话。清理临时文件、保存 HTML 和删除案例时均保护已入库资料；编辑后的新哈希继承持久引用，原已入库版本保留。资料库删除审阅组时保留两份源文件，解除分组后分别显示。完整行为见 [Data Bank](../../../../../docs/DATA_BANK.md)。

Data Bank 的 `POST /api/library/files` 使用 multipart `files` 与必填的 `document_type`，后者仅接受 `law`、`case`、`contract`、`report`、`business`、`other`，同批及配对文件共用所选业务类型。后端从认证会话取得上传身份，不信任客户端指定的上传者；条目返回 `uploaderName` 和 `documentType`。历史未记录身份的资料显示“原始文档”，未记录类型返回 `null` 并显示“未分类”，不推断或伪造历史元数据。旧 `/api/files` 临时上传接口保持原有约定。

资料重命名通过 JSON `{ "title": "新资料名称" }` 提交，返回更新后的 `{ "item": ... }`。名称去除首尾空白后须为 1—180 个字符，禁止控制字符和路径分隔符。同文件关联的多个案例名称独立，重复上传及导入保留用户命名。仍关联案例的文件别名直接改名返回 409，应通过资料组操作。下载名称随逻辑名称更新，并保留正确格式扩展名。共享条目及组内文件使用 12 位资料 ID，管理权限按服务端记录的实际归属校验，普通用户写他人条目返回 403。删除共享审阅组使用该组的资料 ID。完整规则见[资料重命名](../../../../../docs/DATA_BANK.md#资料重命名)。

## 验证

从仓库根目录执行：

```powershell
uv run scripts/postgres.py test
```

使用隔离的 PostgreSQL 测试库及随机命名空间覆盖文件、案例、历史幂等、失效状态与清理租约；用户隔离回归另验证跨账号读改删、下载、同内容文件及用户文件回收。配置及已有数据路径选择见 [Lunar API](../../../README.md#配置与数据)，通用编辑器仍在独立 web-components 仓库维护。

清理孤立内容可运行 `uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files`。不传用户参数时只处理首个账号对应的原工作区；其他用户需加 `--user-id '0123456789abcdef0123456789abcdef'`，并将示例替换为账号列表中的实际 ID。命令只读既有全局账号记录以解析该用户的 PostgreSQL 前缀和文件根，不接受任意 schema；不存在的账号、未初始化的业务元数据或文件根不匹配时拒绝执行，不会创建空业务库。

默认只预览，确认结果后添加 `--apply` 才会删除选中用户过期且无引用的文件。`--data-dir` 只能与该账号的配置目录一致，不能用其他用户的目录配当前元数据；备份不会参与清理。它是可信服务端终端中的维护命令，不是独立服务或开放 HTTP 接口。PostgreSQL 初始化与备份规则见 [API 说明](../../../README.md#初始化与备份)。
