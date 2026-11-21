import {
  createLunarEditor as createCoreEditor,
  type CreateLunarEditorOptions,
} from '@mache-hangar/lunar-editor-core/lunar-editor';
import type { AiEditPreviewSnapshot } from './plugins/ai';
import { createLunarAgentExtensions } from './plugins';
import { lunarSchema } from './runtime/schema';
import type { TableState } from '@mache-hangar/lunar-editor-react/extensions/table';

export type CreateLunarAgentEditorOptions = Omit<
  CreateLunarEditorOptions,
  'schema' | 'extensions'
> & {
  onAiEditPreviewChange?: (detail: AiEditPreviewSnapshot) => void;
  onTableStateChange?: (detail: TableState) => void;
};

/** Product composition is owned by this app. Other apps choose their own plugins. */
export function createLunarAgentEditor(
  mount: HTMLElement,
  options: CreateLunarAgentEditorOptions
) {
  return createCoreEditor(mount, {
    ...options,
    schema: lunarSchema,
    extensions: createLunarAgentExtensions(options.onAiEditPreviewChange, options.onTableStateChange),
  });
}
