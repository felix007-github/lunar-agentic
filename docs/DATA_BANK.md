# Data Bank 资料库

Data Bank 是所有登录用户共享的资料管理入口，页面保留 `/files-center`，导航和页面名称由 Workstation 改为 Data Bank。它汇总各归属工作区的文档和导入的检索资料，业务接口和持久化继续由 Lunar API 管理，AI 问答通过内部接口交给 Lunar AI。

## 收纳范围

| 来源 | 内容与存储 | 页面行为 |
| --- | --- | --- |
| 文件 | Documents 的 PDF 和 HTML 与持久入库引用 | PDF 和 HTML 各有一条记录，可分别查看和下载 |
| 检索资料 | 既有的非演示文本快照，保存在归属用户的 Documents schema | 按归属用户和来源 ID 分别显示，可检索并在人工审核页查看来源信息 |

对话上传的 HTML、聊天消息、Agent Run 和备份由所属模块按用户私有管理。资料共享不开放原文档聊天或运行历史。

## 共享访问与管理权限

所有登录用户均可浏览、人工审核和下载共享资料。新增上传及同步仍写入操作者自己的命名空间，再出现在共享列表中；历史文件、名称、分类、上传者快照和入库来源保留原处，不搬迁或复制。不同归属用户下相同内容哈希或来源 ID 的资料仍是独立条目，不跨用户合并。资料所有者账号停用后，已有共享资料仍可读取。

重命名和删除资料仅允许资料归属用户或当前管理员操作。其他用户调用这些管理接口返回 403。后端依据工作区映射和请求的当前认证身份校验权限，前端根据 `canRename` 和 `canDelete` 显示可用操作。

文档权限分为「只读」（`read`）和「可编辑」（`edit`）。普通用户默认只读，管理员可在 Users 调整普通用户的文档权限。管理员和拥有 `edit` 权限的用户可以修改自己及他人的共享 HTML，保存的正文写回资料所属工作区。资料归属用户也需要编辑权限才能修改正文。`canEdit` 表示当前账号有权编辑该 HTML，Human Loop 在取得编辑锁后启用编辑、保存和 AI 助手。

`canOpenPrivateWorkspace` 仅对归属用户的 HTML 资料开放。文档的私有聊天和 Run 仍由所属用户访问。其他用户在共享编辑页使用助手时，模型请求和运行记录归入操作者自己的工作区。

已导入的检索资料按原来源 ID 分条显示，可离线查看。`item.sources` 保留既有的来源编号、标题、地区、年份、主题和合成资料标识。搜索可以匹配来源的编号、标题、地区和年份。

## 上传与导入

PDF 和 HTML 独立入库。同一批上传多种格式时，各文件分别显示并按原格式下载。

点击 PDF 资料行的「预览」会在新标签页直接使用浏览器的 PDF 阅读器。点击「编辑文档」或「人工审核」会在新标签页打开 `/human-loop/:id`，链接使用资料 ID。HTML 入库时即有稳定的资料 ID。检索资料和账号无权修改的 HTML 使用同一路径只读查看。

可以从「ID」「资料名称」「文档类型」和「入库来源」表头组合筛选。ID 列单行显示 12 位资料 ID，悬停或聚焦时也可查看。输入资料 ID 后点击「筛选」即可精确匹配。文档类型和入库来源均可多选，包含「未分类」和「来源未记录」。点击「筛选」后，每个表头内匹配任一勾选项，再与其他表头的条件组合。清除勾选后点击「筛选」，即可取消该表头的条件。

表格高度随页面可用空间调整。资料行超过可用高度时在表格内部滚动，表头和分页控件保持可见。

上传时必须选择文档业务类型，同一批文件共用所选类型。列表的 File Type 列显示 PDF、HTML 等文件格式，Document Type 列显示业务分类，Uploader 列显示上传者。支持的业务类型如下：

