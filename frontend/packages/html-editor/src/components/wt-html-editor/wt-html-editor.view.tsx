import { h, Host } from '@stencil/core';
import type { LunarHistoryState } from '../wt-lunar-editor/core/history';
import type {
  HtmlEditorMode,
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  SelectionMenuActionDetail,
  LunarSourceVersion,
} from '../../utils/types';
import type {
  AiEditPreviewSnapshot,
} from '../wt-lunar-editor/core/ai';
import type {
  LunarSourceExportErrorDetail,
  LunarSourceStatusDetail,
} from '../wt-lunar-editor/core/source';
import type {
  LunarSelectionFormattingState,
} from '../wt-lunar-editor/core/selection/selection-formatting';

export type HtmlEditorViewOptions = {
  editorMode: HtmlEditorMode;
  showSectionTags: boolean;
  selectionMenuVisible: boolean;
  sourceIssue?: LunarSourceExportErrorDetail;
  richEditorHtml: string;
  richSourceVersion: LunarSourceVersion;
  codeEditorHtml: string;
  previewHtml: string;
  activePageNumber?: number;
  scrollToPageToken?: number;
  richEditorClass: string;
  showPageMarkers: boolean;
  codeEditorBusy: boolean;
  codeEditorFormatting: boolean;
  setRichEditor: (editor: HTMLWtLunarEditorElement) => void;
  setCodeEditor: (editor: HTMLWtCodeEditorElement) => void;
  setPreviewEditor: (editor: HTMLWtHtmlPreviewElement) => void;
  onHistoryKeyDown: (event: KeyboardEvent) => void;
  onHistoryStateChange: (detail: LunarHistoryState) => void;
  onRestoreSource: () => void;
  onFormatCode: () => void;
  onPageSectionClick: (pageNumber: number) => void;
  onReviewChangeResolved: (detail: ReviewChangeResolvedDetail) => void;
  onSelectionMenuAction: (detail: SelectionMenuActionDetail) => void;
  onEditorNodeClick: (event: CustomEvent<RichEditorNodeClickDetail>) => void;
  onSourceStateChange: (event: CustomEvent<LunarSourceStatusDetail>) => void;
  onSourceExportError: (
    event: CustomEvent<LunarSourceExportErrorDetail>,
  ) => void;
  onAiEditPreviewChange: (detail: AiEditPreviewSnapshot) => void;
  onSelectionFormattingChange: (
    detail: LunarSelectionFormattingState,
  ) => void;
};

function stopAndForward<T>(event: CustomEvent<T>, forward: (detail: T) => void) {
  event.stopPropagation();
  forward(event.detail);
}

export function renderHtmlEditorView(options: HtmlEditorViewOptions) {
  return (
    <Host
      class={{
        'html-editor-host': true,
        'html-editor-host--hide-section-tags': !options.showSectionTags,
        'html-editor-host--hide-selection-menu': !options.selectionMenuVisible,
      }}
      onKeyDown={options.onHistoryKeyDown}
    >
      {options.sourceIssue ? (
        <div
          class="html-editor__source-alert"
          role="alert"
          aria-live="assertive"
        >
          <span class="html-editor__source-alert-icon" aria-hidden="true">
            !
          </span>
          <div class="html-editor__source-alert-copy">
            <strong>Rich changes cannot be exported</strong>
            <span>{options.sourceIssue.message}</span>
          </div>
          <button
            class="html-editor__source-alert-action"
            type="button"
            onClick={options.onRestoreSource}
          >
            Restore synced HTML
          </button>
        </div>
      ) : null}
      <div class="html-editor__body">
        <div
          class={{
            'html-editor__pane': true,
            'html-editor__lunar': true,
            'html-editor__pane--active': options.editorMode === 'rich',
          }}
        >
          <wt-lunar-editor
            ref={el => options.setRichEditor(el as HTMLWtLunarEditorElement)}
            content={options.richEditorHtml}
            sourceVersion={options.richSourceVersion}
            activePageNumber={options.activePageNumber}
            scrollToPageToken={options.scrollToPageToken}
            editorClass={options.richEditorClass}
            showPageMarkers={options.showPageMarkers}
            onHistoryStateChange={(event: CustomEvent<LunarHistoryState>) =>
              stopAndForward(event, options.onHistoryStateChange)
            }
            onPageSectionClick={(event: CustomEvent<number>) =>
              stopAndForward(event, options.onPageSectionClick)
            }
            onReviewChangeResolved={(
              event: CustomEvent<ReviewChangeResolvedDetail>,
            ) => stopAndForward(event, options.onReviewChangeResolved)}
            onSelectionMenuAction={(
              event: CustomEvent<SelectionMenuActionDetail>,
            ) => stopAndForward(event, options.onSelectionMenuAction)}
            onEditorNodeClick={options.onEditorNodeClick}
            onSourceStateChange={options.onSourceStateChange}
            onSourceExportError={options.onSourceExportError}
            onAiEditPreviewChange={(
              event: CustomEvent<AiEditPreviewSnapshot>,
            ) => stopAndForward(event, options.onAiEditPreviewChange)}
            onSelectionFormattingChange={(
              event: CustomEvent<LunarSelectionFormattingState>,
            ) => stopAndForward(
              event,
              options.onSelectionFormattingChange,
            )}
          />
        </div>
        <div
          class={{
            'html-editor__pane': true,
            'html-editor__code': true,
            'html-editor__pane--active': options.editorMode === 'raw',
          }}
        >
          <div class="html-editor__code-toolbar" contentEditable={false}>
            <button
              class="html-editor__code-format"
              type="button"
              title="Format HTML (Shift+Alt+F)"
              disabled={options.codeEditorBusy || options.codeEditorFormatting}
              onClick={options.onFormatCode}
            >
              {options.codeEditorFormatting ? 'Formatting...' : 'Format'}
            </button>
          </div>
          <wt-code-editor
            ref={el => options.setCodeEditor(el as HTMLWtCodeEditorElement)}
            content={options.codeEditorHtml}
            format={false}
            language="html"
          />
          {options.codeEditorBusy ? (
            <div class="html-editor__loading" contentEditable={false}>
              <span>Rendering code editor...</span>
            </div>
          ) : null}
        </div>
        <div
          class={{
            'html-editor__pane': true,
            'html-editor__preview': true,
            'html-editor__pane--active': options.editorMode === 'preview',
          }}
        >
          <wt-html-preview
            ref={el => options.setPreviewEditor(el as HTMLWtHtmlPreviewElement)}
            content={options.previewHtml}
            activePageNumber={options.activePageNumber}
            scrollToPageToken={options.scrollToPageToken}
            showPageMarkers={options.showPageMarkers}
            onPageSectionClick={(event: CustomEvent<number>) =>
              stopAndForward(event, options.onPageSectionClick)
            }
          />
        </div>
      </div>
    </Host>
  );
}
