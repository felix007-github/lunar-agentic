export const SESSION_EXPIRED_EVENT = "lunar:session-expired";

let sessionController = new AbortController();
let sessionVersion = 0;

export function sessionRequestSignal(signal) {
  return signal
    ? AbortSignal.any([signal, sessionController.signal])
    : sessionController.signal;
}

export function currentSessionVersion() {
  return sessionVersion;
}

export function cancelSessionRequests() {
  sessionVersion += 1;
  sessionController.abort();
  sessionController = new AbortController();
}

export function notifySessionExpired() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
}

/** Keep cookies out of JavaScript storage and cancel work when identity changes. */
export async function authenticatedFetch(input, init = {}) {
  const startedInSession = sessionVersion;
  const inheritedSignal = typeof Request !== "undefined" && input instanceof Request ? input.signal : undefined;
  const response = await fetch(input, {
    ...init,
    cache: "no-store",
    credentials: "include",
    signal: sessionRequestSignal(init.signal !== undefined ? init.signal : inheritedSignal),
  });
  if (startedInSession !== sessionVersion) throw new DOMException("账号状态已变化。", "AbortError");
  if (response.status === 401) notifySessionExpired();
  return response;
}
