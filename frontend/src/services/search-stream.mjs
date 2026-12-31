import { requestSse } from '@/utils/sse';

const MAX_CHAT_EVENT_CHARACTERS = 2_000_000;

export function committedAssistantMessage(receipt, requestId) {
  const message = receipt.assistantMessage;
  return message?.id === 'assistant:' + requestId
    && message.requestId === requestId
    && message.role === 'assistant'
    && message.status === 'complete'
    && typeof message.content === 'string'
    ? message : undefined;
}

export async function streamChat(url, payload, onEvent, signal, onDone) {
  const { response, events } = await requestSse(url, {
    signal,
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }, { maxEventCharacters: MAX_CHAT_EVENT_CHARACTERS });
  if (!response.ok) {
    const error = await response.json().catch(() => undefined);
    throw Error(error?.error || `请求失败（HTTP ${response.status}）`);
  }
  // Older servers may still return a JSON response.
  if (!events) return response.json();

  for await (const { event, data } of events) {
    const value = JSON.parse(data);
    if (event === 'error') throw Error(value?.error || '流式回复失败。');
    if (event === 'done') {
      if (!value || typeof value !== 'object' || Array.isArray(value)) {
        throw Error('回复确认格式无效。');
      }
      onDone?.();
      return value;
    }
    await onEvent(event, value);
  }
  throw Error('连接提前结束，本轮回复未确认完成。请刷新会话查看实际状态。');
}