| `document_type` | 文档类型 |
| --- | --- |
| `law` | 法律法规 |
| `case` | 判例文书 |
| `contract` | 合同协议 |
| `report` | 研究报告 |
| `business` | 业务文档 |
| `other` | 其他 |

上传者由后端从当前认证会话取得，客户端不能指定上传身份。历史资料没有已知上传者时显示“原始文档”，未记录业务类型时显示“未分类”；不按当前登录用户补填历史上传者，也不根据文件名或内容推断历史类型。

PDF 读取 `library_files` 中的上传者和业务类型。HTML 读取逻辑文档自身的元数据。上传者名称使用上传时保存的身份快照。多个 HTML 资料可以复用同一个正文文件，各自拥有资料名称、业务类型和保存版本。

重复上传命中同一份资料时，继续使用它的资料 ID 和入库元数据。保存 HTML 后，资料沿用自身的上传和分类信息。既有检索快照保留在所属用户的业务存储中。执行 AI 问答时，API 只发送已经授权的文本快照。

「同步已有资料」为当前用户的已有 Documents 文件建立持久入库引用。同步新纳入的 HTML 会建立对应的逻辑资料，入库来源标记为「已有文档同步」。

列表中的「Index Status」按当前资料版本显示排队中、构建中、已就绪或失败。已发布的历史资料首次查看状态时会补登记后台索引任务。资料缺少可索引正文时显示单独的提示，未同步的资料可通过「同步已有资料」入库。资料所有者或管理员可以重试失败的任务。候选索引构建中时，Assistant 会区分整轮使用词法和部分资料使用词法的提示。混查时，已就绪资料仍参与向量召回，尚在构建的资料使用词法检索。

## 入库来源

后端在资料首次入库时写入 `intake_source`，列表和资料详情通过 `intakeSource` 返回。

| 显示 | 接口值 | 写入时机 |
| --- | --- | --- |
| 手动上传 | `manual_upload` | 在 Data Bank 上传并新建文件入库引用 |
| 已有文档同步 | `existing_sync` | 点击「同步已有资料」并首次为现有文档建立入库引用 |
| 检索导入 | `search_import` | 既有检索来源快照的历史记录 |
| 来源未记录 | `null` | 历史数据或其他流程未保存入库渠道 |

同步保留已记录的入库渠道。编辑保存时，新建的文件引用继承该资料的入库元数据。

## 资料重命名

列表操作栏的 PDF 入口显示「预览」，审阅入口按权限显示「编辑文档」或「人工审核」。「更多操作」菜单提供下载入口，并按当前账号的权限显示重命名及删除操作。新名称去除首尾空白后须为 1—180 个字符，且须排除控制字符和路径分隔符。

资料归属用户或当前管理员可以修改资料的逻辑名称。多个 HTML 资料复用正文文件时，各资料名称独立。刷新与「资料名称」筛选使用新名称，下载按实际文件格式附上扩展名。

PDF 和 HTML 分别读取对应资料的逻辑名称，未命名时使用原文件名。检索资料优先使用本地名称，`sources` 保留上游信息。

## 保留与删除

Data Bank 上传会建立 Documents 的 `library_files` 持久引用，临时文件清理时会检查该引用。通过 `/api/files` 上传的临时文件使用 24 小时租约。

HTML 保存后继续使用同一个资料 ID，下载使用最新正文。替换后没有其他引用的旧 HTML 会被回收。其他 HTML 资料的正文引用和有效上传租约继续保护对应文件。

历史审阅记录逐条迁移为 HTML 资料，保存版本、旧链接和私有聊天继续指向各自的资料。即使多份历史记录共用同一个正文文件，每份资料仍独立。PDF 沿用独立的资料 ID。

从 HTML 资料行选择「删除资料」时，对应的文档聊天和编辑锁一并删除。其他 HTML 资料仍在使用的正文和独立的 PDF 保留。

删除检索资料只影响目标归属工作区内指定来源 ID 的快照。

