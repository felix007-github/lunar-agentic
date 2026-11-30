# Agent Run v1

这是 Studio 与法律搜索供“对话流程”的任务运行视图查看的一次业务运行快照。契约只统一运行、步骤、产物和事件；编辑提案继续使用 lunar-ai-edit/v1，法律评测继续使用各自规则。

- 规范：[run.schema.json](run.schema.json)。示例位于 [fixtures](fixtures/summary-waiting.json)。
- Studio 同一 documentId + turnId 只有一个根运行。范围判断、literal 解析、并行摘要分块和最终归并是该运行中的步骤；每个模型 RPC 的 requestId 不能冒充一个新的用户任务。
- id 与 application 共同标识运行，revision 是该运行快照的单调版本；subject.revision 仅供展示，完整编辑器 baseVersion（generation + revision）由生产者保存并用于校验。
- execution 必须说明真实执行器。当前 Studio 为 studio-workflow，法律搜索为 langgraph；统一快照不表示 Studio 已支持 LangGraph checkpoint 恢复。
- 步骤可保留真实 startedAt、finishedAt 与 durationMs；历史轨迹没有绝对步骤时间时省略时间字段，不根据总运行时间伪造每步的起止时间。

## 生命周期

运行可以是 running、waiting_for_user、completed、failed、cancelled、interrupted。提案产生后进入 waiting_for_user，尚不等于已应用。用户接受、拒绝或预览失效后，运行终结；具体决定保存在 artifact.status 和人工处理步骤中。

accepted 只表示编辑器报告已通过本地校验并应用到 SourceDocument。它不证明 HTML 已通过 documents 模块持久保存；没有独立保存证据时，metadata.saveStatus 为 not_recorded。预览失效使用 obsolete，不得伪装成人工拒绝。执行详情不应用编辑操作，也不通过读取记录触发模型。

已失败、取消或中断的根任务不会被迟到的并行子请求改回成功。服务重启会把仍运行的 Studio 任务标记 interrupted，保留真实步骤；当前 Studio 不能自动续跑浏览器中的分块编排。waiting_for_user 记录可继续查看；可执行预览仍由 Studio 编辑器管理，刷新不会凭历史重放操作。

## 存储与查询

Studio 将运行快照、请求缓存与人工处理状态保存在自己的 `runs.sqlite3` 中。
RSI 改进与投递 outbox 已移除；只读流程查询通过源模块的仓储方法读取执行记录，不需要独立接收器或投影数据库。

- `GET /api/ai-editor/runs?documentId=…` → `{items: Run[]}`。
- `GET /api/ai-editor/runs/{id}` → `Run`。
- `GET /api/flows/runs?application=studio|legal-search` 查询跨应用运行列表。
- `GET /api/flows/runs/{id}?application=studio|legal-search` 按命名空间读取详情。
- 文档助手中的执行详情链接为 `/flows?view=runs&application=studio&task={id}`。

运行和文档归属、请求幂等、版本绑定及人工决定校验保留。输入输出只保存有界证据，
截断内容标记 `truncated` 并带摘要与原始长度，不复制整份文档 HTML、密钥或模型认证配置。
快照最多 400000 字节，历史 `schemaVersion` 和契约样例继续保留用于已有记录兼容。

法律搜索使用本模块的 LangGraph checkpoint 与业务结果存储，其执行结果按需转换为只读运行视图，不再投递给 RSI。
