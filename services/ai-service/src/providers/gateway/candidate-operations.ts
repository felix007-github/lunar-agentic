import { randomUUID } from "node:crypto";
import type { ModelOutput } from "../../llm/model-output.js";
import {
  AI_MAX_EDIT_OPERATIONS,
  type AiEditProposal,
  type AiEditRequest,
} from "../../protocol/lunar-ai-edit-v1.js";

type DocumentCandidate = NonNullable<
  AiEditRequest["context"]["editCandidates"]
>[number];

export type LiteralCandidateMatch = {
  candidate: DocumentCandidate;
  from: number;
  to: number;
};

type ProposalOperation = AiEditProposal["operations"][number];
type BatchModelOutput = Extract<ModelOutput, { kind: "edit_batch" }>;

export type BatchOperationResolution =
  | { kind: "operations"; operations: ProposalOperation[] }
  | { kind: "message"; message: string };

export function collectLiteralCandidateMatches(
  candidates: readonly DocumentCandidate[],
  matchText: string,
) {
  const matches: LiteralCandidateMatch[] = [];
  const targetIds = new Set<string>();

  for (const candidate of candidates) {
    let searchFrom = 0;
    while (searchFrom <= candidate.text.length - matchText.length) {
      const relativeFrom = candidate.text.indexOf(matchText, searchFrom);
      if (relativeFrom < 0) {
        break;
      }
      const from = candidate.target.from + relativeFrom;
      const to = from + matchText.length;
      const targetId = JSON.stringify([candidate.target.sourceKey, from, to]);
      if (!targetIds.has(targetId)) {
        targetIds.add(targetId);
        matches.push({ candidate, from, to });
        if (matches.length > AI_MAX_EDIT_OPERATIONS) {
          return matches;
        }
      }
      searchFrom = relativeFrom + matchText.length;
    }
  }

  return matches;
}

export function hasOverlappingMatches(
  matches: readonly LiteralCandidateMatch[],
) {
  const matchesBySourceKey = new Map<string, LiteralCandidateMatch[]>();
  for (const match of matches) {
    const current = matchesBySourceKey.get(match.candidate.target.sourceKey) || [];
    current.push(match);
    matchesBySourceKey.set(match.candidate.target.sourceKey, current);
  }
  return Array.from(matchesBySourceKey.values()).some((current) => {
    current.sort((left, right) => left.from - right.from || left.to - right.to);
    return current.some((match, index) => (
      index > 0 && match.from < current[index - 1]!.to
    ));
  });
}

