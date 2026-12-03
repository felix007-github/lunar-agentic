import { LunarEditorController } from '../runtime/controllers/lunar-editor-controller';
import {
  forwardRef,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
} from 'react';
import {
  useController,
  useControllerEvents,
  useControllerProps,
} from '@mache-hangar/lunar-editor-react';
import { SelectionMenu } from './selection-menu';
import {
  lunarEvents,
  type LunarEditorApi,
  type LunarEditorProps,
} from './types';

export const LunarEditor = forwardRef<LunarEditorApi, LunarEditorProps>(
  function LunarEditor(props, ref) {
    const {
      content = '',
      sourceVersion,
      readonly = false,
      activePageNumber,
      scrollToPageToken,
      editorClass = 'rich-editor__document',
      showPageMarkers = false,
      className = '',
    } = props;
    const controller = useController(() =>
      Object.assign(new LunarEditorController(), {
        content,
        sourceVersion,
        readonly,
        activePageNumber,
        scrollToPageToken,
        editorClass,
        showPageMarkers,
      })
    );
    const host = useRef<HTMLDivElement>(null);
    const mount = useRef<HTMLDivElement>(null);
    useControllerEvents(controller, props, lunarEvents);
    useControllerProps(controller, {
      content,
      sourceVersion,
      readonly,
      activePageNumber,
      scrollToPageToken,
      editorClass,
      showPageMarkers,
    });
    useLayoutEffect(() => {
      controller.hostEl = host.current!;
      controller.mountEl = mount.current!;
      controller.connect();
      return () => controller.dispose();
    }, [controller]);
    useImperativeHandle(ref, () => controller, [controller]);
    return (
      <div
        ref={host}
        className={`lunar-editor-host rich-editor-host ${
          showPageMarkers ? 'lunar-editor-host--show-page-markers' : ''
        } ${className}`}
      >
        <div
          ref={mount}
          className="lunar-editor__mount"
          onClick={(event) => controller.handleEditorClick(event.nativeEvent)}
          onKeyUp={readonly ? undefined : controller.selectionMenuController.onEditorKeyUp}
          onMouseDown={readonly ? undefined : controller.selectionMenuController.onEditorMouseDown}
          onMouseUp={readonly ? undefined : controller.selectionMenuController.onEditorMouseUp}
        />
        {!readonly && (
          <SelectionMenu
            state={controller.selectionToolbar}
            onAction={(action) => controller.handleSelectionMenuAction(action)}
          />
        )}
      </div>
    );
  }
);
