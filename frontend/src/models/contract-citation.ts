import { searchApi } from '../services/search-api';
import type { ContractSourceLocation, LibraryAnswerSource } from '../types/search';
import { getHumanLoopPath } from './library-review';

type ContractCitationReference = { requestId: string; sourceId: string };

export type ContractCitation = {
  quote: string;
  section?: string;
  location?: ContractSourceLocation;
  page?: number;
  pdfVersion?: string;
  htmlVersion?: string;
  relatedQuotes: readonly string[];
};

export function getLibrarySourcePath(source: LibraryAnswerSource, requestId?: string) {
  const path = getHumanLoopPath(source.itemId);
  if (!requestId || source.match === 'name') return path;
  const fragment = new URLSearchParams({ requestId, citation: source.id });
  return `${path}#${fragment.toString()}`;
}

export function readContractCitationLink(hash: string): ContractCitationReference | undefined {
  const fragment = new URLSearchParams(hash.slice(1));
  const requestId = fragment.get('requestId');
  const sourceId = fragment.get('citation');
  if (requestId && requestId.length <= 128 && sourceId && sourceId.length <= 128) {
    return { requestId, sourceId };
  }
}

export function readRiskCitationLink(hash: string) {
  const fragment = new URLSearchParams(hash.slice(1));
  const evidenceId = fragment.get('riskEvidence');
  if (evidenceId !== null) return { evidenceId, version: fragment.get('version') ?? '' };
}

export async function resolveContractCitation(
  reference: ContractCitationReference,
  itemId: string,
  signal?: AbortSignal,
): Promise<ContractCitation | undefined> {
  const { messages } = await searchApi.forRequest(reference.requestId, signal);
  const message = messages.find(entry => entry.role === 'assistant' && entry.requestId === reference.requestId);
  const source = message?.sources?.find(entry => entry.id === reference.sourceId);
  if (source?.itemId !== itemId) return;
  const { page, pdfVersion } = source;
  if (page !== undefined && (!Number.isSafeInteger(page) || page < 1)) return;

  const relatedIds = new Set(message?.summary?.points.flatMap(point =>
    point.citationIds.includes(source.id) ? point.citationIds : [],
  ));
  const relatedQuotes = message?.sources?.flatMap(entry =>
    entry.id !== source.id && entry.itemId === itemId && relatedIds.has(entry.id) ? [entry.text] : [],
  ) ?? [];
  return {
    quote: source.text,
    section: source.section,
    location: source.location,
    relatedQuotes,
    ...(page === undefined ? { htmlVersion: source.htmlVersion } : { page, pdfVersion }),
  };
}

const headings = 'h1,h2,h3,h4,h5,h6';
const textBlocks = `${headings},p,div,li,td,th,blockquote,pre,section,article,dt,dd,tr,figcaption,caption`;
const ignored = '[hidden],[aria-hidden="true"],script,style,template,.review-change-actions,[data-html-editor-artifact],[data-conversion-critic-review-nav-ui]';

function normalize(text: string) {
  return text.normalize('NFKC').replace(/\s+/gu, '');
}

function highestMatches<T>(items: T[], score: (item: T) => number) {
  let highest = 0;
  let matches: T[] = [];
  for (const item of items) {
    const value = score(item);
    if (!value || value < highest) continue;
    if (value > highest) matches = [];
    highest = value;
    matches.push(item);
  }
  return matches;
}

function sourceTextNodes(root: HTMLElement) {
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode: node => {
      if (node instanceof Element && node.matches(ignored)) return NodeFilter.FILTER_REJECT;
      return node instanceof Text ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
    },
  });
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) nodes.push(node as Text);
  return nodes;
}

