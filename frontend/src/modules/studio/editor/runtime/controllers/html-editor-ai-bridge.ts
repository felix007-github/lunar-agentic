import type {
  AiEditNodeReference,
  AiEditPreviewActionResult,
  AiEditPreviewSnapshot,
  AiEditorContextResult,
  AiRetrievalCatalogResult,
  CreateAiEditPreviewResult,
  CreateAiEditorContextOptions,
} from '../../plugins/ai/index';
import type { HtmlEditorMode } from '../utils/types';
import type {
  RichEditorPort,
  RichEditorWithAiPreviewNavigation,
  RichEditorWithAiRetrieval,
} from './editor-ports';
const unavailableContext: AiEditorContextResult = {
  ok: false,
  code: 'source-state-unavailable',
  message: 'The Rich editor source state is not available.',
};
const unavailableRetrievalCatalog: AiRetrievalCatalogResult = {
  ok: false,
  code: 'source-state-unavailable',
  message: 'The Rich editor retrieval catalog is not available.',
};
function editingUnavailable(requestId: string): CreateAiEditPreviewResult {
  return {
    kind: 'rejected',
    code: 'source-state-not-synchronized',
    message: 'AI editing is only available in Rich mode.',
    requestId,
  };
}
function editingActionUnavailable(): AiEditPreviewActionResult {
  return {
    kind: 'rejected',
    code: 'source-state-not-synchronized',
    message: 'AI editing is only available in Rich mode.',
  };
}
export class HtmlEditorAiBridge {
  private readonly getMode: () => HtmlEditorMode;
  private readonly getRichEditor: () => RichEditorPort | undefined;
  constructor(
    getMode: () => HtmlEditorMode,
    getRichEditor: () => RichEditorPort | undefined
  ) {
    this.getMode = getMode;
    this.getRichEditor = getRichEditor;
  }
  async getContext(
    options: CreateAiEditorContextOptions
  ): Promise<AiEditorContextResult> {
    if (this.getMode() !== 'rich') {
      return {
        ok: false,
        code: 'source-not-synchronized',
        message: 'AI editing is only available in Rich mode.',
      };
    }
    return this.getRichEditor()?.getAiContext(options) || unavailableContext;
  }
  async getRetrievalCatalog(): Promise<AiRetrievalCatalogResult> {
    if (this.getMode() !== 'rich') {
      return {
        ok: false,
        code: 'source-not-synchronized',
        message: 'AI retrieval is only available in Rich mode.',
      };
    }
    return (
      (
        this.getRichEditor() as RichEditorWithAiRetrieval | undefined
      )?.getAiRetrievalCatalog?.() || unavailableRetrievalCatalog
    );
  }
  async holdSelection(): Promise<boolean> {
    return this.getMode() === 'rich'
      ? this.getRichEditor()?.holdAiSelection() || false
      : false;
  }
  async releaseSelection(): Promise<boolean> {
    return this.getRichEditor()?.releaseAiSelection() || false;
  }
  async previewProposal(
    proposal: unknown,
    requestId: string
  ): Promise<CreateAiEditPreviewResult> {
    if (this.getMode() !== 'rich') {
      return editingUnavailable(requestId);
    }
    return (
      this.getRichEditor()?.previewAiEditProposal(proposal, requestId) || {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: 'The Rich editor source state is not available.',
        requestId,
      }
    );
  }
  async getPreview(): Promise<AiEditPreviewSnapshot> {
    return this.getRichEditor()?.getAiEditPreview() || { stale: false };
  }
  async revealPreviewChange(operationId: string): Promise<boolean> {
    if (this.getMode() !== 'rich') {
      return false;
    }
    return (
      (await (
        this.getRichEditor() as RichEditorWithAiPreviewNavigation | undefined
      )?.revealAiEditPreviewChange?.(operationId)) || false
    );
  }
  async acceptPreview(): Promise<AiEditPreviewActionResult> {
    if (this.getMode() !== 'rich') {
      return editingActionUnavailable();
    }
    return (
      this.getRichEditor()?.acceptAiEditPreview() || {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: 'The Rich editor source state is not available.',
      }
    );
  }
  async revealNode(reference: AiEditNodeReference): Promise<boolean> {
    if (this.getMode() !== 'rich') return false;
    return (
      (await (
        this.getRichEditor() as RichEditorWithAiPreviewNavigation | undefined
      )?.revealAiEditNode?.(reference)) || false
    );
  }
  async rejectPreview(): Promise<AiEditPreviewActionResult> {
    return this.getRichEditor()?.rejectAiEditPreview() || { kind: 'missing' };
  }
}
