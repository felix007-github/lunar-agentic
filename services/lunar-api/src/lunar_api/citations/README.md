# HTML 引用标注

法律对话输入框提供“上传 HTML”；选择文件后自动识别并生成标注结果，聊天中只显示文件卡片、简短结果和查看、下载入口。“查看文件”在右侧打开原文预览，可预览引用高亮，直接下载标注 HTML。刷新和切换会话只读取已保存结果。

法律对话内上传 HTML、AI 引用识别、自动标注与 HTML 导出。前端入口为 `/search`，
复用搜索角色的 `SEARCH_AI_*` 配置。已有法律搜索和文档审阅业务保持独立。

## 流程

1. 上传 UTF-8 `.html` / `.htm`，无需配对 PDF。最多 2 MB、120000 正文字符。
2. 解析正文并记录文本到 HTML 源位置的映射；现有 citation 标记不重复识别。
3. 选择文件上传后自动调用模型；失败后可手动重试，长正文分段处理。模型只能返回原文中逐字存在的引用候选。
4. 所有候选通过原文位置验证后，一次性保存为标注结果；失败时不发布部分标注。
5. 聊天中直接查看与下载标注 HTML，保留正文、内联格式与原有标记。

候选定位跨越 `<em>` 等行内标签时，使用相同 `data-citation-id` 的多个片段，
不破坏原标签的嵌套关系。自动标注使用现有编辑器可识别的格式：

```html
<span data-type="citation" data-citation-id="…"
      data-anno='{"citationId":"…","kind":"case","unverified":true}'>原文引用</span>
```

自动标注只处理原文中已有的引用范围，不代表核验了判例真实性、法条效力或外部 LNI。

## 持久化和边界

`data/search/citations.sqlite3` 保存上传文档的 HTML、所属会话、识别要求、候选、标注状态、版本与识别进度。文件消息与结果摘要保存在 Search 会话中。
不修改文件中心已有文档、聊天或法律搜索会话。读取、定位、导出均不调用模型。
识别失败不提交部分候选；重启将未完成任务标记中断，手动重试，不自动调用模型。

上传会移除脚本、事件处理器与活动嵌入，保留内嵌样式、静态 SVG/MathML 和普通文本。
预览使用禁用脚本的沙箱 iframe 与 CSP，不加载远程资源。标注导出也包含 CSP。
只支持当前本机单实例使用；鉴权和远程部署遵循平台现有边界。

| API | 用途 |
| --- | --- |
| `GET /api/citations/documents` | 文档列表与模型配置状态 |
| `POST /api/citations/documents` | multipart 单 HTML 上传；`conversationId` 绑定会话，`instruction` 为可选识别要求 |
| `POST /api/citations/documents/{id}/conversation` | 将旧文件幂等关联到法律会话，复用候选与审核状态 |
| `GET /api/citations/documents/{id}` | 候选、进度、审核状态与预览 |
| `POST /api/citations/documents/{id}/analyze` | 按当前 revision 显式发起识别 |
| `GET /api/citations/documents/{id}/export` | 下载自动生成的标注 HTML |

验证：`uv run --directory services/lunar-api pytest tests/citations -q`；
`pnpm --dir frontend test:e2e:citations` 使用隔离的真实 API 和受控模型，
覆盖上传、自动生成、原文定位、导出、重启恢复及移动端，不请求真实模型。

旧版已完成文档会在启动时将待确认候选转为可下载标注；已有排除项保留，不重新调用模型或改写原文。结果中的 `unverified` 表示尚未核验引用的真实性或法律效力。
