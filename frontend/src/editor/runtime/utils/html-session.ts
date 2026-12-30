import { HtmlEditorSession as CoreSession } from '@mache-hangar/lunar-editor-core/utils/html-session';
import { createHtmlEditorState, sanitizeHtml } from './html-handler';
import { serializeLunarSourceHtml } from '../source/index';
export class HtmlEditorSession extends CoreSession {
  constructor(html: string) {
    super(html, {
      prepareInput: createHtmlEditorState,
      normalizeInput: sanitizeHtml,
      serializeProjection: serializeLunarSourceHtml,
    });
  }
}
