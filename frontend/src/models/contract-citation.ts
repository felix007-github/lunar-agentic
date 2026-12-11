import { searchApi } from '../services/search-api';
import type { ContractSourceLocation, LibraryAnswerSource } from '../types/search';
import { getHumanLoopPath } from './library-review';

type ContractCitationReference = { requestId: string; sourceId: string };

export type ContractCitation = {
  quote: string;
  section?: string;
  location?: ContractSourceLocation;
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

export async function resolveContractCitation(
  reference: ContractCitationReference,
  itemId: string,
  signal?: AbortSignal,
): Promise<ContractCitation | undefined> {
  const { messages } = await searchApi.forRequest(reference.requestId, signal);
  const message = messages.find(entry => entry.role === 'assistant' && entry.requestId === reference.requestId);
  const source = message?.sources?.find(entry => entry.id === reference.sourceId);
  if (source?.itemId !== itemId) return;

  const relatedIds = new Set(message?.summary?.points.flatMap(point =>
    point.citationIds.includes(source.id) ? point.citationIds : [],
  ));
  const relatedQuotes = message?.sources?.flatMap(entry =>
    entry.id !== source.id && entry.itemId === itemId && relatedIds.has(entry.id) ? [entry.text] : [],
  ) ?? [];
  return { quote: source.text, section: source.section, location: source.location, relatedQuotes };
}

const headings = 'h1,h2,h3,h4,h5,h6';
const textBlocks = `${headings},p,div,li,td,th,blockquote,pre,section,article,dt,dd,tr,figcaption,caption`;
const hiddenBlocks = '[hidden],[aria-hidden="true"],.review-change-actions';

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

export function findContractCitationElement(root: HTMLElement, citation: ContractCitation) {
  const quote = normalize(citation.location?.quote || citation.quote);
  if (!quote) return undefined;
  const section = normalize(citation.section ?? '');
  const sectionHeadings: HTMLElement[] = [];
  let heading = '';
  const blocks = [...root.querySelectorAll<HTMLElement>(textBlocks)].flatMap(element => {
    if (element.closest(hiddenBlocks)) return [];
    const isHeading = element.matches(headings);
    if (!isHeading && element.querySelector(textBlocks)) return [];
    const text = normalize(element.textContent ?? '');
    if (isHeading) {
      heading = text;
      if (heading === section) sectionHeadings.push(element);
    }
    return text ? [{ element, text, heading }] : [];
  });
  const matches = blocks.flatMap((block, index) => block.text.includes(quote) ? [index] : []);
  const candidates = sectionHeadings.length ? matches.filter(index => blocks[index].heading === section) : matches;
  const headingFallback = sectionHeadings.length === 1 ? sectionHeadings[0] : undefined;
  if (!candidates.length) return headingFallback;

  const { location } = citation;
  if (candidates.length === 1 && (!location || matches.length === location.matchCount)) {
    return blocks[candidates[0]].element;
  }
  const before = normalize(location?.before ?? '');
  const after = normalize(location?.after ?? '');
  const adjacent = highestMatches(candidates, index =>
    Number(Boolean(before && blocks[index - 1]?.text.endsWith(before))) +
    Number(Boolean(after && blocks[index + 1]?.text.startsWith(after))),
  );
  if (adjacent.length === 1) return blocks[adjacent[0]].element;

  const related = [...new Set(citation.relatedQuotes.map(normalize))].filter(text => text && text !== quote);
  const rowMatches = highestMatches(adjacent.length ? adjacent : candidates, index => {
    const row = blocks[index].element.closest('tr');
    if (!row || !root.contains(row)) return 0;
    const text = normalize(row.textContent ?? '');
    return related.filter(other => text.includes(other)).length;
  });
  if (rowMatches.length === 1) return blocks[rowMatches[0]].element;

  if (location?.matchCount === matches.length && Number.isSafeInteger(location.occurrence) &&
      (adjacent.length || rowMatches.length || (!before && !after))) {
    const position = matches[location.occurrence];
    const confirmed = rowMatches.length ? rowMatches : adjacent.length ? adjacent : candidates;
    if (confirmed.includes(position)) return blocks[position].element;
  }
  return headingFallback;
}
