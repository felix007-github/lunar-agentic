const PREFIX = "lunar-document-draft:v1:";

export type DocumentDraft = Readonly<{
  key: string;
  html: string;
  baseVersion: string;
  updatedAt: number;
}>;

type DraftStorage = Pick<Storage, "length" | "key" | "getItem" | "setItem" | "removeItem">;

function storage(): DraftStorage {
  return window.localStorage;
}

export function documentDraftPrefix(userId: string, documentId: string) {
  return `${PREFIX}${encodeURIComponent(userId)}:${encodeURIComponent(documentId)}:`;
}

/** Each mounted editor owns a key, so one tab cannot erase another tab's work. */
export class DocumentDraftSession {
  readonly prefix: string;
  key: string;

  constructor(userId: string, documentId: string) {
    this.prefix = documentDraftPrefix(userId, documentId);
    this.key = this.prefix + crypto.randomUUID();
  }

  rotateWriter() {
    this.key = this.prefix + crypto.randomUUID();
  }

  latest(savedHtml: string, store = storage()): DocumentDraft | undefined {
    let latest: DocumentDraft | undefined;
    for (let index = 0; index < store.length; index += 1) {
      const key = store.key(index);
      if (!key?.startsWith(this.prefix)) continue;
      const draft = this.read(key, store);
      if (!draft || draft.html === savedHtml) continue;
      if (!latest || draft.updatedAt > latest.updatedAt) latest = draft;
    }
    return latest;
  }

  private read(key: string, store: DraftStorage): DocumentDraft | undefined {
    try {
      const value: unknown = JSON.parse(store.getItem(key) ?? "null");
      if (!value || typeof value !== "object") return undefined;
      const data = value as Record<string, unknown>;
      if (typeof data.html !== "string" || typeof data.baseVersion !== "string" || !data.baseVersion ||
        typeof data.updatedAt !== "number" || !Number.isFinite(data.updatedAt)) return undefined;
      return { key, html: data.html, baseVersion: data.baseVersion, updatedAt: data.updatedAt };
    } catch {
      return undefined;
    }
  }

  write(html: string, baseVersion: string, store = storage()): DocumentDraft {
    const draft = { html, baseVersion, updatedAt: Date.now() };
    store.setItem(this.key, JSON.stringify(draft));
    return { key: this.key, ...draft };
  }

  clearOwned(store = storage()) {
    store.removeItem(this.key);
  }

  /** A recovery dialog acts only on the exact snapshot it displayed. */
  removeExact(draft: DocumentDraft, store = storage()) {
    if (!draft.key.startsWith(this.prefix)) return;
    const current = this.read(draft.key, store);
    if (current?.html === draft.html && current.baseVersion === draft.baseVersion &&
      current.updatedAt === draft.updatedAt) store.removeItem(draft.key);
  }
}
