import { HtmlEditorController } from '../runtime/controllers/html-editor-controller';
import { EMPTY_LUNAR_HISTORY_STATE } from '@mache-hangar/lunar-editor-core/history';
import { EMPTY_TABLE_STATE } from '@mache-hangar/lunar-editor-react/extensions/table';
import {
  forwardRef,
  useCallback,
  useImperativeHandle,
  useLayoutEffect,
} from 'react';
import { createPortal } from 'react-dom';
import { CodeEditor } from '@mache-hangar/lunar-editor-react';
import {
  useController,
  useControllerEvents,
  useControllerProps,
} from '@mache-hangar/lunar-editor-react';
import { HtmlPreview } from './html-preview';
import { LunarEditor } from './lunar-editor';
import {
  htmlEvents,
  type CodeEditorApi,
  type HtmlEditorApi,
  type HtmlEditorProps,
  type HtmlPreviewApi,
  type LunarEditorApi,
} from './types';

export const HtmlEditor = forwardRef<HtmlEditorApi, HtmlEditorProps>(
  function HtmlEditor(props, ref) {
    const {
      content,
      activePageNumber,
      scrollToPageToken,
      richEditorClass = 'html-editor__document',
      showPageMarkers = false,
      showSectionTags = true,
      selectionMenuVisible = true,
      codeToolbarContainer,
      className = '',
    } = props;
    const controller = useController(() => {
      const editor = Object.assign(new HtmlEditorController(), {
        content,
        activePageNumber,
        scrollToPageToken,
        richEditorClass,
        showPageMarkers,
        showSectionTags,
        selectionMenuVisible,
      });
      editor.initialize();
      return editor;
    });
    useControllerEvents(controller, props, htmlEvents);
    useControllerProps(controller, {
      content,
      activePageNumber,
      scrollToPageToken,
      richEditorClass,
      showPageMarkers,
      showSectionTags,
      selectionMenuVisible,
    });
    useLayoutEffect(() => () => controller.dispose(), [controller]);
    useImperativeHandle(ref, () => controller, [controller]);
    const setRichEditor = useCallback(
      (editor: LunarEditorApi | null) => {
        controller.richEditorEl = editor ?? undefined;
      },
      [controller]
    );
    const setCodeEditor = useCallback(
      (editor: CodeEditorApi | null) => {
        controller.codeEditorEl = editor ?? undefined;
      },
      [controller]
    );
    const setPreviewEditor = useCallback(
      (editor: HtmlPreviewApi | null) => {
        controller.previewEditorEl = editor ?? undefined;
      },
      [controller]
    );
    const mode = controller.editorMode;
    const codeFormatButton = (
      <button
        className="html-editor__code-format"
        type="button"
        title="Format HTML (Shift+Alt+F)"
        disabled={
          controller.codeEditorBusy || controller.codeEditorFormatting
        }
        onClick={() => void controller.formatCodeEditor()}
      >
        {controller.codeEditorFormatting ? 'Formatting...' : 'Format'}
      </button>
    );
    return (
      <div
        className={`html-editor-host ${
          showSectionTags ? '' : 'html-editor-host--hide-section-tags'
        } ${
          selectionMenuVisible ? '' : 'html-editor-host--hide-selection-menu'
        } ${className}`}
        onKeyDown={(event) =>
          controller.handleSessionHistoryKeyDown(event.nativeEvent)
        }
      >
        {controller.sourceIssue ? (
          <div
            className="html-editor__source-alert"
            role="alert"
            aria-live="assertive"
          >
            <span className="html-editor__source-alert-icon" aria-hidden="true">
              !
            </span>
            <div className="html-editor__source-alert-copy">
              <strong>Rich changes cannot be exported</strong>
              <span>{controller.sourceIssue.message}</span>
            </div>
            <button
              className="html-editor__source-alert-action"
              type="button"
              onClick={() => void controller.confirmSourceRestore()}
            >
              Restore synced HTML
            </button>
          </div>
        ) : null}
        <div className="html-editor__body">
          <div
            className={`html-editor__pane html-editor__lunar ${
              mode === 'rich' ? 'html-editor__pane--active' : ''
            }`}
          >
            <LunarEditor
              ref={setRichEditor}
              content={controller.richEditorHtml}
              sourceVersion={controller.richSourceVersion}
              activePageNumber={activePageNumber}
              scrollToPageToken={scrollToPageToken}
              editorClass={richEditorClass}
              showPageMarkers={showPageMarkers}
              onHistoryStateChange={(detail) =>
                controller.historyStateChange.emit(
                  controller.editorMode === 'rich'
                    ? detail
                    : EMPTY_LUNAR_HISTORY_STATE
                )
              }
              onTableStateChange={(detail) => controller.tableStateChange.emit(
                controller.editorMode === 'rich' ? detail : EMPTY_TABLE_STATE
              )}
              onPageSectionClick={(detail) =>
                controller.pageSectionClick.emit(detail)
              }
              onReviewChangeResolved={(detail) =>
                controller.reviewChangeResolved.emit(detail)
              }
              onSelectionMenuAction={(detail) =>
                controller.selectionMenuAction.emit(detail)
              }
              onEditorNodeClick={(detail) =>
                controller.handleEditorNodeClick(detail)
              }
              onSourceStateChange={(detail) =>
                controller.handleSourceStateChange(detail)
              }
              onSourceExportError={(detail) =>
                controller.handleSourceExportError(detail)
              }
              onAiEditPreviewChange={(detail) =>
                controller.aiEditPreviewChange.emit(detail)
              }
              onSelectionFormattingChange={(detail) =>
                controller.selectionFormattingChange.emit(detail)
              }
            />
          </div>
          <div
            className={`html-editor__pane html-editor__code ${
              mode === 'raw' ? 'html-editor__pane--active' : ''
            }`}
          >
            {codeToolbarContainer ? (
              mode === 'raw' ? createPortal(codeFormatButton, codeToolbarContainer) : null
            ) : (
              <div className="html-editor__code-toolbar" contentEditable={false}>
                {codeFormatButton}
              </div>
            )}
            <CodeEditor
              ref={setCodeEditor}
              content={controller.codeEditorHtml}
              format={false}
              language="html"
            />
            {controller.codeEditorBusy ? (
              <div className="html-editor__loading" contentEditable={false}>
                <span>Rendering code editor...</span>
              </div>
            ) : null}
          </div>
          <div
            className={`html-editor__pane html-editor__preview ${
              mode === 'preview' ? 'html-editor__pane--active' : ''
            }`}
          >
            <HtmlPreview
              ref={setPreviewEditor}
              content={controller.previewHtml}
              activePageNumber={activePageNumber}
              scrollToPageToken={scrollToPageToken}
              showPageMarkers={showPageMarkers}
              onPageSectionClick={(detail) =>
                controller.pageSectionClick.emit(detail)
              }
            />
          </div>
        </div>
      </div>
    );
  }
);
