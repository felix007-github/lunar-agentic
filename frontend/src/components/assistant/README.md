# 助手组件

这里维护文档助手的界面组合：输入、历史消息、流式预览、请求进度、修改提案和节点链接。组件通过类型化编辑器 ref 协作；产品编辑协议、可信提案校验和源码事务仍在 [editor](../../editor/README.md)。

| 位置 | 职责 |
| --- | --- |
| `Assistant.tsx` | 组合助手并隔离不同文档会话 |
| `AssistantMessages.tsx` | 历史、分页、流式回复与自动滚动 |
| `AssistantComposer.tsx` | 输入、上下文、工具与发送／停止 |
| `RequestProgress.tsx`、`ProposalPreview.tsx` | 请求阶段与待确认修改 |
| `MessageNodeLinks.tsx` | 历史节点引用的只读定位 |
| `panels/` | 助手面板的公共展示框架 |

状态和服务不再放在组件目录中：

- `hooks/assistant/` 管理会话生命周期、取消、预览状态与编辑器选区清理。
- `models/assistant/` 保存聊天记录、请求进度与运行链接相关的数据逻辑。
- `store/slices/chat-slice.ts` 与 `store/thunks/chat-thunks.ts` 管理可序列化的聊天状态、历史和结果同步重试。
- `services/ai-editor/` 提供模型请求、检索和有界 Map/Reduce 摘要编排。
- `components/markdown/` 与 `utils/markdown/` 负责 Markdown、公式和显示前处理。

组件运行在应用 Redux Provider 下。页面传入 documentId、编辑器 ref、当前模式及预览回调；`HtmlEditorElement` 是 React ref 类型，不是 Custom Element。可从 `@/components/editor/HtmlEditor` 引入产品编辑器，从 `@/components/assistant` 引入助手。

同一次请求通过稳定的文档、会话与轮次标识处理。文档切换与卸载取消当前请求，延迟响应不能更新其他会话；流式片段只用于显示，完成或取消后清理。最终结果通过校验后才可预览，接受后才写入编辑器。

接受提案、拒绝提案和预览失效分别记录。同步结果失败时可以重试报告，不能再次应用同一修改；接受也不等于已保存文件。历史消息用于展示和定位，不恢复可执行预览。摘要预算、并发上限、章节顺序和提案合法性检查保持既有流程。

文档聊天通过统一 Lunar API 的 `/api/ai-editor` 访问，由后端保存记录；前端不提交自行拼装的 assistant 消息或模型历史。编辑器实例、AbortController 和传输对象不放入 Redux。

详细行为见 [Assistant 集成说明](../../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)与[编辑器数据流](../../../../docs/lunar-studio/EDITOR_DATA_FLOW.md)。验证入口见[统一前端](../../../README.md)：应用单测覆盖传输与状态，编辑器测试覆盖版本、Source 和事务，SSE 浏览器组覆盖真实统一 API 与受控故障。