## 编辑锁与保存冲突

同一份 HTML 资料的共享入口和私有入口共用一个编辑锁和一个保存版本。Human Loop 为每个页面生成独立的 `lease_id`，用当前账号和令牌申请 45 秒编辑锁。同一账号的其他标签页也须等锁释放或过期才能编辑，等待期间可只读查看。

持锁页面通过 `/edit-lease/hold` 打开 SSE 连接。服务端立即校验会话、文档编辑权限和锁，校验通过后续期，之后每 10 秒重复检查和续期。连接断开后停止该连接的续期，离开页面时客户端尝试释放锁。其他页面订阅 `/edit-lease/events`，在锁获取、释放或过期时重新查询状态。协议细节见 [Documents](../services/lunar-api/docs/documents.md#聊天与编辑边界)。

Human Loop 保存时提交页面的 `lease_id`，并将读取正文时取得的 `item.htmlVersion`（私有入口返回 `html_version`）作为 `expected_version`。保存接口先校验账号的编辑权限，再在同一写事务中校验锁和版本。无编辑权限返回 403，锁不匹配或令牌失效返回 423，版本不一致返回 409。有效锁存在时，保存请求的账号和令牌都必须匹配。没有有效锁时，HTTP API 允许省略 `lease_id` 或传 `null`，仍需有编辑权限且版本一致。

每次成功保存均生成新的 `htmlVersion`，即使正文相同。此版本仅标识当前保存状态，独立于文件哈希和编辑器内存中的 SourceVersion。锁或版本冲突在写文件和更新入库引用前终止。编辑页保留未保存提示和按账号隔离的本机草稿。版本冲突时可下载当前修改，再加载最新正文对照合并。

## 接口与实现

资料行的「问这份资料」打开 Assistant，并在输入框中显示当前选中的一份资料。资料范围随会话保存，从历史会话重新打开时会恢复。点击移除会清除该会话的范围，重新打开后也可以继续普通问答。追问可参考同一份资料的近期对话来理解指代，回答和引文仍以当前版本正文为准。

Assistant 可以直接检索已入库 PDF 的正文，无需先选定文件。资料列表、全库问答、合同查询和指定资料追问均可引用 PDF。点击正文引用会打开原始 PDF 的对应页。仅命中资料名或文件名时，链接打开原件，不指定页码。

PDF 需要有可提取的文字层。每份文件最多 12 MiB、200 页、120,000 个提取字符。纯图片、加密或超过提取上限的 PDF 仍可按名称查找，指定该资料提问时会提示没有可读取的正文。混合文档中无文字层的页面不参与正文匹配。

通用资料问答使用 API 授权的统一正文索引，由 Lunar AI 进行可追溯分块、BM25 和可选向量混合检索。生命周期、配置与评测见 [Data Bank RAG](DATA_BANK_RAG.md)。

HTTP 路由位于 [`api/library/routes.py`](../services/lunar-api/src/lunar_api/api/library/routes.py)。[`services/library/service.py`](../services/lunar-api/src/lunar_api/services/library/service.py) 管理所属工作区的条目和入库，[`services/library/shared.py`](../services/lunar-api/src/lunar_api/services/library/shared.py) 负责共享聚合及权限校验，[`repositories/library/ids.py`](../services/lunar-api/src/lunar_api/repositories/library/ids.py) 管理公开资料 ID，[`repositories/library/contract_index.py`](../services/lunar-api/src/lunar_api/repositories/library/contract_index.py) 检索合同正文。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/library` | 逐份返回 PDF、HTML 和非演示检索资料，支持分页、分类计数及 `id`、`title`、`uploader_name`、`uploader`、`document_type`、`intake_source`、`q`、`source=all/file/reference` 筛选。`uploader_name` 精确匹配上传者显示名称，`uploader` 支持不区分大小写的部分匹配。`uploaderNames` 是所有可见资料的去重显示名称，不随筛选或分页改变。完整 `id` 按归属用户和主键定位，此时分类计数只覆盖该 ID，且响应省略 `uploaderNames`。`uploader_name`、`document_type` 和 `intake_source` 可重复传入，各自匹配任一值。例如 `intake_source=manual_upload&intake_source=unrecorded` 匹配手动上传及来源未记录的资料 |
| `POST /api/library/files` | multipart 上传 PDF 和 HTML，每个文件独立入库，`files` 和 `document_type` 必填 |
| `POST /api/library/import` | 同步当前用户已有的 Documents 文件，重复调用可安全重试 |
| `POST /api/library/index-status` | 传入最多 100 个公开资料 ID 的 `itemIds`，返回 `statuses` 映射。未知或已删除的 ID 省略 |
| `POST /api/library/items/{id}/index-retry` | 资料归属用户或管理员可重试当前版本的失败任务，返回 `202`。状态已变化时返回 `409` |
| `GET /api/library/items/{id}` | 返回该资料的 `item` 与 `content`。HTML 和检索文本返回正文，PDF 的 `content` 为 `null`。HTML 的 `content` 与 `item.htmlVersion` 来自同一保存快照 |
| `POST /api/library/items/{id}/edit-lease` | 提交 `lease_id`，申请或续期 HTML 资料的锁。`acquire: false` 查询状态，允许只读用户调用。返回 `acquired`、`editor` 和当前 `version` |
| `POST /api/library/items/{id}/edit-lease/hold` | 提交 `lease_id`，通过 SSE 续期已有的锁 |
| `GET /api/library/items/{id}/edit-lease/events` | 通过 SSE 订阅编辑锁状态变化 |
| `POST /api/library/items/{id}/edit-lease/release` | 用当前账号和 `lease_id` 释放匹配的锁，返回 204 |
| `PUT /api/library/items/{id}/html` | 提交 `html`、`expected_version` 和可选的 `lease_id`，更新 HTML 资料的正文。返回更新的 `item` 和净化后的 `content`。锁校验规则见[编辑锁与保存冲突](#编辑锁与保存冲突) |
| `PATCH /api/library/items/{id}` | JSON `{ "title": "新资料名称" }`，归属用户或当前管理员重命名资料，返回 `{ "item": ... }` |
| `GET /api/library/items/{id}/download` | 下载该资料 ID 对应的文件或检索正文 |
| `DELETE /api/library/items/{id}` | 归属用户或当前管理员删除指定资料。删除 HTML 会一并删除对应的文档聊天和编辑锁 |

共享条目使用 12 位小写十六进制资料 ID。全局 `library_item_ids` 表记录资料 ID、归属账号和本地资料标识。精确筛选先查此映射，再按归属工作区内的主键读取。

每条列表记录的 `fileType` 是对应文件的 MIME 类型。资料详情仅向所有者返回进入私有工作区所用的 `htmlDocumentId`，地址栏使用公开资料 ID。检索资料保留上游 `sourceId` 用于来源展示。写请求由服务端按操作校验权限，并遵守平台的认证与 Origin 规则。

条目字段 `uploaderName` 为上传者显示文本，无法确认历史身份时返回“原始文档”；`documentType` 为上述枚举值，历史未分类返回 `null`。上传请求使用 snake_case 的 `document_type`，响应字段使用 camelCase 的 `documentType`。缺少必填类型或类型不在枚举内时拒绝上传，不将未知值自动归为“其他”。

`lastModifiedAt` 是最近一次实际修改的时间，`lastModifiedBy` 是操作账号的用户名。上传、修改名称和保存已变更的 HTML 会记录相应操作。旧资料和无法确认修改者的记录返回 `lastModifiedBy: null`。列表按 `lastModifiedAt` 降序排列，缺少该时间时使用 `updatedAt`。

共享目录从认证注册表确定归属用户的存储前缀与文件根，文件引用、检索快照及元数据保留在各自的 Documents schema。普通列表在同一次 PostgreSQL 查询中跨工作区筛选、排序、分页和统计，只将当前页条目和统计结果传回 API。`total` 是筛选后的条目数，来源计数与上传者选项覆盖筛选前的可见条目，翻到空页时也会返回这些统计。检索和后台索引仍使用按写入生成号失效的资料元数据缓存。

同步响应返回 `files`、`references`、`skippedSynthetic` 和 `warnings`。`files` 为新建立的文件引用数，兼容字段 `references` 和 `skippedSynthetic` 均返回 0。

Assistant 可以按对方公司名称查询「合同协议」类型的共享资料。我方名称由 `DATA_BANK_COMPANY_NAME` 配置，默认是 `lunar科技公司`。首次合同查询会初始化 PostgreSQL `pg_trgm` 和 GIN 正文索引。后续查询按当前 HTML 或 PDF 版本增量更新并移除已删除的资料。完整名称包含 `.pdf`、`.htm` 或 `.html` 时，按指定扩展名定位资料。

Assistant 根据双方名称匹配有可读正文的 HTML 和 PDF 合同。匹配多份时，先返回匹配总数，按最近修改时间列出前 20 份的名称和公开资料 ID。选定一份后才读取正文回答。可以直接用 12 位资料 ID 或完整合同名称指定任意一份，包括未展示的合同，例如「资料 ID abcdef123456 的保密期限是什么」或「《技术服务协议》的终止条件是什么」。重名时请用 ID 区分，无效指定不会回退到另一份合同。

公司全称、简称和曾用名通过 API 配置中的 `DATA_BANK_COMPANY_ALIASES` 显式对应。JSON 的键是标准名称，值是别名数组；默认 `{}`，不自动猜测、合并相似公司。标准名称和别名均可用于查询，双方名称各自展开后匹配；重名冲突或无效配置会拒绝启动。配置示例：

```dotenv
DATA_BANK_COMPANY_NAME=lunar科技公司
DATA_BANK_COMPANY_ALIASES={"lunar科技公司":["月环科技"],"北辰信息技术有限公司":["北辰科技","原北辰软件有限公司"]}
```

选定合同后，按本轮问题的关键词、条款同义词和章节相关性选择原文片段，覆盖保密、违约、交付、解除、付款等主题。长段落按窗口检索。正文上下文总预算为 28,000 字符，单片段最多 2,000 字符，另外保留有界的主体及签署依据。合同摘要使用跨章节的代表片段。所有引用保留原文和定位信息。按公司查询时，需用原文核对双方的签约主体关系。点击回答中的引用编号会在新标签页打开 Human Loop，定位并高亮对应原文。签署日期依据签署表述提取，编制日期和其他业务日期单独处理。

## 验证

后端完整回归从仓库根目录运行 `uv run scripts/postgres.py test`，使用独立 PostgreSQL 测试库。资料库回归覆盖短 ID 持久化与精确筛选、共享浏览下载、归属用户与管理员管理权限、全局筛选分页、跨用户同内容独立条目、私有聊天边界、PDF 和 HTML 独立入库、历史文件和审阅记录迁移、上传元数据、重命名、现有文档同步及文件保留。前端验证入口见[前端开发](development/frontend.md)，数据归属与认证见 [Auth](../services/lunar-api/docs/auth.md)，模块关系见[架构说明](ARCHITECTURE.md)。

从仓库根目录运行 `pnpm --dir frontend test:browser data-bank` 验证资料库的审核入口、操作权限、HTML／文本安全渲染、PDF 按需打开、实际下载内容、来源信息、分开上传和展示、同步与删除操作。该浏览器用例使用受控接口与隔离账号。PostgreSQL、共享授权和其他模块的用户隔离由后端测试覆盖。

跨账号和多标签页的编辑锁、续期及权限撤销由 `pnpm --dir frontend test:browser studio-edit-lease` 和后端认证边界测试验证。