function sourceBlocks(root: HTMLElement) {
  const groups: { element: HTMLElement; nodes: Text[] }[] = [];
  for (const node of sourceTextNodes(root)) {
    const element = node.parentElement?.closest<HTMLElement>(textBlocks) ?? root;
    const block = root.contains(element) ? element : root;
    const previous = groups.at(-1);
    if (previous?.element === block) previous.nodes.push(node);
    else groups.push({ element: block, nodes: [node] });
  }
  let heading = '';
  return groups.flatMap(group => {
    const text = normalize(group.nodes.map(node => node.data).join(''));
    if (!text) return [];
    if (group.element.matches(headings)) heading = text;
    return [{ ...group, text, heading }];
  });
}

function findCitationBlock(root: HTMLElement, citation: ContractCitation, quote: string) {
  const section = normalize(citation.section ?? '');
  const blocks = sourceBlocks(root);
  const sectionExists = section && blocks.some(block => block.heading === section);
  const matches = blocks.flatMap((block, index) => block.text.includes(quote) ? [index] : []);
  const candidates = sectionExists ? matches.filter(index => blocks[index].heading === section) : matches;
  if (!candidates.length) return undefined;

  const { location } = citation;
  if (candidates.length === 1 && (!location || matches.length === location.matchCount)) {
    return blocks[candidates[0]];
  }
  const before = normalize(location?.before ?? '');
  const after = normalize(location?.after ?? '');
  const adjacent = highestMatches(candidates, index =>
    Number(Boolean(before && blocks[index - 1]?.text.endsWith(before))) +
    Number(Boolean(after && blocks[index + 1]?.text.startsWith(after))),
  );
  if (adjacent.length === 1) return blocks[adjacent[0]];

  const related = [...new Set(citation.relatedQuotes.map(normalize))].filter(text => text && text !== quote);
  const rowMatches = highestMatches(adjacent.length ? adjacent : candidates, index => {
    const row = blocks[index].element.closest('tr');
    if (!row || !root.contains(row)) return 0;
    const text = normalize(sourceTextNodes(row).map(node => node.data).join(''));
    return related.filter(other => text.includes(other)).length;
  });
  if (rowMatches.length === 1) return blocks[rowMatches[0]];

  if (location?.matchCount === matches.length && Number.isSafeInteger(location.occurrence) &&
      (adjacent.length || rowMatches.length || (!before && !after))) {
    const position = matches[location.occurrence];
    const confirmed = rowMatches.length ? rowMatches : adjacent.length ? adjacent : candidates;
    if (confirmed.includes(position)) return blocks[position];
  }
}

const graphemes = new Intl.Segmenter(undefined, { granularity: 'grapheme' });

function quoteOffsets(text: string, first: number, last: number) {
  let offset = 0;
  let start: number | undefined;
  for (const { segment, index } of graphemes.segment(text)) {
    const length = normalize(segment).length;
    if (!length) continue;
    if (offset === first) start = index;
    offset += length;
    if (offset >= last) {
      return start !== undefined && offset === last ? { start, end: index + segment.length } : undefined;
    }
  }
}

function textBoundary(nodes: Text[], offset: number, start: boolean) {
  for (const node of nodes) {
    if (start ? offset < node.length : offset <= node.length) return { node, offset };
    offset -= node.length;
  }
}

export function findContractCitationRange(root: HTMLElement, citation: ContractCitation) {
  const quote = normalize(citation.location?.quote || citation.quote);
  if (!quote) return undefined;
  const block = findCitationBlock(root, citation, quote);
  if (!block) return undefined;
  const index = block.text.indexOf(quote);
  if (block.text.indexOf(quote, index + 1) >= 0) return undefined;
  const rawText = block.nodes.map(node => node.data).join('');
  const offsets = quoteOffsets(rawText, index, index + quote.length);
  if (!offsets || normalize(rawText.slice(offsets.start, offsets.end)) !== quote) return undefined;
  const start = textBoundary(block.nodes, offsets.start, true);
  const end = textBoundary(block.nodes, offsets.end, false);
  if (!start || !end) return undefined;
  const range = root.ownerDocument.createRange();
  range.setStart(start.node, start.offset);
  range.setEnd(end.node, end.offset);
  return range;
}
