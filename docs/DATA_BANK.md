# Data Bank 资料库

Data Bank 是所有登录用户共享的资料管理入口，页面保留 `/files-center`，导航和页面名称由 Workstation 改为 Data Bank。它汇总各归属工作区的文档和导入的检索资料，业务接口和持久化继续由 Lunar API 管理，AI 问答通过内部接口交给 Lunar AI。

## 收纳范围

| 来源 | 内容与存储 | 页面行为 |
| --- | --- | --- |
| 文件 | Documents 的 PDF/HTML 与持久入库引用 | 人工审核、下载。同一审阅案例的 PDF 与 HTML 合为一条 |
| 检索资料 | 既有的非演示文本快照，保存在归属用户的 Documents schema | 按归属用户和来源 ID 分别显示，可检索并在人工审核页查看来源信息 |

对话上传的 HTML、聊天消息、Agent Run 和备份由所属模块按用户私有管理。资料共享不开放原文档聊天或运行历史。

## 共享访问与管理权限

所有登录用户均可浏览、人工审核和下载共享资料。新增上传及同步仍写入操作者自己的命名空间，再出现在共享列表中；历史文件、名称、分类、上传者快照和入库来源保留原处，不搬迁或复制。不同归属用户下相同内容哈希或来源 ID 的资料仍是独立条目，不跨用户合并。资料所有者账号停用后，已有共享资料仍可读取。

重命名、删除资料和删除审阅组仅允许所属命名空间的用户或当前管理员操作，并继续受案例引用等原业务约束限制；其他普通用户写入返回 403。归属判断来自服务端工作区映射，不依据可能为空的 `uploader_id` 或“原始文档”显示名称。权限按每次请求的当前认证身份计算，前端读取 `canRename`、`canDelete`、`canDeleteReview` 展示可用操作，不能只按角色在浏览器中授予权限。

文档权限分为「只读」和「可编辑」。普通用户默认只读，管理员可在 Users 修改普通用户的权限。管理员和拥有可编辑权限的用户可编辑自己的 HTML 和其他用户的共享 HTML。前端根据 `canEdit` 和当前编辑锁启用编辑、保存和 AI 助手。`canOpenPrivateWorkspace` 由资料归属决定，案例的私有聊天历史只对所属用户开放。其他用户使用共享资料的助手时，模型请求和运行记录归属于操作者自己的工作区。保存共享 HTML 时，正文写回该资料所属工作区。原 `/api/files`、`/api/review-cases`、文档聊天、Studio、Assistant、会话附件和 Run 接口仍按用户隔离。

已导入的检索资料按原来源 ID 分条显示，可离线查看。`item.sources` 保留既有的来源编号、标题、地区、年份、主题和合成资料标识。搜索可以匹配来源的编号、标题、地区和年份。

## 上传与导入

单份 PDF 或 HTML 可以独立入库。一次上传恰好一份 PDF 和一份 HTML 时会创建审阅案例，重复上传同一对文件会复用已有案例。组条目的下载默认提供 HTML，也可使用原文件 ID 下载。

点击「人工审核」会在新标签页打开 `/human-loop/:id`，链接使用资料 ID。有编辑权限的用户取得编辑锁后，可在这里修改 HTML 并使用 AI 助手。独立 HTML 首次以可编辑权限打开时建立审阅案例，页面随后使用该案例对应的资料 ID。独立 PDF、检索资料和账号无权修改的 HTML 使用同一入口只读查看。点击页头的 PDF 按钮可在新标签页查看原文。

可以从「ID」「资料名称」「文档类型」和「入库来源」表头组合筛选。ID 列单行显示 12 位资料 ID，悬停或聚焦时也可查看。输入资料 ID 后点击「筛选」即可精确匹配。文档类型和入库来源均可多选，包含「未分类」和「来源未记录」。点击「筛选」后，每个表头内匹配任一勾选项，再与其他表头的条件组合。清除勾选后点击「筛选」，即可取消该表头的条件。

表格高度随页面可用空间调整。资料行超过可用高度时在表格内部滚动，表头和分页控件保持可见。

上传时必须选择文档业务类型，同一批文件共用所选类型，PDF/HTML 审阅组也使用同一类型。列表的 File Type 列显示 PDF、HTML 等文件格式，Document Type 列显示业务分类，Uploader 列显示上传者。支持的业务类型如下：

| `document_type` | 文档类型 |
| --- | --- |
| `law` | 法律法规 |
| `case` | 判例文书 |
| `contract` | 合同协议 |
| `report` | 研究报告 |
| `business` | 业务文档 |
| `other` | 其他 |

