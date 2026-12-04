import { formatElapsedTime } from "../models/assistant/assistant-utils";

const STORAGE_KEY = "lunar-agent-chat-elapsed-v1";
const MAX_ENTRIES = 200;
const ELAPSED_MARKER = "AI 处理耗时";

type ElapsedMap = Record<string, number>;

function storage(): Storage | undefined {
  try {
    return typeof window === "undefined" ? undefined : window.localStorage;
  } catch {
    return undefined;
  }
}

function readMap(): ElapsedMap {
  const store = storage();
  if (!store) return {};
  try {
    const parsed: unknown = JSON.parse(store.getItem(STORAGE_KEY) ?? "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    const map: ElapsedMap = {};
    for (const [key, value] of Object.entries(parsed)) {
      if (typeof value === "number" && Number.isFinite(value) && value >= 0) {
        map[key] = value;
      }
    }
    return map;
  } catch {
    return {};
  }
}

/**
 * Chat history only persists the model message; the elapsed time is a client
 * measurement. Remember it per turn (same browser) so a reload keeps showing it.
 */
export function rememberChatElapsed(turnId: string | undefined, seconds: number) {
  if (!turnId || !Number.isFinite(seconds) || seconds < 0) return;
  const store = storage();
  if (!store) return;
  try {
    const map = readMap();
    map[turnId] = seconds;
    const keys = Object.keys(map);
    if (keys.length > MAX_ENTRIES) {
      for (const key of keys.slice(0, keys.length - MAX_ENTRIES)) {
        delete map[key];
      }
    }
    store.setItem(STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Storage may be unavailable (private mode/quota); timing stays display-only.
  }
}

export function readChatElapsed(turnId: string | undefined): number | undefined {
  if (!turnId) return undefined;
  return readMap()[turnId];
}

export function appendChatElapsed(
  text: string,
  turnId: string | undefined,
): string {
  if (!turnId || text.includes(ELAPSED_MARKER)) return text;
  const seconds = readChatElapsed(turnId);
  if (seconds === undefined) return text;
  return `${text}\n\n（${ELAPSED_MARKER} ${formatElapsedTime(seconds)}）`;
}
