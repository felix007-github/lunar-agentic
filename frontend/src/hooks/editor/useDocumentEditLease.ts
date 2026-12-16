import { useCallback, useEffect, useRef, useState } from "react";
import { currentSessionVersion, sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import {
  checkDocumentEditLease,
  DocumentEditPermissionDenied,
  holdDocumentEditLease,
  releaseDocumentEditLease,
  watchDocumentEditLease,
  type DocumentEditorIdentity,
} from "@/services/document-edit-lease";

const POLL_MS = 10000;
const REQUEST_TIMEOUT_MS = 8000;
const HOLD_IDLE_TIMEOUT_MS = 20000;
const HOLD_RETRY_MS = 30000;
// The server grants 45 seconds. Stop accepting local edits before that deadline.
const LOCAL_LEASE_MS = 35000;

type LeaseState = "checking" | "editing" | "locked" | "unavailable" | "viewing";

function createLeaseId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
}

export function useDocumentEditLease(
  url: string | undefined,
  acquire: boolean,
  prepareToEdit?: (version: string, signal: AbortSignal) => Promise<void>,
  onPermissionDenied?: () => void,
) {
  const [snapshot, setSnapshot] = useState<{
    url: string;
    state: LeaseState;
    editor: DocumentEditorIdentity | null;
  }>();
  const lease = useRef<{ url: string; id: string; until: number } | null>(null);
  const retryRequest = useRef<(() => void) | null>(null);
  const closeRequest = useRef<(() => Promise<void>) | null>(null);

  useEffect(() => {
    if (!url) return;
    const targetUrl = url;
    let id = createLeaseId();
    const session = currentSessionVersion();
    const lifetime = new AbortController();
    const sessionSignal = sessionRequestSignal(lifetime.signal);
    let timer: number | undefined;
    let expires: number | undefined;
    let request: AbortController | undefined;
    let acquiring: Promise<unknown> | undefined;
    let closing: Promise<void> | undefined;
    let holding: AbortController | undefined;
    let holdRetryAfter = 0;
    let events: EventSource | undefined;
    let streamTracksExpiry = false;
    let paused = false;
    let refreshQueued = false;
    let statusCheckFailed = false;
    let requestingEdit = acquire;
    let mayHoldLease = false;

    function publish(state: LeaseState, editor: DocumentEditorIdentity | null = null) {
      setSnapshot({ url: targetUrl, state, editor });
    }

    function clearOwnership() {
      lease.current = null;
      window.clearTimeout(expires);
    }

    function stopHolding() {
      const controller = holding;
      holding = undefined;
      controller?.abort();
    }

    function recordOwnership(until: number) {
      lease.current = { url: targetUrl, id, until };
      window.clearTimeout(expires);
      expires = window.setTimeout(() => {
        stopHolding();
        clearOwnership();
        publish("unavailable");
        scheduleRefresh();
      }, Math.max(0, until - Date.now()));
    }

    function release() {
      if (!mayHoldLease || currentSessionVersion() !== session) return;
      mayHoldLease = false;
      // The token is unique to this view. An old tab cannot release a replacement lease.
      return releaseDocumentEditLease(targetUrl, id).then(() => true, () => false);
    }

    function stopWatching() {
      events?.close();
      events = undefined;
      streamTracksExpiry = false;
    }

    function refreshSoon() {
      if (paused || sessionSignal.aborted || document.visibilityState !== "visible") return;
      if (request) refreshQueued = true;
      else void refresh();
    }

    function scheduleRefresh() {
      if (paused || sessionSignal.aborted || request) return;
      window.clearTimeout(timer);
      if (holding || (!mayHoldLease && document.visibilityState !== "visible")) return;
      if (refreshQueued || statusCheckFailed || !streamTracksExpiry || lease.current) {
        timer = window.setTimeout(() => { void refresh(); }, refreshQueued ? 0 : POLL_MS);
      }
      refreshQueued = false;
    }

    async function startHolding() {
      const started = Date.now();
      if (holding || paused || sessionSignal.aborted || started < holdRetryAfter || !lease.current) return;
      const controller = new AbortController();
      const token = id;
      holding = controller;
      const signal = AbortSignal.any([sessionSignal, controller.signal]);
      let watchdog = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
      let reconnect = false;
      let lastElapsed = -1;
      try {
        const messages = await holdDocumentEditLease(targetUrl, token, signal);
        if (!messages) {
          // The running API predates hold streams. Keep legacy renewal for this view.
          holdRetryAfter = Infinity;
          return;
        }
        for await (const event of messages) {
          if (holding !== controller || signal.aborted || id !== token) return;
          if (event.event === "lost") {
            retry();
            return;
          }
          if (event.event === "reconnect") {
            reconnect = lastElapsed >= 0;
            break;
          }
          if (event.event !== "renewed") continue;
          const elapsed: unknown = JSON.parse(event.data)?.elapsed_ms;
          if (typeof elapsed !== "number" || !Number.isSafeInteger(elapsed) || elapsed <= lastElapsed) continue;
          const now = Date.now();
          // Use the request start, so a frame delayed by a proxy or frozen tab cannot extend its lease.
          const renewalStarted = Math.min(started + elapsed, now);
          const until = renewalStarted + LOCAL_LEASE_MS;
          if (!lease.current || lease.current.until <= now || until <= now) {
            retry();
            return;
          }
          lastElapsed = elapsed;
          recordOwnership(until);
          window.clearTimeout(watchdog);
          watchdog = window.setTimeout(() => controller.abort(), HOLD_IDLE_TIMEOUT_MS);
        }
      } catch {
        // The last confirmed lease deadline still applies during a transport failure.
      } finally {
        window.clearTimeout(watchdog);
        if (holding === controller) {
          holding = undefined;
          if (reconnect && lease.current && lease.current.until > Date.now()) {
            void startHolding();
          } else {
            holdRetryAfter = Math.max(holdRetryAfter, Date.now() + HOLD_RETRY_MS);
            scheduleRefresh();
          }
        }
      }
    }

    function startWatching() {
      if (document.visibilityState !== "visible") return;
      if (events && events.readyState !== EventSource.CLOSED) return;
      stopWatching();
      events = watchDocumentEditLease(targetUrl, {
        onReady(tracksExpiry) {
          if (document.visibilityState !== "visible") return;
          streamTracksExpiry = tracksExpiry;
          refreshSoon();
        },
        onChange: refreshSoon,
        onError() {
          if (!streamTracksExpiry) return;
          streamTracksExpiry = false;
          scheduleRefresh();
        },
      });
    }

    async function refresh() {
      if (paused || sessionSignal.aborted || request || holding) return;
      window.clearTimeout(timer);
      const started = Date.now();
      const controller = new AbortController();
      request = controller;
      const signal = AbortSignal.any([sessionSignal, controller.signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
      // A late heartbeat must not reacquire after the page sends its release.
      const renewOnly = requestingEdit && mayHoldLease;
      if (requestingEdit) mayHoldLease = true;
      let granted = false;
      try {
        const check = checkDocumentEditLease(targetUrl, id, requestingEdit, signal, renewOnly);
        if (requestingEdit && !renewOnly) acquiring = check;
        const result = await check;
        if (paused || controller.signal.aborted || sessionSignal.aborted) return;
        statusCheckFailed = false;
        if (!result.acquired || !requestingEdit) {
          clearOwnership();
          mayHoldLease = false;
          if (renewOnly && !result.editor) {
            id = createLeaseId();
            publish("checking");
            refreshQueued = true;
            return;
          }
          publish(result.editor ? "locked" : "viewing", result.editor);
          if (result.version) startWatching();
          else stopWatching();
          return;
        }
        stopWatching();
        granted = true;
        if (!result.version || !result.editor) throw new Error("编辑状态缺少文档版本。");
        if (!lease.current || lease.current.until <= started) {
          await prepareToEdit?.(result.version, signal);
          signal.throwIfAborted();
        }
        recordOwnership(started + LOCAL_LEASE_MS);
        publish("editing", result.editor);
        refreshQueued = false;
        void startHolding();
      } catch (error) {
        if (paused || controller.signal.aborted || sessionSignal.aborted) return;
        clearOwnership();
        if (requestingEdit && error instanceof DocumentEditPermissionDenied) {
          release();
          requestingEdit = false;
          statusCheckFailed = false;
          publish("viewing");
          refreshQueued = true;
          onPermissionDenied?.();
          return;
        }
        statusCheckFailed = true;
        if (granted) {
          release();
          id = createLeaseId();
        }
        publish("unavailable");
      } finally {
        acquiring = undefined;
        request = undefined;
        scheduleRefresh();
      }
    }

    function retry() {
      stopHolding();
      clearOwnership();
      publish("checking");
      if (request) {
        refreshQueued = true;
        request.abort();
      } else void refresh();
    }

    function pause() {
      paused = true;
      refreshQueued = false;
      request?.abort();
      window.clearTimeout(timer);
      stopHolding();
      stopWatching();
      clearOwnership();
      return release();
    }

    async function prepareToClose() {
      paused = true;
      publish("viewing");
      // Let an initial acquisition finish before deleting its token. Renewal cannot acquire a lease.
      await acquiring?.catch(() => undefined);
      if (await pause() === false) mayHoldLease = true;
    }

    function hide(event: PageTransitionEvent) {
      pause();
      if (event.persisted) publish(acquire ? "checking" : "viewing");
    }

    function resume() {
      if (!paused) return;
      // A still-travelling release must not revoke the new lease after a history restore.
      id = createLeaseId();
      paused = false;
      retry();
    }

    function checkOnFocus() {
      if (document.visibilityState !== "visible" || paused || (streamTracksExpiry && !statusCheckFailed)) return;
      const owned = lease.current;
      if (holding && owned && owned.until > Date.now()) return;
      if (!owned || owned.until - Date.now() <= LOCAL_LEASE_MS - POLL_MS) {
        if (owned && owned.until <= Date.now()) retry();
        else void refresh();
      }
    }

    function onVisibilityChange() {
      if (document.visibilityState === "visible") {
        checkOnFocus();
        return;
      }
      // Passive presence streams in background tabs occupy shared HTTP connections.
      stopWatching();
      if (!mayHoldLease) window.clearTimeout(timer);
    }

    retryRequest.current = retry;
    closeRequest.current = () => closing ??= prepareToClose();
    void refresh();
    sessionSignal.addEventListener("abort", () => {
      stopHolding();
      stopWatching();
    }, { once: true });
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", resume);
    window.addEventListener("focus", checkOnFocus);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      pause();
      lifetime.abort();
      retryRequest.current = null;
      closeRequest.current = null;
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", resume);
      window.removeEventListener("focus", checkOnFocus);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [url, acquire, prepareToEdit, onPermissionDenied]);

  const retry = useCallback(() => retryRequest.current?.(), []);
  const releaseBeforeClose = useCallback(() => closeRequest.current?.(), []);
  const currentLeaseId = useCallback(() => {
    const owned = lease.current;
    return owned && owned.url === url && owned.until > Date.now() ? owned.id : undefined;
  }, [url]);
  const current = snapshot?.url === url ? snapshot : undefined;
  return {
    state: current?.state ?? (acquire ? "checking" : "viewing"),
    editor: current?.editor ?? null,
    currentLeaseId,
    releaseBeforeClose,
    retry,
  };
}
