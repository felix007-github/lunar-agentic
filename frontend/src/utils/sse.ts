import { authenticatedFetch, sessionRequestSignal } from "@/services/authenticated-fetch.mjs";

export type ServerSentEvent = { event: string; data: string };
const MAX_EVENT_CHARACTERS = 16 * 1024 * 1024;

export type SseResponse = {
  response: Response;
  events: AsyncGenerator<ServerSentEvent> | undefined;
};

/**
 * Opens a fetch-based SSE request, including POST bodies and custom headers.
 * HTTP errors and non-SSE responses remain unread for the caller to handle.
 * Consume events with for-await; breaking the loop releases the stream.
 * Requests are not automatically retried or reconnected.
 */
export async function requestSse(
  input: RequestInfo | URL,
  init: RequestInit = {},
  { maxEventCharacters = MAX_EVENT_CHARACTERS } = {},
): Promise<SseResponse> {
  const headers = new Headers(input instanceof Request ? input.headers : undefined);
  new Headers(init.headers).forEach((value, key) => headers.set(key, value));
  headers.set("Accept", "text/event-stream");
  const signal = sessionRequestSignal(init.signal !== undefined ? init.signal : (input instanceof Request ? input.signal : undefined));
  const response = await authenticatedFetch(input, { ...init, headers, signal });
  const contentType = response.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
  return {
    response,
    events: response.ok && contentType === "text/event-stream"
      ? readServerSentEvents(response, signal ?? undefined, maxEventCharacters)
      : undefined,
  };
}

/** Handles UTF-8, CR/LF/CRLF, comments and multiline data across arbitrary chunks. */
export async function* readServerSentEvents(
  response: Response,
  signal?: AbortSignal,
  maxEventCharacters = MAX_EVENT_CHARACTERS,
): AsyncGenerator<ServerSentEvent> {
  if (!response.body) throw new Error("服务没有返回可读取的 SSE 事件流。");
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "";
  let scanFrom = 0;
  let event = "message";
  let data: string[] = [];
  let dataLength = 0;
  const abort = () => { void reader.cancel().catch(() => undefined); };
  signal?.addEventListener("abort", abort, { once: true });
  try {
    while (true) {
      signal?.throwIfAborted();
      const { value, done } = await reader.read();
      signal?.throwIfAborted();
      buffer += decoder.decode(value, { stream: !done });
      let consumed = 0;
      let index = scanFrom;
      for (; index < buffer.length; index++) {
        const char = buffer[index];
        if (char !== "\r" && char !== "\n") continue;
        if (char === "\r" && index === buffer.length - 1 && !done) break;
        const line = buffer.slice(consumed, index);
        if (char === "\r" && buffer[index + 1] === "\n") index++;
        consumed = index + 1;
        if (line === "") {
          signal?.throwIfAborted();
          if (data.length) yield { event, data: data.join("\n") };
          event = "message";
          data = [];
          dataLength = 0;
        } else if (!line.startsWith(":")) {
          const colon = line.indexOf(":");
          const field = colon < 0 ? line : line.slice(0, colon);
          let fieldValue = colon < 0 ? "" : line.slice(colon + 1);
          if (fieldValue.startsWith(" ")) fieldValue = fieldValue.slice(1);
          if (field === "event") event = fieldValue || "message";
          if (field === "data") {
            dataLength += fieldValue.length + 1;
            if (dataLength > maxEventCharacters) throw new Error("SSE 事件数据过大。");
            data.push(fieldValue);
          }
        }
      }
      buffer = buffer.slice(consumed);
      scanFrom = index - consumed;
      if (buffer.length + dataLength > maxEventCharacters) {
        throw new Error("SSE 事件数据过大。");
      }
      if (done) break;
    }
  } finally {
    signal?.removeEventListener("abort", abort);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
