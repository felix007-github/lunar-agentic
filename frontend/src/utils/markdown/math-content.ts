export type MathDisplay = "inline" | "block";

export type MathContentSegment =
  | { type: "text"; value: string }
  | { type: "math"; value: string; display: MathDisplay };

type MathDelimiter = {
  open: string;
  close: string;
  display: MathDisplay;
  singleDollar?: boolean;
};

const MATH_DELIMITERS: readonly MathDelimiter[] = [
  { open: "$$", close: "$$", display: "block" },
  { open: "\\[", close: "\\]", display: "block" },
  { open: "\\(", close: "\\)", display: "inline" },
  { open: "$", close: "$", display: "inline", singleDollar: true },
];

function isEscaped(value: string, index: number) {
  let backslashCount = 0;
  for (let cursor = index - 1; cursor >= 0 && value[cursor] === "\\"; cursor -= 1) {
    backslashCount += 1;
  }
  return backslashCount % 2 === 1;
}

function findClosingDelimiter(
  value: string,
  start: number,
  delimiter: MathDelimiter,
) {
  let cursor = start;
  while (cursor < value.length) {
    const index = value.indexOf(delimiter.close, cursor);
    if (index < 0) {
      return -1;
    }
    if (!isEscaped(value, index)) {
      return index;
    }
    cursor = index + delimiter.close.length;
  }
  return -1;
}

function isValidSingleDollarMath(
  value: string,
  openIndex: number,
  closeIndex: number,
) {
  const content = value.slice(openIndex + 1, closeIndex);
  const before = value[openIndex - 1] || "";
  const after = value[closeIndex + 1] || "";
  return Boolean(
    content &&
      !/^\s|\s$/.test(content) &&
      !/^\d+(?:[.,]\d+)?$/.test(content) &&
      !/[\p{L}\p{N}]$/u.test(before) &&
      !/^[\p{L}\p{N}]/u.test(after),
  );
}

function findNextMathSegment(value: string, start: number) {
  for (let index = start; index < value.length; index += 1) {
    for (const delimiter of MATH_DELIMITERS) {
      if (
        !value.startsWith(delimiter.open, index) ||
        isEscaped(value, index) ||
        (delimiter.singleDollar && value.startsWith("$$", index))
      ) {
        continue;
      }

      const contentStart = index + delimiter.open.length;
      const closeIndex = findClosingDelimiter(value, contentStart, delimiter);
      if (
        closeIndex < 0 ||
        (delimiter.singleDollar &&
          !isValidSingleDollarMath(value, index, closeIndex))
      ) {
        continue;
      }

      const latex = value.slice(contentStart, closeIndex).trim();
      if (!latex) {
        continue;
      }
      return {
        from: index,
        to: closeIndex + delimiter.close.length,
        latex,
        display: delimiter.display,
      };
    }
  }
  return undefined;
}

export function parseMathContent(value: string): readonly MathContentSegment[] {
  const segments: MathContentSegment[] = [];
  let cursor = 0;
  while (cursor < value.length) {
    const match = findNextMathSegment(value, cursor);
    if (!match) {
      segments.push({ type: "text", value: value.slice(cursor) });
      break;
    }
    if (match.from > cursor) {
      segments.push({ type: "text", value: value.slice(cursor, match.from) });
    }
    segments.push({
      type: "math",
      value: match.latex,
      display: match.display,
    });
    cursor = match.to;
  }
  return segments;
}
