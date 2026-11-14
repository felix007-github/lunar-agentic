import { createEditorSchema } from '@mache-hangar/lunar-editor-core/schema';
import { createLunarAgentExtensions } from '../../plugins';
export function createLunarAgentSchema() {
  return createEditorSchema({}, createLunarAgentExtensions());
}
export const lunarAgentSchema = createLunarAgentSchema();
