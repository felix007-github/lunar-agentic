import type { ModelOutput } from "../../llm/model-output.js";
import type { AiEditRequest } from "../../protocol/lunar-ai-edit-v1.js";

type InlineFormatTagName = Extract<
  ModelOutput,
  { kind: "format_selection" }
>["addTags"][number];

function inferFormattingSurrogate(
  selectedText: string,
  replacementText: string,
): InlineFormatTagName[] | undefined {
  const markdownWrappers: ReadonlyArray<readonly [
    prefix: string,
    suffix: string,
    tagName: InlineFormatTagName,
  ]> = [
    ["**", "**", "b"],
    ["__", "__", "b"],
    ["~~", "~~", "s"],
    ["==", "==", "mark"],
    ["`", "`", "code"],
    ["*", "*", "i"],
    ["_", "_", "i"],
  ];
  const tags: InlineFormatTagName[] = [];
  let inner = replacementText;
  while (inner !== selectedText) {
    const markdown = markdownWrappers.find(([prefix, suffix]) => (
      inner.startsWith(prefix) &&
      inner.endsWith(suffix) &&
      inner.length >= prefix.length + suffix.length
    ));
    if (markdown) {
      tags.push(markdown[2]);
      inner = inner.slice(markdown[0].length, -markdown[1].length);
      continue;
    }

    const html = /^<(b|strong|i|em|u|s|strike|mark|code|sup|sub)>([\s\S]*)<\/\1>$/i
      .exec(inner);
    if (!html) {
      return undefined;
    }
    const tagName = html[1]!.toLowerCase();
    tags.push(tagName === "strong"
      ? "b"
      : tagName === "em"
        ? "i"
        : tagName === "strike"
          ? "s"
          : tagName as InlineFormatTagName);
    inner = html[2]!;
  }
  return tags.length ? [...new Set(tags)] : undefined;
}

function instructionRequestsFormatting(instruction: string) {
  return /\b(?:bold(?:ed|ing)?|italic(?:ize|ise|ized|ised|izing|ising)?|underline(?:d|ing)?|strikethrough|strike[- ]?through|highlight(?:ed|ing)?|inline code|superscript|subscript)\b|加粗|粗体|斜体|下划线|删除线|高亮|行内代码|上标|下标/iu
    .test(instruction);
}

function instructionRequestsLiteralFormattingSyntax(instruction: string) {
  return /\b(?:literal(?:ly)?|verbatim|asterisks?|markdown\s+(?:markers?|syntax))\b|字面|原样|星号|Markdown\s*(?:标记|语法)/iu
    .test(instruction);
}

function looksLikeFormattingSurrogateAttempt(replacementText: string) {
  if (/<\/?[A-Za-z][^>]*>/.test(replacementText)) {
    return true;
  }
  const markdownWrappers = [
    "***",
    "___",
    "**",
    "__",
    "~~",
    "==",
    "`",
    "*",
    "_",
  ];
  return markdownWrappers.some((wrapper) => (
    replacementText.length >= wrapper.length * 2 &&
    replacementText.startsWith(wrapper) &&
    replacementText.endsWith(wrapper)
  ));
}

export function normalizeSelectionFormattingOutput(
  request: AiEditRequest,
  result: ModelOutput,
): ModelOutput {
  const selection = request.context.selection;
  if (
    result.kind !== "replace_selection" ||
    selection.kind !== "text" ||
    !instructionRequestsFormatting(request.instruction) ||
    instructionRequestsLiteralFormattingSyntax(request.instruction)
  ) {
    return result;
  }
  const addTags = inferFormattingSurrogate(
    selection.range.expectedText,
    result.replacementText,
  );
  if (addTags && !(addTags.includes("sup") && addTags.includes("sub"))) {
    return {
      kind: "format_selection",
      addTags,
      removeTags: [],
      summary: result.summary,
    };
  }
  if (
    addTags ||
    looksLikeFormattingSurrogateAttempt(result.replacementText)
  ) {
    return {
      kind: "message",
      message: "模型未返回可安全应用的选区格式变更，请重试。",
    };
  }
  return result;
}

export function tagsEqual(
  left: readonly InlineFormatTagName[],
  right: readonly InlineFormatTagName[],
) {
  return left.length === right.length &&
    left.every((tagName, index) => tagName === right[index]);
}
