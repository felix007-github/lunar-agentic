import { requestSse } from "@/utils/sse";
import { API_BASE_URL } from "./api-config";
import { sessionRequestSignal } from "./authenticated-fetch.mjs";
import { receiveRiskReminder, subscribeRiskReminders } from "./risk-reminders";

const streamUrl = API_BASE_URL + "/risks/reminders/stream";
const streamLock = "lunar:risk-reminder-stream";
const initialRetryMs = 1_000;
const maxRetryMs = 30_000;
const fastNetworkRetries = 30;

function retryDelay(ms: number, signal: AbortSignal) {
  return new Promise<void>(resolve => {
    const timer = setTimeout(finish, ms);
    function finish() {
      clearTimeout(timer);
      window.removeEventListener("online", finish);
      signal.removeEventListener("abort", finish);
      resolve();
    }
    window.addEventListener("online", finish, { once: true });
    signal.addEventListener("abort", finish, { once: true });
  });
}

async function followReminders(signal: AbortSignal) {
  let retry = initialRetryMs;
  let fastRetriesLeft = fastNetworkRetries;
  while (!signal.aborted) {
    // Keep the shared lock. Only interrupt this attempt, including a half-open stream.
    const attempt = new AbortController();
    const offline = () => attempt.abort();
    window.addEventListener("offline", offline, { once: true });
    let networkFailure = false;
    try {
      const { response, events } = await requestSse(streamUrl, {
        signal: AbortSignal.any([signal, attempt.signal]),
      });
      if ([204, 401, 403, 404].includes(response.status)) return;
      if (events) {
        for await (const { event, data } of events) {
          if (signal.aborted) return;
          if (event === "ready") {
            // Subscription precedes this snapshot, covering initial load and any offline gap.
            retry = initialRetryMs;
            fastRetriesLeft = fastNetworkRetries;
            receiveRiskReminder("assignment");
          } else if (event === "change") {
            receiveRiskReminder(data);
          }
        }
      }
    } catch {
      networkFailure = true;
    } finally {
      window.removeEventListener("offline", offline);
    }
    if (signal.aborted) return;
    // The network may already be back by the time the aborted fetch settles.
    if (attempt.signal.aborted && navigator.onLine !== false) continue;
    // A server-only outage doesn't fire browser online events. Retry transport
    // failures quickly for a short interval, but back off HTTP errors immediately.
    if (networkFailure && fastRetriesLeft > 0) {
      fastRetriesLeft--;
      retry = initialRetryMs;
    }
    await retryDelay(navigator.onLine === false ? maxRetryMs : retry, signal);
    retry = Math.min(maxRetryMs, retry * 2);
  }
}

export function startRiskReminderStream(revalidate: () => Promise<void>) {
  // The tab holding the connection may be hidden. Recheck access in each visible tab.
  const unsubscribe = subscribeRiskReminders(change => {
    if (change === "access") void revalidate();
  });
  let current: AbortController | undefined;
  const stop = () => {
    current?.abort();
    current = undefined;
  };
  let useLock = Boolean(navigator.locks);
  const start = () => {
    if (current || (!useLock && document.hidden)) return;
    current = new AbortController();
    const signal = sessionRequestSignal(current.signal);
    // One tab holds the stream for this origin. Waiting tabs consume no HTTP slots.
    if (useLock) {
      void navigator.locks.request(streamLock, { signal }, () => followReminders(signal))
        .catch(() => {
          if (signal.aborted) return;
          useLock = false;
          stop();
          start();
        });
    } else {
      void followReminders(signal);
    }
  };
  function onVisibility() {
    if (useLock) return;
    if (document.hidden) stop();
    else start();
  }
  // Without Web Locks, don't leave a stream open in every background tab.
  document.addEventListener("visibilitychange", onVisibility);
  document.addEventListener("freeze", stop);
  document.addEventListener("resume", start);
  window.addEventListener("pagehide", stop);
  window.addEventListener("pageshow", start);
  start();
  return () => {
    unsubscribe();
    window.removeEventListener("pageshow", start);
    window.removeEventListener("pagehide", stop);
    document.removeEventListener("freeze", stop);
    document.removeEventListener("resume", start);
    document.removeEventListener("visibilitychange", onVisibility);
    stop();
  };
}