上传者由后端从当前认证会话取得，客户端不能指定上传身份。历史资料没有已知上传者时显示“原始文档”，未记录业务类型时显示“未分类”；不按当前登录用户补填历史上传者，也不根据文件名或内容推断历史类型。

上传元数据分别保存在 `library_files` 和 `review_cases` 的可空字段 `uploader_id`、`uploader_name`、`document_type` 中。独立文件读取文件入库引用上的元数据，审阅组读取案例创建批次的元数据；上传者名称是上传时的身份快照，不动态跨认证表关联。相同 PDF 或 HTML 可以被多个案例复用，各案例的业务类型互不覆盖。初始化会为旧表自动添加字段，不回填历史信息，也不改变文件内容哈希。

重复上传复用已存在的文件或案例，保留首次记录的元数据，包括历史 `null` 值，不借重新上传补填作者或分类。保存 HTML 时，新内容首次入库的引用继承所属案例的元数据，已有目标文件的入库元数据不覆盖。当前资料替换旧正文，不将每次保存作为独立历史资料保留。删除案例并保留文件时，已有入库引用不覆盖，只有新建的入库引用继承案例元数据；解除分组后，各独立文件显示各自引用上保留的信息。

「同步已有资料」为当前用户的已有 Documents 文件建立持久入库引用。同步只处理 Documents 文件，既有检索快照仍保留在所属用户的业务存储中。执行 AI 问答时，API 只发送已经授权的文本快照。

## 入库来源

后端在资料首次入库时写入 `intake_source`，列表和资料详情通过 `intakeSource` 返回。

| 显示 | 接口值 | 写入时机 |
| --- | --- | --- |
| 手动上传 | `manual_upload` | 在 Data Bank 上传并新建入库引用或审阅案例 |
| 已有文档同步 | `existing_sync` | 点击「同步已有资料」并首次为现有文档建立入库引用 |
| 检索导入 | `search_import` | 既有检索来源快照的历史记录 |
| 来源未记录 | `null` | 历史数据或其他流程未保存入库渠道 |

同步时两份源文件都在同一批次首次入库的审阅组也标记为「已有文档同步」。重复上传和同步会保留首次记录，历史空值不回填。编辑保存和解除分组时，新建的文件引用继承所属审阅案例的入库元数据。

## 资料重命名

列表操作栏保留「人工审核」「下载」和「更多操作」三个入口，「更多操作」菜单包含重命名及删除。独立文件、PDF/HTML 审阅组和检索资料均可修改逻辑资料名称；新名称去除首尾空白后须为 1—180 个字符，不能包含控制字符或路径分隔符。

重命名由资料归属用户或当前管理员修改目标资料的逻辑名称，不改变原始文件名、内容哈希、正文、文档类型或上传者。相同文件被多个审阅案例复用时，各案例名称独立。重复上传或导入保留用户命名；刷新与「资料名称」表头筛选使用新名称，文档类型多选筛选仍可组合使用。下载使用新名称，并按实际文件格式保留或补充正确扩展名，审阅组仍默认下载 HTML。

逻辑名称保存在 `library_files`、`review_cases`、`library_references` 各自可空的 `display_name` 中。审阅组优先读取案例名称，未命名时使用原 PDF 文件名去除扩展名后的名称。文件别名优先读取入库引用名称，未命名时使用原文件名。组重命名只修改组名称。仍关联审阅案例的文件别名只能通过资料组重命名，直接修改别名返回 409。检索资料优先使用本地名称，`sources` 保留上游信息。重命名不改变创建时间或内容更新时间。

## 保留与删除

Documents 的 `library_files` 为资料建立持久引用，清理临时上传和删除审阅案例时均检查此引用。Data Bank 上传的文件不会因原先的 24 小时待配对租约结束而被回收；旧 `/api/files` 临时上传接口保留原有行为。

独立 HTML 和配对 PDF/HTML 的保存都更新同一份资料，资料 ID 保持稳定，下载使用最新正文。替换后没有其他引用的旧 HTML 会解除入库引用并回收文件，不只是在列表中隐藏。其他审阅案例仍使用的文件、明确独立入库的文件和有效待配对上传仍受到保护。独立 HTML 的旧资料链接通过逻辑别名定位当前审阅案例，别名不保留旧文件内容；重新独立上传相同内容后，以实际入库资料为准。

资料归属用户或当前管理员删除审阅组时，资料库接口先持久保留两份源文件，再按原规则删除该案例及其文档聊天。解除分组后，PDF 和 HTML 分别作为独立文件显示，仍被其他案例引用的文件不能直接删除。删除检索资料只影响目标归属工作区内指定来源 ID 的快照。

## 接口与实现

