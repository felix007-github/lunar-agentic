# Lunar Schema 模块说明

这个目录只负责 **SourceDocument 与 ProseMirror 文档之间的结构适配**。SourceDocument 仍是 HTML source 的唯一权威状态；ProseMirror 文档是供编辑器交互使用的投影，不是第二份 source。

## 文件职责

| 文件 | 职责 | 不负责 |
| --- | --- | --- |
| `index.ts` | 稳定的公共导出入口 | 具体实现 |
| `node-specs.ts` | 定义 ProseMirror 节点、内容约束和 DOM 解析/输出规则 | SourceDocument 更新、事务编译 |
| `html-content-model.ts` | HTML block、inline、void、raw 标签分类及通用 fallback 判定 | 专用节点行为、源码安全策略 |
| `constants.ts` | 编辑器内部属性名和 SourceUnit 文本块标签 | 业务逻辑 |
| `dom-attributes.ts` | HTML 属性与 schema attrs 之间的转换 | 文档结构转换 |
| `source-whitespace.ts` | 标记并保留 source 文本节点中的有效空白 | 通用 HTML 格式化 |
| `generated-container.ts` | 为允许混合内容的 block 容器中的直接 inline 内容增加编辑器内部段落，并在导出时移除 | 修改 SourceDocument 结构 |
| `projection.ts` | `HTML/SourceDocument -> ProseMirror` 投影，并创建 SourceMap | 写回编辑结果 |
| `serialization.ts` | `ProseMirror -> HTML fragment` 序列化，清理编辑器临时产物 | 更新 SourceDocument、SourceMap |
| `table-node-view.ts` | 表格节点的编辑器视图行为 | schema 数据转换 |

## 数据流

```mermaid
flowchart LR
  HTML["原始 HTML"] --> Parser["parseSourceHtml"]
  Parser --> SD["SourceDocument<br/>唯一 source 权威状态"]
  SD --> DP["createSourceDomProjection"]
  DP --> Wrapper["补充编辑器内部容器段落"]
  Wrapper --> PMParser["ProseMirror DOMParser + lunarSchema"]
  PMParser --> PM["ProseMirror document"]
  DP --> SM["SourceMap"]
  PM --> Transaction["编辑 transaction"]
  Transaction --> Compiler["source transaction compiler"]
  Compiler --> SD
  Compiler --> SM
  PM --> Serializer["DOMSerializer"]
  Serializer --> Cleanup["清理编辑器产物并移除内部容器段落"]
  Cleanup --> Fragment["HTML fragment"]
```

## 关键约束

1. 编辑器组件和测试统一从 `core/schema` 导入公共能力，避免依赖目录内部布局；只有紧耦合的 core 实现可以直接引用内部协议模块（例如结构编译器识别生成容器段落）。
2. `node-specs.ts` 只描述 ProseMirror 接受的结构，不在这里处理 transaction 或 SourceDocument mutation。
3. `data-lunar-generated-container-paragraph` 是编辑器投影协议：它只存在于 ProseMirror/临时 DOM 中，不能写回最终 HTML。
4. `sourceKey` 必须通过 source DOM projection 提供的接口读取，不能依赖普通 HTML 的 `dataset`。
5. schema 中节点的声明顺序会影响通用 `cnode` 的兜底匹配；具体节点必须先于兜底节点注册。

## NodeSpec 分类

`node-specs.ts` 按用途组织，而不是按 HTML 标签字母顺序组织：

- 文档根节点：`doc`
- 文本块节点：`paragraph`（兼容 `p/para`）、标题、引用、预格式化文本
- 数学节点：块级和行内 MathML
- 行内与叶子节点：文本、换行、图片、review inline、通用 inline cnode、通用 inline void
- 编辑器结构节点：分页标记、review block
- 容器节点：保留容器、通用 block cnode、列表项
- 表格节点：table、caption、colgroup、thead/tbody/tfoot、tr、th/td

新增节点时，先判断它属于哪个分类；只有无法由明确 NodeSpec 表达的 HTML 元素才应落入 `cnode_inline` 或 `cnode_block`。
