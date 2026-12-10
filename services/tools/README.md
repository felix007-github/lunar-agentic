# Tools 能力服务

项目后端保持两个服务和一个进程内共享库：[Lunar API](../lunar-api/README.md) 提供业务 HTTP API，默认端口 8000；本 Tools 服务提供 MCP 能力，默认端口 4322；[lunar-gateway](../lunar-gateway/README.md) 由业务进程导入，负责访问外部模型 Gateway，没有独立启动命令或端口。

Tools 的发行名称为 `lunar-tools-service`，Python 包名为 `lunar_tools`。服务内部区分 MCP 协议入口与具体能力模块，提供法律资料检索和读取接口，生产默认资料目录为空。原十条合成示例已移至测试夹具，不随服务启用，也不包含用户上传的合同文件。业务 Agent 通过 MCP Client 访问本服务，运行依赖为 MCP SDK 和 Pydantic，不依赖业务 Agent、LangGraph 或会话存储。

当前保留独立进程，主要用于明确 MCP 协议边界、验证独立发行，以及供平台以外的 MCP 客户端复用。当前尚未接入真实资料源，后续能力仍在这一服务内扩展。

## 启动

首次开发在仓库根目录执行 `uv run --locked scripts/setup.py`；仅同步工具服务时执行：

```powershell
uv sync --locked --project services/tools
```

供平台 Agent 使用时，默认启动本机 Streamable HTTP：

```powershell
uv run --locked --directory services/tools tools
```

默认 MCP 地址为 `http://127.0.0.1:4322/mcp`，多个本机客户端可以连接同一进程。修改端口时使用 `--port`，并同步 Agent 的 `TOOLS_MCP_URL`：

```powershell
uv run --locked --directory services/tools tools --port 4422
```

服务固定绑定本机 IPv4 回环地址，显式检查 Host，不接受带 Origin 的浏览器请求；平台前端仍调用业务 HTTP API，由后端 Agent 的 MCP Client 使用工具协议。HTTP 使用无持久化会话的只读请求处理，不创建业务数据库。远程部署的身份认证和授权不在当前实现中。

外部客户端需要管理本地子进程时，也可使用 stdio：

```powershell
uv run --locked --directory services/tools tools --transport stdio
```

stdio 等待标准输入中的 MCP 消息；直接在终端启动后等待输入是正常现象。标准输出仅用于协议，日志写到标准错误。等价模块入口为本服务环境中的 `python -m lunar_tools`，默认同样为 HTTP。

[stdio 客户端配置](examples/mcp-stdio.json)和 [HTTP 客户端配置](examples/mcp-http.json)采用常见的 `mcpServers` 格式。替换 stdio 示例中的服务绝对路径，并确保客户端能找到 `uv`；不同客户端的配置入口可能不同。示例不会写入任何宿主配置。

## 工具

| 工具 | 输入 | 输出 |
| --- | --- | --- |
| `search_legal_documents` | 必填 `query`；可选 `jurisdiction`、`year_from`、`limit` | 资料编号、标题、地区、年份、主题及数量 |
| `get_legal_document` | 必填 `document_id` | 资料全文及元信息 |

先调用搜索：

```json
{"query":"合同 交付","jurisdiction":"纽约州","year_from":2024,"limit":2}
```

默认目录为空，上述搜索正常返回空列表。接入资料后，使用搜索结果中的真实编号调用 `get_legal_document` 读取全文；不存在的编号会返回工具错误，不会回退到原合成示例。

服务无需 `.env`、模型密钥或启动其他服务。搜索返回元信息，按编号读取才返回全文；结果保留合成资料标识与适用限制。默认 `year_from=0`、`limit=2`，年份范围 0—2100，数量范围 1—10。输入拒绝额外字段和整数类型转换，文本去除首尾空白并校验长度。空结果正常返回，非法参数、不存在的编号映射为 MCP 工具错误，后续调用可继续。

只读资源 `legal://catalog/manifest` 返回 `contract`、`fingerprint` 和资料元信息列表，不含正文。指纹覆盖能力源码、MCP 适配器、契约版本、发行版本、内存 BM25 引擎与 Unicode 分词版本，以及保持顺序的资料内容。两个工具结果都携带 `catalogFingerprint`，搜索还返回真正执行的 `queryExpression`。查询按空白分隔字面量短语并以 AND 组合，符号不作为查询操作符；完整词匹配忽略大小写和重音，标点分隔的词需连续出现，不进行子串或通配符匹配。BM25 按词频和长度排序，分数相同保留资料顺序；地区、年份过滤后再限制条数。全文始终经读取工具取得。

资料与能力身份在服务创建时冻结；修改实现或资料后需重启 Tools 服务。Search 将该身份绑定到执行和恢复，身份变化后拒绝直接继续旧进度，已保存历史仍可只读查看。工具不可用不会触发本地实现回退。

## 边界

```text
业务 Agent → LangGraph → MCP Client ─┐
                                    ├→ Tools 服务
其他 MCP 客户端 ────────────────────┘    ├── MCP 接口层
                                        └── capabilities/legal
```

`server.py` 负责工具发现、协议、参数契约、结果投影与错误映射；`capabilities/legal` 负责资料、内存 BM25 检索、读取与实现指纹，不创建数据库。Agent 负责问题理解、skill、步骤顺序、总结、评测和恢复，不能导入服务内部能力模块。

```text
src/lunar_tools/
  __main__.py              tools 启动入口
  server.py                MCP 工具、资源与传输配置
  capabilities/legal/      检索实现、资料、领域错误与指纹
```

当前仅提供法律资料领域的工具，不承担聊天、模型调用或 Agent 执行调度。Studio 的文档 Agent 尚未接入本工具服务。

## 验证

在仓库根目录执行：

```powershell
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --directory services/tools python scripts/check_distribution.py
```

分别验证能力模块、MCP 协议与真实 stdio／HTTP 进程，以及构建产物的独立安装。产物验证从本服务的 wheel 和 sdist 创建新的非 editable 环境，在无业务 Agent 的环境中调用工具，不通过修改 `PYTHONPATH` 寻找仓库源码。

合成示例集中在[测试夹具](tests/fixtures.py)的 `sample_documents()`，测试显式通过 `DocumentCatalog(sample_documents())` 注入，不由生产目录自动加载。生产 `DocumentCatalog()` 和正式 CLI 均使用空目录；测试专用的 stdio／HTTP 启动夹具与正式启动入口分开。

此前的 `services/legal-tools` 已迁移至 `services/tools`，共享检索包已收回服务内部。外部客户端需更新启动目录，stdio 配置要显式传入 `--transport stdio`。平台聊天和业务 HTTP 接口统一由 Lunar API 提供，仓库根目录启动命令为 `uv run --directory services/lunar-api lunar-api`；本服务仅提供 MCP 能力。
