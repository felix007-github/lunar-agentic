# wt-html-editor



<!-- Auto Generated Below -->


## Properties

| Property               | Attribute                | Description | Type      | Default                   |
| ---------------------- | ------------------------ | ----------- | --------- | ------------------------- |
| `activePageNumber`     | `active-page-number`     |             | `number`  | `undefined`               |
| `content`              | `content`                |             | `string`  | `''`                      |
| `richEditorClass`      | `rich-editor-class`      |             | `string`  | `'html-editor__document'` |
| `scrollToPageToken`    | `scroll-to-page-token`   |             | `number`  | `undefined`               |
| `selectionMenuVisible` | `selection-menu-visible` |             | `boolean` | `true`                    |
| `showPageMarkers`      | `show-page-markers`      |             | `boolean` | `false`                   |
| `showSectionTags`      | `show-section-tags`      |             | `boolean` | `true`                    |


## Events

| Event                       | Description | Type                                                                                                                                                                                                                       |
| --------------------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `aiEditPreviewChange`       |             | `CustomEvent<{ preview?: AiEditPreview; stale: boolean; }>`                                                                                                                                                                |
| `editorNodeClick`           |             | `CustomEvent<{ targetId?: string; targetPath?: RichEditorElementPathItem[]; targetText?: string; }>`                                                                                                                       |
| `historyStateChange`        |             | `CustomEvent<{ canUndo: boolean; canRedo: boolean; }>`                                                                                                                                                                     |
| `pageSectionClick`          |             | `CustomEvent<number>`                                                                                                                                                                                                      |
| `reviewChangeResolved`      |             | `CustomEvent<{ action: ReviewChangeAction; changeId?: string; pairedChangeId?: string; pageNumber?: number; remainingAddCount: number; remainingDelCount: number; }>`                                                      |
| `selectionFormattingChange` |             | `CustomEvent<{ available: boolean; tags: Record<"b" \| "i" \| "s" \| "sub" \| "sup" \| "u", LunarSelectionFormattingValue>; }>`                                                                                            |
| `selectionMenuAction`       |             | `CustomEvent<{ action: SelectionMenuAction; selectedText: string; targetId?: string; url?: string; }>`                                                                                                                     |
| `sourceCheckpointChange`    |             | `CustomEvent<{ action: "create" \| "undo" \| "redo"; checkpoint: HtmlSourceCheckpointDetail; history: HtmlSourceHistoryState; }>`                                                                                          |
| `sourceExportError`         |             | `CustomEvent<{ code: LunarSourceExportErrorCode \| "source-export-failed"; message: string; status?: LunarSourceSynchronizationStatus; diagnostics: readonly LunarSourceStateDiagnostic[]; }>`                             |
| `sourceStateChange`         |             | `CustomEvent<{ status: LunarSourceSynchronizationStatus; sourceVersion: LunarSourceVersion; sourceRevision: number; mapRevision: number; lastOperationId?: string; diagnostics: readonly LunarSourceStateDiagnostic[]; }>` |


## Methods

### `acceptAiEditPreview() => Promise<AiEditPreviewActionResult>`



#### Returns

Type: `Promise<AiEditPreviewActionResult>`



### `focusFirstRemainingChange() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `getAiContext(options?: CreateAiEditorContextOptions) => Promise<AiEditorContextResult>`



#### Parameters

| Name      | Type                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Description |
| --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| `options` | `{ selectionScope?: "document" \| "current"; nearbySiblingCount?: number; includeOutline?: boolean; maxOutlineItems?: number; maxContentCharacters?: number; includeDocumentEditCandidates?: boolean; maxDocumentEditCandidates?: number; includeDocumentStructure?: boolean; maxDocumentStructureBlocks?: number; includeDocumentMathCandidates?: boolean; retrievedChunkIds?: readonly string[]; literalReplacement?: { matchText: string; replacementText: string; }; literalFormatting?: { matchText: string; targetScope: AiLiteralFormattingTargetScope; addTags: readonly ("code" \| "b" \| "i" \| "mark" \| "s" \| "sub" \| "sup" \| "u")[]; removeTags: readonly ("code" \| "b" \| "i" \| "mark" \| "s" \| "sub" \| "sup" \| "u")[]; }; retrievalBaseVersion?: AiDocumentVersion; }` |             |

