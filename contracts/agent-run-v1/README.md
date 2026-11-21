# Agent Run v1

这是 Studio 与法律搜索供 Loop 查看的一次业务运行快照。契约只统一运行、步骤、产物和事件；编辑提案继续使用 lunar-ai-edit/v1，法律评测继续使用各自规则。

- 规范：[run.schema.json](run.schema.json)。示例位于 [fixtures](fixtures/summary-waiting.json)。
- Studio 同一 documentId + turnId 只有一个根运行。范围判断、literal 解析、并行摘要分块和最终归并是该运行中的步骤；每个模型 RPC 的 requestId 不能冒充一个新的用户任务。
- id 与 application 共同标识运行，revision 是该运行快照的单调版本；subject.revision 仅供展示，完整编辑器 baseVersion（generation + revision）由生产者保存并用于校验。
- execution 必须说明真实执行器。当前 Studio 为 studio-workflow，法律搜索为 langgraph；统一快照不表示 Studio 已支持 LangGraph checkpoint 恢复。
- 步骤可保留真实 startedAt、finishedAt 与 durationMs；历史轨迹没有绝对步骤时间时省略时间字段，不根据总运行时间伪造每步的起止时间。

## 生命周期

运行可以是 running、waiting_for_user、completed、failed、cancelled、interrupted。提案产生后进入 waiting_for_user，尚不等于已应用。用户接受、拒绝或预览失效后，运行终结；具体决定保存在 artifact.status 和人工处理步骤中。

accepted 只表示编辑器报告已通过本地校验并应用到 SourceDocument。它不证明 HTML 已通过 documents 模块持久保存；没有独立保存证据时，metadata.saveStatus 为 not_recorded。预览失效使用 obsolete，不得伪装成人工拒绝。Loop 不应用编辑操作，也不通过读取记录触发模型。

已失败、取消或中断的根任务不会被迟到的并行子请求改回成功。服务重启会把仍运行的 Studio 任务标记 interrupted，保留真实步骤；当前 Studio 不能自动续跑浏览器中的分块编排。waiting_for_user 记录可继续查看；可执行预览仍由 Studio 编辑器管理，刷新不会凭历史重放操作。

## 传输与幂等

Lunar API 的 Studio 模块在本地运行 SQLite 中提交快照与 outbox，再调用同进程 Loop 的异步 snapshot sink 投递完整快照。接收器失败不影响 Studio 结果，待投递记录保留并重试；进程重启后可补投。生产不再通过本机 HTTP 或 X-Agent-Service 标识在模块间投递。

同 application + id + revision 的相同内容重送幂等，内容冲突返回 409。新快照可跳过中间 revision，因为它包含完整事件前缀；events.sequence 从 1 连续，已有事件不能改写。旧 revision 通过身份及事件校验后可忽略。投影与事件在接收端同一事务内提交。

固定身份为 application、id、subject.type/id、createdAt、execution。subject.revision 与可选关联标识允许首次补齐，但已有身份不能被替换；requestIds 随步骤增加。kind 可在请求类型明确时细化，不能改变应用和文档归属。

生产者输出的完整 UTF-8 快照最多 400000 字节，接收器继续执行契约和有界数据校验。输入输出是有界的真实摘要，截断内容必须标记 truncated，建议同时保存摘要哈希和原始长度。Loop 中的 artifact.preview 不是可执行提案，不复制整份文档 HTML、密钥或模型认证配置。同进程投递不等于生产者与投影数据库之间存在一个事务。

## 查询

- Studio: GET /api/ai-editor/runs?documentId=… → {items: Run[]}；GET /api/ai-editor/runs/{id} → Run。
- Loop: GET /api/rsi/runs?application=studio 或 legal-search → {items: Run[]}；GET /api/rsi/runs/{id}?application=studio → Run。
- Loop 深链：/flows?view=runs&application=studio&task={id}。旧 ?run= 仍表示法律改进任务。

法律搜索运行由现有执行证据投影而来；原法律审核、改进与发布链路保留。Studio 不使用法律搜索的评测门槛。