export function resolveBatchOperations(
  request: AiEditRequest,
  result: BatchModelOutput,
): BatchOperationResolution {
  if (
    request.context.selection.kind !== "none" &&
    request.context.selection.kind !== "node"
  ) {
    return {
      kind: "message",
      message: "当前存在明确选区，不能执行选区外的组合修改。",
    };
  }
  if (
    request.context.selection.kind === "node" &&
    request.context.editCandidatesTruncated !== false
  ) {
    return {
      kind: "message",
      message: "所选节点的可编辑子节点不完整，不能生成部分批量修改。",
    };
  }
  if (result.edits.length > AI_MAX_EDIT_OPERATIONS) {
    return {
      kind: "message",
      message: `组合修改超过 ${AI_MAX_EDIT_OPERATIONS} 项，请拆分指令。`,
    };
  }
  const hasFormatEdits = result.edits.some(
    (edit) => edit.kind === "format_candidate",
  );
  if (
    hasFormatEdits &&
    result.edits.some((edit) => edit.kind !== "format_candidate")
  ) {
    return {
      kind: "message",
      message: "组合格式修改不能与文本替换或公式修改混在同一批中。",
    };
  }
  if (
    hasFormatEdits &&
    !request.allowedOperations.includes("format_selection")
  ) {
    return {
      kind: "message",
      message: "当前客户端不支持批量行内格式修改，请升级编辑器后重试。",
    };
  }

  const candidates = request.context.editCandidates ?? [];
  const mathCandidates = request.context.mathEditCandidates ?? [];
  const operations: ProposalOperation[] = [];
  const targetIds = new Set<string>();

  for (const edit of result.edits) {
    if (edit.kind === "replace_candidate") {
      const candidate = candidates.find(
        (value) => value.candidateId === edit.candidateId,
      );
      if (!candidate) {
        return {
          kind: "message",
          message: "组合修改中的文本候选不存在或已失效，整批修改未生成。",
        };
      }
      if (edit.replacementText === candidate.text) {
        return {
          kind: "message",
          message: "组合修改中有文本内容没有发生变化，整批修改未生成。",
        };
      }
      const targetId = JSON.stringify([
        "text",
        candidate.target.sourceKey,
        candidate.target.from,
        candidate.target.to,
      ]);
      if (targetIds.has(targetId)) {
        return {
          kind: "message",
          message: "组合修改包含重复的文本目标，整批修改未生成。",
        };
      }
      targetIds.add(targetId);
      operations.push({
        operationId: `operation-${randomUUID()}`,
        type: "replace_text",
        target: { ...candidate.target },
        value: edit.replacementText,
      });
      continue;
    }

    if (edit.kind === "format_candidate") {
      const candidate = candidates.find(
        (value) => value.candidateId === edit.candidateId,
      );
      if (!candidate) {
        return {
          kind: "message",
          message: "组合格式修改中的文本候选不存在或已失效，整批修改未生成。",
        };
      }
      const targetId = JSON.stringify([
        "text",
        candidate.target.sourceKey,
        candidate.target.from,
        candidate.target.to,
      ]);
      if (targetIds.has(targetId)) {
        return {
          kind: "message",
          message: "组合格式修改包含重复的文本目标，整批修改未生成。",
        };
      }
      targetIds.add(targetId);
      operations.push({
        operationId: `operation-${randomUUID()}`,
        type: "format_selection",
        target: { ...candidate.target },
        addTags: [...edit.addTags],
        removeTags: [...edit.removeTags],
      });
      continue;
    }

    const candidate = mathCandidates.find(
      (value) => value.candidateId === edit.candidateId,
    );
    if (!candidate) {
      return {
        kind: "message",
        message: "组合修改中的公式候选不存在或已失效，整批修改未生成。",
      };
    }
    if (edit.latex === candidate.latex) {
      return {
        kind: "message",
        message: "组合修改中有公式内容没有发生变化，整批修改未生成。",
      };
    }
    const targetId = JSON.stringify(["math", candidate.target.sourceKey]);
    if (targetIds.has(targetId)) {
      return {
        kind: "message",
        message: "组合修改包含重复的公式目标，整批修改未生成。",
      };
    }
    targetIds.add(targetId);
    operations.push({
      operationId: `operation-${randomUUID()}`,
      type: "set_math_latex",
      target: { ...candidate.target },
      value: edit.latex,
    });
  }

  const textOperations = operations
    .filter((operation): operation is Extract<ProposalOperation, {
      type: "replace_text" | "format_selection";
    }> => (
      operation.type === "replace_text" ||
      operation.type === "format_selection"
    ))
    .sort((left, right) => (
      left.target.sourceKey.localeCompare(right.target.sourceKey) ||
      left.target.from - right.target.from ||
      left.target.to - right.target.to
    ));
  for (let index = 1; index < textOperations.length; index += 1) {
    const previous = textOperations[index - 1]!;
    const current = textOperations[index]!;
    if (
      current.target.sourceKey === previous.target.sourceKey &&
      (
        current.target.from < previous.target.to ||
        (
          current.target.from === previous.target.from &&
          (current.target.from === current.target.to ||
            previous.target.from === previous.target.to)
        )
      )
    ) {
      return {
        kind: "message",
        message: "组合修改包含重叠的文本目标，整批修改未生成。",
      };
    }
  }

  return { kind: "operations", operations };
}
