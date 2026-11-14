# lunar-agent 编辑器装配

基础引擎来自 npm 包 @mache-hangar/lunar-editor-core，通用 React/公式/表格能力来自
@mache-hangar/lunar-editor-react；源码与发布在 web-components 仓库维护。
这里维护 lunar-agent 专属业务；没有独立的 editor-extensions 工作区包。

## 入口与职责

- [runtime/lunar-editor.ts](runtime/lunar-editor.ts)：提供 `createLunarEditor` 产品工厂入口，显式注入 lunar-agent Schema 和插件集合。
- plugins/index.ts：组合共享公式/表格扩展，以及本 App 的 review/pages/presentation/AI 插件。
- plugins/review、runtime/source：修订动作、成对处理与源码编译规则。
- plugins/citation：lni/unverified 等引文规则。
- plugins/pages：PDF 页码和修订计数联动。
- plugins/ai：当前编辑协议、上下文、预览、节点定位与摘要模板。
- plugins/decorations、navigation、selection-menu、preview：本产品的文档呈现与交互。
- runtime：模式/session/业务事件协调及当前产品的 Schema 投影策略。
- components、styles：产品 React 组合界面和业务样式。

App 通过共享 React 包的 hooks/CodeEditor 与 core 接口装配。
其他项目可以组合不同插件，不需要复制这些业务规则。lunar-agent 业务 API 从本目录
或 components/HtmlEditor 引入；共享包不再导出 HtmlEditor/LunarEditor 产品组件。

ProseMirror API 统一从 @mache-hangar/lunar-editor-core/pm 导入，依赖与版本归 core 管理。
App 无需单独安装 prosemirror-*，ESLint 禁止直接从这些包导入，避免插件使用不同引擎版本。
MathLive 也由共享公式扩展管理，App 只选择是否启用该扩展。

完整 HTML→Source→PM→事务→导出链路见[数据流说明](../../../../LUNAR_EDITOR_DATA_FLOW.md)，
当前说明与阶段证据的职责见[项目导航](../../../../../docs/README.md)。

## 测试

在 frontend/apps/lunar-studio 运行：

- pnpm test:unit：传输、聊天状态、Markdown 等应用单测。
- pnpm test:editor：修订、AI、源码编译、历史、性能合同与 React 产品界面的集成回归。
- pnpm build：严格类型检查和生产构建。

历史测试迁移到 __tests__，仍覆盖大文档的局部投影与基础数组复用；
没有通过跳过或放宽断言消除已知摘要范围基线失败。
Jest 使用浏览器 MathLive 条件，并直接加载 npm 的 CJS 产物；
生产应用通过同一版本的 ESM 产物运行，不映射本地 core 源码。

插件改变节点语义、导出策略或事务规则时，必须验证 SourceMap、版本、
Undo/Redo 及未启用该能力时的源码保留。App 状态和服务调用继续由页面/服务层负责。
