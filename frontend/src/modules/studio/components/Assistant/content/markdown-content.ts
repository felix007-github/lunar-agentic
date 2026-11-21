import type { Root, RootContent } from "mdast";
import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import remend from "remend";
import { unified } from "unified";
import { parseMathContent, type MathContentSegment } from "./math-content";

type Formula = Extract<MathContentSegment, { type: "math" }>;
type SourceRange = { from: number; to: number };
const parser = unified().use(remarkParse).use(remarkGfm);
const literalNodes = new Set(["code", "inlineCode", "html", "link", "image", "definition"]);
const completeForDisplay = (markdown: string, streaming: boolean) =>
  streaming ? remend(markdown, { katex: false, inlineKatex: false }) : markdown;

function protectedRanges(text: string, streaming: boolean) {
  const ranges: SourceRange[] = [];
  const visit = (node: Root | RootContent) => {
    const from = node.position?.start.offset;
    const to = node.position?.end.offset;
    if (from !== undefined && to !== undefined) {
      if (literalNodes.has(node.type)) {
        ranges.push({ from, to });
        return;
      }
      // An unfinished inline code span is still a text node in CommonMark.
      // Keep its contents literal while remend closes it for display.
      if (streaming && node.type === "text") {
        for (let index = from; index < to; index++) {
          if (text[index] === "\\") { index++; continue; }
          if (text[index] === "`") {
            ranges.push({ from: index, to: text.length });
            break;
          }
        }
      }
    }
    if ("children" in node) node.children.forEach(visit);
  };
  visit(parser.parse(text) as Root);
  return ranges.sort((a, b) => a.from - b.from);
}

/** Preserve the editor's math delimiters before Markdown consumes escapes or underscores. */
export function prepareMessageMarkdown(text: string, streaming: boolean) {
  const formulas = new Map<string, Formula>();
  if (!text.includes("$") && !text.includes("\\(") && !text.includes("\\[")) {
    return { markdown: completeForDisplay(text, streaming), formulas };
  }
  let prefix = "ai-formula";
  while (text.includes(prefix)) prefix += "-";
  const replaceMath = (part: string) => parseMathContent(part).map((segment) => {
    if (segment.type === "text") return segment.value;
    const key = `${prefix}-${formulas.size}`;
    formulas.set(key, segment);
    return `\`${key}\``;
  }).join("");

  let cursor = 0;
  const parts: string[] = [];
  for (const range of protectedRanges(text, streaming)) {
    if (range.from < cursor) continue;
    parts.push(replaceMath(text.slice(cursor, range.from)), text.slice(range.from, range.to));
    cursor = range.to;
  }
  parts.push(replaceMath(text.slice(cursor)));
  const markdown = parts.join("");
  return {
    // This completed copy is only for rendering; Redux and persistence retain text verbatim.
    markdown: completeForDisplay(markdown, streaming),
    formulas,
  };
}
