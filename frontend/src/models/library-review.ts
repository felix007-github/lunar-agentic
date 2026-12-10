import type { LibraryItem } from "@/types/library";

export const pairedReviewContentType = "application/vnd.lunar.review";

export function hasReviewableHtml(item: LibraryItem): boolean {
  return item.contentType === pairedReviewContentType || item.contentType.startsWith("text/html");
}

export function getPrivateReviewCaseId(item: LibraryItem): string | undefined {
  return item.canOpenPrivateWorkspace && hasReviewableHtml(item) ? item.reviewCaseId : undefined;
}

export function isLibraryItemId(id: string): boolean {
  return /^[0-9a-f]{12}$/.test(id);
}

export function getHumanLoopPath(id: string): string {
  return "/human-loop/" + encodeURIComponent(id);
}
