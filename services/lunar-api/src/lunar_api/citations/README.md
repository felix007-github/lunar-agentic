# HTML 引用标注

Citations 是 [Lunar API](../../../README.md) 同一业务进程内的 HTML 引用标注模块，与 Documents、Studio、Search 共用生产入口和端口，不单独部署。法律对话输入框提供“上传 HTML”；选择文件后自动识别并生成标注结果，无需人工确认，聊天中显示文件卡片、简短结果和查看、下载入口。刷新和切换会话只读取已保存结果。

前端入口为 `/search`，模型复用搜索角色的 `SEARCH_AI_*` 配置，通过无端口的 `lunar_gateway` 共享库访问。独立 MCP Tools 提供的资料检索能力由 Search 调用，引用识别本身不调用 Tools。

全部 Citations API 均需登录，包括文档列表、预览、分析和 HTML 导出。生产根应用按认证用户分派引用服务与仓储；文档 ID 和会话 ID 不能切换用户，其他用户的资源按当前工作区查询并返回 404，管理员也没有跨用户业务读取权。认证及会话撤销规则见 [Auth](../auth/README.md)。

模型调用与所有用户的 Search/Citations 共享 `SEARCH_MODEL_CONCURRENCY` 容量，默认并发为 2。同步数据库读写和 HTML 解析从异步链路卸载到线程。上传并关联会话、从文件建立会话、删除会话后的附件解除关联，由应用层 `ConversationService` 在同一个连接和事务内跨当前用户的 Search/Citations schema 处理。文件内容在删除对话后保留。

所属用户的业务应用创建并注入跨模块协调器。`reader.py` 的 `CitationDocumentReader` 向附件问答提供只读文本接口：在模块内部检查会话归属、读取当前版本、提取包含已有引用的正文，再返回不可变文本块。Search 无需了解引用仓储或解析器，读取实现指纹参与其执行版本校验。

## 流程

1. 上传 UTF-8 `.html` / `.htm`，无需配对 PDF。
2. 解析正文并记录文本到 HTML 源位置的映射；现有 citation 标记不重复识别。
3. 页面在上传成功后单独发起分析请求；失败后可手动重试，长正文分段处理。模型只能返回原文中逐字存在的引用候选。
4. 所有候选通过原文位置验证后，直接接受并一次性保存为标注结果，无需人工确认；失败时不发布部分标注。
5. 聊天中直接查看与下载标注 HTML，保留正文、内联格式与原有标记。

上述自动衔接由前端编排：`POST /api/citations/documents` 只保存文件和会话消息，返回 `analysisStatus=not_started`，不调用模型；客户端再提交 `POST /api/citations/documents/{id}/analyze`，请求体为当前 `{"revision": n}`。API 上传不要求模型或 Tools 在线；分析要求已配置模型，但不依赖 Tools。正在分析、已经完成或 revision 过期的分析请求返回 409，已完成文档不会被重复调用模型。

单文件上限为 2 MiB（2097152 字节），正文最多 120000 字符、6000 个文本块；分析最多 24 个批次、1000 个累计候选，超限需拆分。每个用户引用库内最多保存 200 份文档，包括已解除会话关联的文件；当前没有删除标注文档的公开 API。每个用户的服务最多 2 个分析任务进入实际批次处理，其余等待容量；等待中的任务也可能已显示 running，模型调用仍受全平台与 Search 共享的容量限制。

候选定位跨越 `<em>` 等行内标签时，使用相同 `data-citation-id` 的多个片段，
不破坏原标签的嵌套关系。自动标注使用现有编辑器可识别的格式：

```html
<span data-type="citation" data-citation-id="…"
      data-anno='{"citationId":"…","kind":"case","unverified":true}'>原文引用</span>
```

自动标注只处理原文中已有的引用范围，不代表核验了判例真实性、法条效力或外部 LNI。

## 持久化和边界

统一配置来自 `lunar_api.config.Settings`。正式 API 必须配置 PostgreSQL `DATABASE_URL`，本模块在 `<用户存储前缀>_citations` schema 保存上传文档的 HTML、所属会话、识别要求、候选、标注状态、版本与识别进度。首个账号沿用 `DATABASE_SCHEMA_PREFIX`，默认为 `lunar_citations`；后续用户前缀由服务端分配，配置缺失或连接失败均不会回退旧库。引用存储归本模块所有，文件消息与结果摘要归同一用户的 Search 会话所有。
本模块的 HTML 和标注结果均保存在 PostgreSQL，不再使用本地数据库文件；旧数据快照仅保存在备份目录。跨模块 PG 修改共享事务连接与写锁域，不需要拆成独立数据库或服务。
只同步本次上传所属会话的文件消息，不修改文件中心已有文档和文档聊天。删除法律会话只解除关联并保留标注文档，后续可通过文件会话接口重新关联。读取、定位、导出均不调用模型。
识别失败不提交部分候选；重启后各用户业务应用首次初始化时，将该用户的未完成任务标记中断，手动重试，不自动调用模型。

引用标注的执行过程可通过[执行日志](../../../../../docs/development/services.md#执行日志)按 `documentId` 或 `conversationId` 查询。

上传会移除脚本、事件处理器与活动嵌入，保留内嵌样式、静态 SVG/MathML 和普通文本。
右侧预览复用 Human Loop 的只读富文本编辑器，加载允许的文档结构与引用标记。预览会过滤脚本、文档样式和外部资源。聊天卡片提供标注 HTML 下载，文件保留原有版式与 CSP。
当前按单 API 实例运行；PostgreSQL 不会将会话锁、模型容量或后台任务自动变成分布式资源。退出登录或停用账号会阻止后续认证请求，但不表示已开始的分析任务全部取消。HTTPS Cookie、Origin 与容量限制遵循 [Auth 说明](../auth/README.md)，数据库初始化与备份见 [API 说明](../../../README.md#初始化与备份)。

| API | 用途 |
| --- | --- |
| `GET /api/citations/documents` | 文档列表与模型配置状态 |
| `POST /api/citations/documents` | multipart 单 HTML 上传；`conversationId` 绑定会话，`instruction` 为可选识别要求 |
| `POST /api/citations/documents/{id}/conversation` | 将旧文件幂等关联到法律会话，复用已有标注结果 |
| `GET /api/citations/documents/{id}` | 标注结果、进度、状态与预览 |
| `POST /api/citations/documents/{id}/analyze` | 按当前 revision 显式发起识别 |
| `GET /api/citations/documents/{id}/export` | 下载自动生成的标注 HTML |

## 验证

从仓库根目录执行：

```powershell
uv run scripts/postgres.py test
pnpm --dir frontend test:browser citations
```

浏览器验证使用独立 PostgreSQL 命名空间、真实认证 API 和受控模型，覆盖注册、登录、退出、跨用户文件与会话隔离，以及上传、自动生成、原文定位、导出、重启恢复及移动端，不请求真实模型。启动与配置见 [Lunar API](../../../README.md)。

旧版已完成文档会在启动时将待确认候选转为可下载标注；已有排除项保留，不重新调用模型或改写原文。结果中的 `unverified` 表示尚未核验引用的真实性或法律效力。