通用资料问答使用 API 授权的统一正文索引，由 Lunar AI 进行可追溯分块、BM25 和可选向量混合检索。PDF/HTML 配对资料只使用当前 HTML 正文参与索引；独立 PDF 暂不提供 OCR。原合同精确定位、资料列表、单文档问答和私有附件功能保留，生命周期、配置与评测见 [Data Bank RAG](DATA_BANK_RAG.md)。

HTTP 路由位于 [`api/library/routes.py`](../services/lunar-api/src/lunar_api/api/library/routes.py)。[`services/library/service.py`](../services/lunar-api/src/lunar_api/services/library/service.py) 管理所属工作区的条目和入库，[`services/library/shared.py`](../services/lunar-api/src/lunar_api/services/library/shared.py) 负责共享聚合及权限校验，[`repositories/library/ids.py`](../services/lunar-api/src/lunar_api/repositories/library/ids.py) 管理公开资料 ID，[`repositories/library/contract_index.py`](../services/lunar-api/src/lunar_api/repositories/library/contract_index.py) 检索合同正文。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/library` | 按审阅案例分组、排除演示快照后的分页列表及分类计数，支持 `id`、`title`、`uploader_name`、`uploader`、`document_type`、`intake_source`、`q` 和 `source=all/file/reference`。`uploader_name` 精确匹配上传者显示名称，`uploader` 支持不区分大小写的部分匹配。`uploaderNames` 是所有可见资料的去重显示名称，不随筛选或分页改变。完整 `id` 按归属用户和主键定位，此时分类计数只覆盖该 ID，且响应省略 `uploaderNames`。`uploader_name`、`document_type` 和 `intake_source` 可重复传入，各自匹配任一值。例如 `intake_source=manual_upload&intake_source=unrecorded` 匹配手动上传及来源未记录的资料 |
| `POST /api/library/files` | multipart 上传 PDF/HTML，`files` 和 `document_type` 必填，后端校验业务类型枚举 |
| `POST /api/library/import` | 同步当前用户已有的 Documents 文件，重复调用可安全重试 |
| `GET /api/library/items/{id}` | 资料详情。独立 HTML、文本与审阅案例（含配对组）返回正文，PDF 的 `content` 为 `null`；审阅案例的 `content` 与 `item.htmlVersion` 来自同一保存快照 |
| `POST /api/library/items/{id}/review` | 管理员和有文档编辑权限的用户可打开或继续共享 HTML 审阅案例，返回对应资料的 `itemId` |
| `PUT /api/library/items/{id}/html` | 有编辑权限并持有编辑锁的页面提交 `html`、`expected_version` 和 `lease_id`，返回更新的 `item` 与净化后的 `content`。版本不一致返回 409，编辑锁无效返回 423 |
| `PATCH /api/library/items/{id}` | JSON `{ "title": "新资料名称" }`，归属用户或当前管理员重命名资料，返回 `{ "item": ... }` |
| `GET /api/library/items/{id}/download` | 下载文件或检索正文；审阅组默认下载 HTML |
| `DELETE /api/library/items/{id}` | 归属用户或当前管理员删除可删除的文件或指定来源快照，受引用保护 |
| `DELETE /api/library/reviews/{id}` | 传入审阅组的资料 ID，经管理权限校验后保留源文件并删除案例及聊天 |

共享条目及组内文件使用 12 位小写十六进制资料 ID。全局 `library_item_ids` 表记录资料 ID、归属账号和本地资料标识。首次返回既有资料时分配 ID，后续读取沿用同一映射。精确筛选先查映射，再按归属工作区内的主键读取资料。旧共享 ID 已停用。

资料条目及其 `files` 中的文件通过 `fileType` 返回 MIME 类型，单个文件的值保存在 PostgreSQL 的 `files.file_type` 列。配对案例的 `fileType` 为 `application/vnd.lunar.review`，`files` 包含 PDF 和 HTML。仅含 HTML 的案例返回 `text/html`，`files` 指向当前保存的 HTML。资料详情仅向所有者返回进入私有工作区所用的 `reviewCaseId`，地址栏使用资料 ID。检索资料保留上游 `sourceId` 用于来源展示。所有写请求遵守平台的认证、归属权限与 Origin 校验。

审阅案例使用独立的持久保存版本 `htmlVersion`，不同于文件哈希和编辑器内存中的 SourceVersion。每次成功保存都会更新该版本；版本比较、文件引用与正文更新在同一写事务保护下执行。管理员和所有者编辑同一份共享 HTML 时使用相同版本，旧页面不能静默覆盖新保存的内容。编辑页提供未保存提示与按当前账号隔离的本机草稿恢复；冲突时应先下载当前修改，再加载最新内容对照合并，不提供强制覆盖。

防冲突版本号只标识当前保存状态，不代表保存一份历史正文。保存期间先校验版本，再更新当前引用和回收旧文件；冲突请求不新增资料或删除文件。

条目字段 `uploaderName` 为上传者显示文本，无法确认历史身份时返回“原始文档”；`documentType` 为上述枚举值，历史未分类返回 `null`。上传请求使用 snake_case 的 `document_type`，响应字段使用 camelCase 的 `documentType`。缺少必填类型或类型不在枚举内时拒绝上传，不将未知值自动归为“其他”。

`lastModifiedAt` 是最近一次实际修改的时间，`lastModifiedBy` 是操作账号的用户名。上传、修改名称和保存已变更的 HTML 会记录相应操作。旧资料和无法确认修改者的记录返回 `lastModifiedBy: null`。列表按 `lastModifiedAt` 降序排列，缺少该时间时使用 `updatedAt`。

共享目录聚合各归属用户现有的 `LibraryService`，持久文件引用和检索快照仍留在各自的 Documents schema。服务端从认证注册表将归属用户映射到真实存储前缀与文件根。读取他人资料只打开 Documents/Library 所需的窄资源。共享读取使用只读 Store 和 Library。归属用户的资料库按最近使用有界缓存，资料列表按写入生成号失效。原文件哈希、身份快照及名称等元数据保留在原存储。

同步响应返回 `files`、`references`、`skippedSynthetic` 和 `warnings`。`files` 为新建立的文件引用数，兼容字段 `references` 和 `skippedSynthetic` 均返回 0。

Assistant 可以按对方公司名称查询「合同协议」类型的共享资料。我方名称由 `DATA_BANK_COMPANY_NAME` 配置，默认是 `lunar科技公司`。首次合同查询会初始化 PostgreSQL `pg_trgm` 和 GIN 正文索引。后续查询按当前 HTML 版本增量更新并移除已删除的资料。配对资料使用当前 HTML 正文，独立 PDF 可先补充可读 HTML。

Assistant 根据两方名称检索合同，并引用本轮原文回答。指定资料 ID 或完整合同名称时，会先在全部当前可检索合同中定位，再读取正文，不受普通公司名称查询的 8 份候选上限影响。支持只输入「资料 ID abcdef123456 的保密期限是什么」或「《技术服务协议》的终止条件是什么」；同名多份时要求用资料 ID 明确选择，无效指定不会回退到另一份合同。资料 ID 使用列表中的 12 位公开 ID，文档类型和可读 HTML 的范围保持不变。

公司全称、简称和曾用名通过 API 配置中的 `DATA_BANK_COMPANY_ALIASES` 显式对应。JSON 的键是标准名称，值是别名数组；默认 `{}`，不自动猜测、合并相似公司。标准名称和别名均可用于查询，双方名称各自展开后匹配；重名冲突或无效配置会拒绝启动。配置示例：

```dotenv
DATA_BANK_COMPANY_NAME=lunar科技公司
DATA_BANK_COMPANY_ALIASES={"lunar科技公司":["月环科技"],"北辰信息技术有限公司":["北辰科技","原北辰软件有限公司"]}
```

选定合同后，按本轮问题的关键词、条款同义词和章节相关性选择原文片段，覆盖保密、违约、交付、解除、付款等主题。长段落按窗口检索。正文上下文总预算为 28,000 字符，单片段最多 2,000 字符，另外保留有界的主体及签署依据。合同摘要使用跨章节的代表片段。所有引用保留原文和定位信息。按公司查询时，需用原文核对双方的签约主体关系。点击回答中的引用编号会在新标签页打开 Human Loop，定位并高亮对应原文。签署日期依据签署表述提取，编制日期和其他业务日期单独处理。

## 验证

后端完整回归从仓库根目录运行 `uv run scripts/postgres.py test`，使用独立 PostgreSQL 测试库。资料库回归覆盖短 ID 持久化与精确筛选、共享浏览下载、归属用户与管理员管理权限、全局筛选分页、跨用户同内容独立条目、私有聊天边界、单文件与审阅分组、上传元数据、重命名、现有文档同步及文件保留。前端验证入口见[前端开发](development/frontend.md)，数据归属与认证见 [Auth](../services/lunar-api/docs/auth.md)，模块关系见[架构说明](ARCHITECTURE.md)。

从仓库根目录运行 `pnpm --dir frontend test:browser data-bank` 验证资料库的审核入口、操作权限、HTML／文本安全渲染、PDF 按需打开、实际下载内容、审阅组与来源信息、单 HTML 入库、同步和资料／审阅案例各自的删除操作。该浏览器用例使用受控接口与隔离账号。PostgreSQL、共享授权和其他模块的用户隔离由后端测试覆盖。
