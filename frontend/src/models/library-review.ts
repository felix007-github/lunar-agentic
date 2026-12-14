import type { LibraryItem } from "@/types/library";

export function hasReviewableHtml(item: LibraryItem): boolean {
  return item.fileType.startsWith("text/html");
}

export function getPrivateHtmlDocumentId(item: LibraryItem): string | undefined {
  return item.canOpenPrivateWorkspace && hasReviewableHtml(item) ? item.htmlDocumentId : undefined;
}

export function isLibraryItemId(id: string): boolean {
  return /^[0-9a-f]{12}$/.test(id);
}

export function getHumanLoopPath(id: string): string {
  return "/human-loop/" + encodeURIComponent(id);
}
