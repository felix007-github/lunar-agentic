import type { AiUpsertSummaryOperation } from './protocol';

export const AI_SUMMARY_TEMPLATE_ID = 'document-summary-v1' as const;

function escapeHtml(value: string) {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function createAiSummaryTemplateHtml(
  value: AiUpsertSummaryOperation['value'],
) {
  const points = value.keyPoints
    .map((point) => `<li><p>${escapeHtml(point)}</p></li>`)
    .join('');
  return [
    '<section class="document-summary" data-content-type="ai-summary"',
    ` data-template-id="${AI_SUMMARY_TEMPLATE_ID}" data-template-version="1">`,
    `<h2 class="document-summary__title">${escapeHtml(value.title)}</h2>`,
    `<p class="document-summary__overview">${escapeHtml(value.overview)}</p>`,
    '<h3 class="document-summary__key-points-title">Key points</h3>',
    `<ul class="document-summary__key-points">${points}</ul>`,
    '</section>',
  ].join('');
}
