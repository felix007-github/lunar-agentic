import { cleanChangePresentationStyles } from './review-dom';
import type {
  HtmlToken,
  HtmlInsertion,
  HtmlEditorState,
  RevisionChangeJump,
} from './types';

const sensitiveTextTags = new Set(['script', 'pre', 'textarea']);
const pageNumberCommentPattern = /<!--\s*page_number\s*:\s*\d+\s*-->/g;
const pageNumberCommentCapturePattern = /<!--\s*page_number\s*:\s*(\d+)\s*-->/g;
const dataPsElementPattern =
  /<[a-zA-Z][\w:-]*\b(?=[^>]*\bdata-ps\s*=\s*["'](\d+)["'])[^>]*>/g;
const editorArtifactSelector = '[data-html-editor-artifact]';

function stripScriptTags(html: string) {
  return html
    .replace(/<script\b[^>]*(?:\/>|>[\s\S]*?(?:<\/script\s*>|$))/gi, '')
    .replace(/<\/script\s*>/gi, '');
}

function stripEditorNavArtifacts(html: string) {
  return html.replace(
    /<([a-zA-Z][\w:-]*)\b(?=[^>]*\sdata-conversion-critic-review-nav-ui(?:\s*=\s*("[^"]*"|'[^']*'|[^\s>]+))?)[^>]*(?:\/>|>[\s\S]*?<\/\1\s*>)/gi,
    ''
  );
}

function getHtmlTagInfo(value: string): HtmlToken {
  const match = value.match(
    /^<\s*(\/?)\s*([a-zA-Z][\w:-]*)\b[\s\S]*?(\/?)\s*>$/
  );
  if (
    !match ||
    value.startsWith('<!--') ||
    value.startsWith('<!') ||
    value.startsWith('<?')
  ) {
    return { type: 'tag', value, closing: false, selfClosing: false };
  }

  return {
    type: 'tag',
    value,
    name: match[2].toLowerCase(),
    closing: Boolean(match[1]),
    selfClosing: Boolean(match[3]) || /\/>$/.test(value),
  };
}

function tokenizeHtml(html: string): HtmlToken[] {
  const tokens: HtmlToken[] = [];
  const tagPattern =
    /(<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<\/?[^>]+>)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tagPattern.exec(html))) {
    if (match.index > lastIndex) {
      tokens.push({ type: 'text', value: html.slice(lastIndex, match.index) });
    }
    tokens.push(getHtmlTagInfo(match[0]));
    lastIndex = tagPattern.lastIndex;
  }

  if (lastIndex < html.length) {
    tokens.push({ type: 'text', value: html.slice(lastIndex) });
  }

  return tokens;
}

function normalizeTextToken(tokens: HtmlToken[], index: number) {
  const token = tokens[index];
  if (token.type !== 'text' || !/[\r\n]/.test(token.value)) {
    return token.value;
  }

  if (/^[\t\n\r ]+$/.test(token.value)) {
    return '';
  }

  let value = token.value
    .replace(/[ \t]*[\r\n]+[ \t]*/g, ' ')
    .replace(/ {2,}/g, ' ');
  let previous: HtmlToken | undefined;
  for (let current = index - 1; current >= 0; current--) {
    if (tokens[current].value) {
      previous = tokens[current];
      break;
    }
  }

  let next: HtmlToken | undefined;
  for (let current = index + 1; current < tokens.length; current++) {
    if (tokens[current].value) {
      next = tokens[current];
      break;
    }
  }

  if (previous?.type !== 'text' && previous?.closing !== true) {
    value = value.trimStart();
  }
  if (next?.type !== 'text' && next?.closing === true) {
    value = value.trimEnd();
  }

  return value;
}

function normalizeHtmlTextWhitespace(html: string) {
  const tokens = tokenizeHtml(html);
  const sensitiveStack: string[] = [];

  return tokens
    .map((token, index) => {
      if (token.type === 'text') {
        return sensitiveStack.length
          ? token.value
          : normalizeTextToken(tokens, index);
      }

      if (token.name && sensitiveTextTags.has(token.name)) {
        if (token.closing) {
          const stackIndex = sensitiveStack.lastIndexOf(token.name);
          if (stackIndex >= 0) {
            sensitiveStack.splice(stackIndex, 1);
          }
        } else if (!token.selfClosing) {
          sensitiveStack.push(token.name);
        }
      }

      return token.value;
    })
    .join('');
}

function getDataPsPageNumberInsertions(
  html: string,
  existingPageNumbers: ReadonlySet<number> = new Set()
): HtmlInsertion[] {
  const insertions: HtmlInsertion[] = [];
  let currentPageIndex: number | undefined;
  let pageNumberOffset: number | undefined;
  const insertedPageNumbers = new Set(existingPageNumbers);

  for (const match of html.matchAll(dataPsElementPattern)) {
    const pageIndex = Number(match[1]);
    if (!Number.isInteger(pageIndex) || match.index === undefined) {
      continue;
    }

    pageNumberOffset ??= pageIndex === 0 ? 1 : 0;
    if (pageIndex === currentPageIndex) {
      continue;
    }

    const pageNumber = pageIndex + pageNumberOffset;
    if (pageNumber < 1 || insertedPageNumbers.has(pageNumber)) {
      continue;
    }

    insertions.push({
      index: match.index,
      value: `<!-- page_number: ${pageNumber} -->`,
    });
    currentPageIndex = pageIndex;
    insertedPageNumbers.add(pageNumber);
  }

  return insertions;
}

function applyHtmlInsertions(html: string, insertions: HtmlInsertion[]) {
  let result = '';
  let lastIndex = 0;
  for (const insertion of insertions) {
    result += html.slice(lastIndex, insertion.index);
    result += insertion.value;
    lastIndex = insertion.index;
  }

  return result + html.slice(lastIndex);
}

function countHtmlTag(html: string, tagName: 'add' | 'del') {
  return (html.match(new RegExp(`<\\s*${tagName}(?:\\s|>)`, 'gi')) || [])
    .length;
}

export function sanitizeHtml(html: string) {
  return stripEditorNavArtifacts(stripScriptTags(html))
    .replace(/\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, '')
    .replace(
      /\s(href|src)\s*=\s*("[^"]*javascript:[^"]*"|'[^']*javascript:[^']*'|[^\s>]*javascript:[^\s>]*)/gi,
      ''
    );
}

export function extractBodyHtml(html: string) {
  return html.match(/<body\b[^>]*>([\s\S]*?)<\/body\s*>/i)?.[1] ?? html;
}

export function normalizeHtmlFragment(html: string) {
  return cleanChangePresentationStyles(normalizeHtmlTextWhitespace(html));
}

export function addPageNumberCommentsByDataPs(html: string) {
  const htmlWithoutExistingPageNumbers = html.replace(
    pageNumberCommentPattern,
    ''
  );
  const insertions = getDataPsPageNumberInsertions(
    htmlWithoutExistingPageNumbers
  );

  return insertions.length
    ? applyHtmlInsertions(htmlWithoutExistingPageNumbers, insertions)
    : htmlWithoutExistingPageNumbers;
}

export function stripEditorArtifacts(
  html: string,
  options: { preservePageMarkers?: boolean } = {}
) {
  const template = document.createElement('template');
  template.innerHTML = html;
  template.content
    .querySelectorAll(
      `${editorArtifactSelector}, .review-change-actions, [data-conversion-critic-review-nav-ui]`
    )
    .forEach((element) => {
      element.remove();
    });
  template.content
    .querySelectorAll<HTMLElement>('.review-change--block')
    .forEach((element) => {
      element.classList.remove('review-change--block');
      if (!element.getAttribute('class')?.trim()) {
        element.removeAttribute('class');
      }
    });
  if (!options.preservePageMarkers) {
    template.content
      .querySelectorAll<HTMLElement>('.html-page-section')
      .forEach((element) => {
        const pageNumber =
          element.dataset.pageNumber ||
          element.id.replace('html-page-section-', '');
        if (!pageNumber) {
          element.remove();
          return;
        }

        let sibling = element.previousSibling;
        while (
          sibling?.nodeType === Node.TEXT_NODE &&
          !sibling.textContent?.trim()
        ) {
          sibling = sibling.previousSibling;
        }

        if (
          sibling?.nodeType === Node.COMMENT_NODE &&
          new RegExp(`^\\s*page_number:\\s*${pageNumber}\\s*$`).test(
            sibling.textContent || ''
          )
        ) {
          element.remove();
          return;
        }

        element.replaceWith(
          document.createComment(` page_number: ${pageNumber} `)
        );
      });
  }

  return normalizeHtmlFragment(template.innerHTML);
}

export function countRemainingChangeTags(html: string) {
  const parser = new DOMParser();
  const document = parser.parseFromString(sanitizeHtml(html), 'text/html');
  document
    .querySelectorAll('.html-page-section, .review-change-actions')
    .forEach((element) => {
      element.remove();
    });

  return document.querySelectorAll('add, del').length;
}

export function createHtmlEditorState(html: string): HtmlEditorState {
  const documentHtml = sanitizeHtml(html);
  const safeHtml = extractBodyHtml(documentHtml);
  const htmlWithPageNumberComments = addPageNumberCommentsByDataPs(safeHtml);
  const htmlWithPageMarkers = htmlWithPageNumberComments.replace(
    pageNumberCommentCapturePattern,
    (_marker, pageNumber: string) =>
      `<!-- page_number: ${pageNumber} --><div id="html-page-section-${pageNumber}" class="html-page-section html-page-marker" data-page-number="${pageNumber}" contenteditable="false">Page ${pageNumber}</div>`
  );

  return {
    documentHtml,
    editorHtml: htmlWithPageMarkers,
  };
}

export function findChangedPagesInHtml(html: string): RevisionChangeJump[] {
  const htmlWithPageNumberComments = addPageNumberCommentsByDataPs(
    sanitizeHtml(html)
  );
  const matches = Array.from(
    htmlWithPageNumberComments.matchAll(pageNumberCommentCapturePattern)
  );

  return matches
    .map((match, index) => {
      const pageNumber = Number(match[1]);
      const start = match.index || 0;
      const end =
        matches[index + 1]?.index ?? htmlWithPageNumberComments.length;
      const pageHtml = htmlWithPageNumberComments.slice(start, end);
      const addCount = countHtmlTag(pageHtml, 'add');
      const delCount = countHtmlTag(pageHtml, 'del');

      return {
        id: `review-html-${pageNumber}`,
        page_number: pageNumber,
        add_count: addCount,
        del_count: delCount,
      };
    })
    .filter((item) => item.add_count > 0 || item.del_count > 0);
}