#### Returns

Type: `Promise<AiEditorContextResult>`



### `getAiEditPreview() => Promise<AiEditPreviewSnapshot>`



#### Returns

Type: `Promise<AiEditPreviewSnapshot>`



### `getAiRetrievalCatalog() => Promise<AiRetrievalCatalogResult>`



#### Returns

Type: `Promise<AiRetrievalCatalogResult>`



### `getHistoryState() => Promise<LunarHistoryState>`



#### Returns

Type: `Promise<LunarHistoryState>`



### `getHtml() => Promise<string>`



#### Returns

Type: `Promise<string>`



### `getRemainingChangeCount() => Promise<number>`



#### Returns

Type: `Promise<number>`



### `getSelectionFormattingState() => Promise<LunarSelectionFormattingState>`



#### Returns

Type: `Promise<LunarSelectionFormattingState>`



### `getSourceHistoryState() => Promise<HtmlSourceHistoryState>`



#### Returns

Type: `Promise<HtmlSourceHistoryState>`



### `getSourceState() => Promise<LunarSourceSnapshot | undefined>`



#### Returns

Type: `Promise<LunarSourceSnapshot>`



### `holdAiSelection() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `previewAiEditProposal(proposal: unknown, requestId: string) => Promise<CreateAiEditPreviewResult>`



#### Parameters

| Name        | Type      | Description |
| ----------- | --------- | ----------- |
| `proposal`  | `unknown` |             |
| `requestId` | `string`  |             |

#### Returns

Type: `Promise<CreateAiEditPreviewResult>`



### `redo() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `redoSourceCheckpoint() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `rejectAiEditPreview() => Promise<AiEditPreviewActionResult>`



#### Returns

Type: `Promise<AiEditPreviewActionResult>`



### `releaseAiSelection() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `restoreLastSynchronizedSource() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `revealAiEditNode(reference: AiEditNodeReference) => Promise<boolean>`



#### Parameters

| Name        | Type                                                                                                                                                                       | Description |
| ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| `reference` | `{ version: 1; nodeType: string; path: number[]; label: string; textHash: string; beforeHash: string; afterHash: string; documentHash: string; occurrenceCount: number; }` |             |

#### Returns

Type: `Promise<boolean>`



### `revealAiEditPreviewChange(operationId: string) => Promise<boolean>`



#### Parameters

| Name          | Type     | Description |
| ------------- | -------- | ----------- |
| `operationId` | `string` |             |

#### Returns

Type: `Promise<boolean>`



### `revealTarget(target: RichEditorNodeClickDetail) => Promise<boolean>`



#### Parameters

| Name     | Type                                                                                    | Description |
| -------- | --------------------------------------------------------------------------------------- | ----------- |
| `target` | `{ targetId?: string; targetPath?: RichEditorElementPathItem[]; targetText?: string; }` |             |

#### Returns

Type: `Promise<boolean>`



### `setEditorMode(mode: HtmlEditorMode) => Promise<boolean>`



#### Parameters

| Name   | Type                           | Description |
| ------ | ------------------------------ | ----------- |
| `mode` | `"rich" \| "raw" \| "preview"` |             |

#### Returns

Type: `Promise<boolean>`



### `toggleInlineFormatting(tagName: LunarSelectionFormattingTagName) => Promise<boolean>`



#### Parameters

| Name      | Type                                         | Description |
| --------- | -------------------------------------------- | ----------- |
| `tagName` | `"b" \| "i" \| "s" \| "sub" \| "sup" \| "u"` |             |

#### Returns

Type: `Promise<boolean>`



### `undo() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `undoSourceCheckpoint() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`




## Dependencies

### Depends on

- [wt-lunar-editor](../wt-lunar-editor)
- [wt-code-editor](../wt-code-editor)
- [wt-html-preview](../wt-html-preview)

### Graph
```mermaid
graph TD;
  wt-html-editor --> wt-lunar-editor
  wt-html-editor --> wt-code-editor
  wt-html-editor --> wt-html-preview
  style wt-html-editor fill:#f9f,stroke:#333,stroke-width:4px
```

----------------------------------------------

*Built with [StencilJS](https://stenciljs.com/)*
