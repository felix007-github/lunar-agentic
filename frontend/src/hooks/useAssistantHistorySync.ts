import { useCallback, useEffect, useRef, useState, type Dispatch, type RefObject, type SetStateAction } from 'react';
import { searchApi } from '../services/search-api';
import type { Conversation } from '../types/search';

type HistoryNotice = { accountId: string; conversationId: string };

export function useAssistantHistorySync(
  accountId: string | undefined,
  conversationId: string | null,
  busy: boolean,
  busyRef: RefObject<boolean>,
  setConversation: Dispatch<SetStateAction<Conversation | undefined>>,
) {
  const channel = useRef<BroadcastChannel | null>(null);
  const [notice, setNotice] = useState<HistoryNotice>();

  useEffect(() => {
    if (!accountId || typeof BroadcastChannel === 'undefined') return;
    const transport = new BroadcastChannel('lunar-assistant-history:' + accountId);
    channel.current = transport;
    transport.onmessage = ({ data }: MessageEvent<unknown>) => {
      if (conversationId && data === conversationId) setNotice({ accountId, conversationId });
    };
    return () => {
      channel.current = null;
      transport.close();
    };
  }, [accountId, conversationId]);

  useEffect(() => {
    if (!notice || notice.accountId !== accountId || notice.conversationId !== conversationId || busy) return;
    const controller = new AbortController();
    void searchApi.conversation(notice.conversationId, controller.signal).then(saved => {
      if (controller.signal.aborted || busyRef.current || saved.id !== notice.conversationId) return;
      setConversation(current => {
        if (current?.id !== saved.id) return current;
        if (current.revision !== undefined && (saved.revision === undefined || saved.revision <= current.revision)) return current;
        return saved;
      });
      setNotice(pending => pending === notice ? undefined : pending);
    }).catch(() => undefined);
    return () => controller.abort();
  }, [accountId, busy, busyRef, conversationId, notice, setConversation]);

  // The notification carries only an ID. Each tab reads the history through its own session.
  return useCallback((id: string) => channel.current?.postMessage(id), []);
}
