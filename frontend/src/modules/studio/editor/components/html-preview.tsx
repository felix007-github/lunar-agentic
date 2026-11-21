import { HtmlPreviewController } from '../runtime/controllers/html-preview-controller';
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
import {
  previewEvents,
  type HtmlPreviewApi,
  type HtmlPreviewProps,
} from './types';

export const HtmlPreview = forwardRef<HtmlPreviewApi, HtmlPreviewProps>(
  function HtmlPreview(props, ref) {
    const {
      content = '',
      activePageNumber,
      scrollToPageToken,
      showChangedText = true,
      showPageMarkers = false,
      className = '',
    } = props;
    const controller = useController(() =>
      Object.assign(new HtmlPreviewController(), {
        content,
        activePageNumber,
        scrollToPageToken,
        showChangedText,
        showPageMarkers,
      })
    );
    const document = useRef<HTMLDivElement>(null);
    useControllerEvents(controller, props, previewEvents);
    useControllerProps(controller, {
      content,
      activePageNumber,
      scrollToPageToken,
      showChangedText,
      showPageMarkers,
    });
    useLayoutEffect(() => {
      controller.documentEl = document.current ?? undefined;
      controller.afterRender();
    });
    useLayoutEffect(() => () => controller.dispose(), [controller]);
    useImperativeHandle(ref, () => controller, [controller]);
    return (
      <div className={`html-preview-host ${className}`}>
        {controller.content ? (
          <div
            ref={document}
            className={`html-preview__document ${
              showChangedText ? 'html-preview__document--show-changed-text' : ''
            } ${
              showPageMarkers ? 'html-preview__document--show-page-markers' : ''
            }`}
            onClick={(event) => controller.handleClick(event.nativeEvent)}
            dangerouslySetInnerHTML={{ __html: controller.getPreparedHtml() }}
          />
        ) : (
          <div className="html-preview__empty">No HTML preview</div>
        )}
      </div>
    );
  }
);
