// Only invalidate cached data. Each tab reads the current state using its own session.
const topic = "lunar:risk-reminders";
type Change = "access" | "assignment" | "resolution";
type Listener = (change: Change) => void;
const listeners = new Set<Listener>();
const pending = new Map<Change, ReturnType<typeof setTimeout>>();
let channel: BroadcastChannel | undefined;

function isChange(value: unknown): value is Change {
  return value === "access" || value === "assignment" || value === "resolution";
}

function dispatch(change: unknown) {
  // A single commit can arrive via both the writing tab and the platform stream.
  // A fixed window coalesces those reads without delaying sustained updates indefinitely.
  if (!isChange(change) || !listeners.size || pending.has(change)) return;
  pending.set(change, setTimeout(() => {
    pending.delete(change);
    listeners.forEach(listener => listener(change));
  }, 60));
}

function onStorage(event: StorageEvent) {
  if (event.key === topic) dispatch(event.newValue);
}

export function subscribeRiskReminders(listener: Listener) {
  if (!listeners.size) {
    try {
      channel = new BroadcastChannel(topic);
      channel.onmessage = event => dispatch(event.data);
    } catch {
      // Storage events also work in browsers without BroadcastChannel.
    }
    window.addEventListener("storage", onStorage);
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (!listeners.size) {
      pending.forEach(timer => clearTimeout(timer));
      pending.clear();
      channel?.close();
      channel = undefined;
      window.removeEventListener("storage", onStorage);
    }
  };
}

function broadcast(change: Change) {
  try {
    if (channel) {
      channel.postMessage(change);
    } else {
      localStorage.setItem(topic, change);
      localStorage.removeItem(topic);
    }
  } catch {
    // Restricted browser storage must never turn a committed action into a failed one.
    // Visibility changes and periodic refreshes remain available.
  }
}

export function notifyRiskReminders(change: Change) {
  // Users needs to refresh its own badge. Dashboard already refreshes after its writes.
  if (change === "access") dispatch(change);
  broadcast(change);
}

export function receiveRiskReminder(change: unknown) {
  if (!isChange(change)) return;
  dispatch(change);
  broadcast(change);
}
