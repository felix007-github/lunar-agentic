import { useCallback, useEffect, useRef, useState } from "react";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { libraryApi } from "@/services/library-api";
import type { DocumentListRow } from "@/types/documents";
import type { LibraryIndexStatuses } from "@/types/library";
import { notify } from "@/utils/notifications";

type IndexStatusSnapshot = {
  rows: readonly DocumentListRow[];
  userId: string;
  statuses: LibraryIndexStatuses;
};

const ACTIVE_POLL_MS = 3000;
const IDLE_POLL_MS = 15000;

export function useLibraryIndexStatus(rows: readonly DocumentListRow[], userId: string | undefined) {
  const [snapshot, setSnapshot] = useState<IndexStatusSnapshot>();
  const [revision, setRevision] = useState(0);
  const [retrying, setRetrying] = useState<ReadonlySet<string>>(new Set());
  const polling = useRef<AbortController | null>(null);
  const lifetime = useRef<AbortController | null>(null);
  const retryRequests = useRef(new Set<string>());
  const current = snapshot?.rows === rows && snapshot.userId === userId ? snapshot : undefined;

  const refresh = useCallback(() => {
    polling.current?.abort();
    setRevision(value => value + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    window.addEventListener("focus", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      controller.abort();
    };
  }, [refresh]);

  useEffect(() => {
    if (!userId || !rows.length) return;
    const controller = new AbortController();
    polling.current = controller;
    const signal = sessionRequestSignal(controller.signal);
    const itemIds = rows.map(row => row.id);
    let timer: number | undefined;

    async function poll(actor: string) {
      let statuses: LibraryIndexStatuses = {};
      try {
        const result = await libraryApi.indexStatuses(itemIds, signal);
        if (result.success && result.data?.statuses) statuses = result.data.statuses;
      } catch {
        // Missing statuses remain distinguishable from a failed index and retry automatically.
      }
      if (signal.aborted) return;
      setSnapshot({ rows, userId: actor, statuses });
      const active = Object.values(statuses).some(status => status === "queued" || status === "building");
      timer = window.setTimeout(() => void poll(actor), active ? ACTIVE_POLL_MS : IDLE_POLL_MS);
    }

    void poll(userId);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [rows, userId, revision]);

  async function retryIndex(row: DocumentListRow) {
    const ownerLifetime = lifetime.current;
    const key = `${userId}/${row.id}`;
    if (!userId || !ownerLifetime || !row.canRename || current?.statuses[row.id] !== "failed"
      || retryRequests.current.has(key)) return;
    const signal = sessionRequestSignal(ownerLifetime.signal);
    if (signal.aborted) return;
    retryRequests.current.add(key);
    setRetrying(new Set(retryRequests.current));
    try {
      const result = await libraryApi.retryIndex(row.id, signal);
      if (signal.aborted) return;
      if (result.success && result.data?.status === "queued") {
        polling.current?.abort();
        setSnapshot(previous => previous?.userId === userId && previous.statuses[row.id] === "failed"
          ? { ...previous, statuses: { ...previous.statuses, [row.id]: "queued" } }
          : previous);
      } else if (result.status !== 409) {
        notify.error(result.message || "索引重试未成功，请稍后再试。");
      }
    } catch (error) {
      if (!signal.aborted) notify.error(error instanceof Error ? error.message : "索引重试未成功，请稍后再试。");
    } finally {
      retryRequests.current.delete(key);
      if (!ownerLifetime.signal.aborted) setRetrying(new Set(retryRequests.current));
      if (!signal.aborted) refresh();
    }
  }

  return {
    statuses: current?.statuses,
    retrying: (id: string) => retrying.has(`${userId}/${id}`),
    retryIndex,
  };
}
