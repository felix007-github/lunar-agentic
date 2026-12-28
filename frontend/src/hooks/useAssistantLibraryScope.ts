import { useEffect, useState } from 'react';
import { libraryApi } from '../services/library-api';

type ResolvedScope = {
  id: string;
} & ({ status: 'ready'; title: string } | { status: 'unavailable' });

export function useAssistantLibraryScope(search: string) {
  const id = new URLSearchParams(search).get('libraryItemId');
  const validId = id !== null && /^[a-f0-9]{12}$/.test(id);
  const [resolved, setResolved] = useState<ResolvedScope>();

  useEffect(() => {
    if (!validId) return;
    const controller = new AbortController();
    const unavailable = () => {
      if (!controller.signal.aborted) setResolved({ id, status: 'unavailable' });
    };
    void libraryApi.list({ id, page: 1, size: 1 }, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      const item = result.success && result.data?.items?.find(candidate => candidate.id === id);
      if (item) setResolved({ id, status: 'ready', title: item.title || item.filename });
      else unavailable();
    }, unavailable);
    return () => controller.abort();
  }, [id, validId]);

  if (id === null) return undefined;
  if (!validId) return { id, status: 'unavailable' } as const;
  return resolved?.id === id ? resolved : { id, status: 'loading' } as const;
}
