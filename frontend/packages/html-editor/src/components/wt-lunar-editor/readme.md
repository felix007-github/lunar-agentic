# wt-lunar-editor



<!-- Auto Generated Below -->


## Properties

| Property            | Attribute              | Description | Type                                        | Default                   |
| ------------------- | ---------------------- | ----------- | ------------------------------------------- | ------------------------- |
| `activePageNumber`  | `active-page-number`   |             | `number`                                    | `undefined`               |
| `content`           | `content`              |             | `string`                                    | `''`                      |
| `editorClass`       | `editor-class`         |             | `string`                                    | `'rich-editor__document'` |
| `readonly`          | `readonly`             |             | `boolean`                                   | `false`                   |
| `scrollToPageToken` | `scroll-to-page-token` |             | `number`                                    | `undefined`               |
| `showPageMarkers`   | `show-page-markers`    |             | `boolean`                                   | `false`                   |
| `sourceVersion`     | --                     |             | `{ generation: number; revision: number; }` | `undefined`               |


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
| `sourceExportError`         |             | `CustomEvent<{ code: LunarSourceExportErrorCode \| "source-export-failed"; message: string; status?: LunarSourceSynchronizationStatus; diagnostics: readonly LunarSourceStateDiagnostic[]; }>`                             |
| `sourceStateChange`         |             | `CustomEvent<{ status: LunarSourceSynchronizationStatus; sourceVersion: LunarSourceVersion; sourceRevision: number; mapRevision: number; lastOperationId?: string; diagnostics: readonly LunarSourceStateDiagnostic[]; }>` |


## Methods

### `acceptAiEditPreview() => Promise<AiEditPreviewActionResult>`



#### Returns

Type: `Promise<AiEditPreviewActionResult>`



### `countRemainingChangeTags() => Promise<number>`



#### Returns

Type: `Promise<number>`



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



### `getCurrentRevealTarget() => Promise<RichEditorNodeClickDetail>`



#### Returns

Type: `Promise<RichEditorNodeClickDetail>`



### `getHistoryState() => Promise<LunarHistoryState>`



#### Returns

Type: `Promise<LunarHistoryState>`



### `getHtml() => Promise<string>`



#### Returns

Type: `Promise<string>`



### `getScrollPosition() => Promise<EditorScrollPosition>`



#### Returns

Type: `Promise<EditorScrollPosition>`



### `getSelectionFormattingState() => Promise<LunarSelectionFormattingState>`



#### Returns

Type: `Promise<LunarSelectionFormattingState>`



### `getSourceCommit() => Promise<LunarSourceCommit | undefined>`



#### Returns

Type: `Promise<LunarSourceCommit>`



### `getSourceState() => Promise<LunarSourceSnapshot | undefined>`



#### Returns

Type: `Promise<LunarSourceSnapshot>`



### `holdAiSelection() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `isChanged() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `markClean() => Promise<void>`



#### Returns

Type: `Promise<void>`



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



### `rejectAiEditPreview() => Promise<AiEditPreviewActionResult>`



#### Returns

Type: `Promise<AiEditPreviewActionResult>`



### `releaseAiSelection() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `restoreLastSynchronizedSource() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `restoreScrollPosition(position: EditorScrollPosition) => Promise<void>`



#### Parameters

| Name       | Type                                                                                            | Description |
| ---------- | ----------------------------------------------------------------------------------------------- | ----------- |
| `position` | `{ anchorId?: string; anchorOffset?: number; left?: number; top?: number; topRatio?: number; }` |             |

#### Returns

Type: `Promise<void>`



### `revealActivePage() => Promise<void>`



#### Returns

Type: `Promise<void>`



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



### `setHtml(value: string) => Promise<void>`



#### Parameters

| Name    | Type     | Description |
| ------- | -------- | ----------- |
| `value` | `string` |             |

#### Returns

Type: `Promise<void>`



### `setSourceInput(value: string, sourceVersion: LunarSourceVersion) => Promise<void>`



#### Parameters

| Name            | Type                                        | Description |
| --------------- | ------------------------------------------- | ----------- |
| `value`         | `string`                                    |             |
| `sourceVersion` | `{ generation: number; revision: number; }` |             |

#### Returns

Type: `Promise<void>`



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




## Dependencies

### Used by

 - [wt-html-editor](../wt-html-editor)

### Graph
```mermaid
graph TD;
  wt-html-editor --> wt-lunar-editor
  style wt-lunar-editor fill:#f9f,stroke:#333,stroke-width:4px
```

----------------------------------------------

*Built with [StencilJS](https://stenciljs.com/)*
