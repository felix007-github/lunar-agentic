import type { SourceDocument } from '@mache-hangar/lunar-editor-core/source/model';
import { serializeLunarSourceHtml as serialize } from '@mache-hangar/lunar-editor-core/source/export';
import { lunarSchema } from '../schema/index';
export * from '@mache-hangar/lunar-editor-core/source';
export * from './review-compiler';
export const serializeLunarSourceHtml = (document: SourceDocument) =>
  serialize(document, lunarSchema);
