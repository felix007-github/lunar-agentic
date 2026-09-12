# Assistant

Reusable AI editing module for the shared `HtmlEditor`. It combines the assistant
panel shell, chat UI, context collection, retrieval, long-document summaries,
proposal preview, progress reporting, and accept/reject handling.

```tsx
const editorRef = useRef<HtmlEditorElement | null>(null);
import { Assistant, useAssistantState } from "@/components/Assistant";

const assistant = useAssistantState();

<HtmlEditor
  ref={editorRef}
  content={html}
  onAiEditPreviewChange={assistant.onPreviewChange}
/>
<Assistant
  editorRef={editorRef}
  editorMode={editorMode}
  documentId={documentId}
  preview={assistant.preview}
  onPreviewChange={assistant.onPreviewChange}
  onAccepted={handleAccepted}
/>
```

Pages remain responsible for layout, resizing, persistence, and deciding whether a
pending proposal blocks save. Custom AI and retrieval transports can be supplied
through the component props or created from the exports in `./ai`.
