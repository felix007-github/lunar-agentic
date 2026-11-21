import type { Fragment, Schema } from '@mache-hangar/lunar-editor-core/pm';
import * as core from '@mache-hangar/lunar-editor-core/schema';
import { lunarAgentSchema } from './profile';
export * from '@mache-hangar/lunar-editor-core/schema';
export { createLunarAgentSchema } from './profile';
export const lunarSchema = lunarAgentSchema;
export const projectLunarHtml = (
  html: string,
  revision = 0,
  schema: Schema = lunarAgentSchema
) => core.projectLunarHtml(html, revision, schema);
export const projectLunarSourceDocument = (
  document: Parameters<typeof core.projectLunarSourceDocument>[0],
  schema: Schema = lunarAgentSchema
) => core.projectLunarSourceDocument(document, schema);
export const parseLunarHtml = (html: string) =>
  core.parseLunarHtml(html, lunarAgentSchema);
export const serializeLunarFragment = (
  fragment: Fragment,
  options: core.SerializationOptions & { preservePageMarkers?: boolean } = {}
) =>
  core.serializeLunarFragment(fragment, {
    ...options,
    schema: options.schema ?? fragment.firstChild?.type.schema ?? lunarAgentSchema,
    purpose: options.preservePageMarkers ? 'mutation' : options.purpose,
  });
