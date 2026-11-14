import {
  createLunarEditor as createCoreEditor,
  type CreateLunarEditorOptions,
} from '@mache-hangar/lunar-editor-core/lunar-editor';
import type { AiEditPreviewSnapshot } from './plugins/ai';
import { createLunarAgentExtensions } from './plugins';
import { lunarSchema } from './runtime/schema';

export type CreateLunarAgentEditorOptions = Omit<
  CreateLunarEditorOptions,
  'schema' | 'extensions'
> & {
  onAiEditPreviewChange?: (detail: AiEditPreviewSnapshot) => void;
};

/** Product composition is owned by this app. Other apps choose their own plugins. */
export function createLunarAgentEditor(
  mount: HTMLElement,
  options: CreateLunarAgentEditorOptions
) {
  return createCoreEditor(mount, {
    ...options,
    schema: lunarSchema,
    extensions: createLunarAgentExtensions(options.onAiEditPreviewChange),
  });
}
