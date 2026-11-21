import { useEffect, useState } from 'react';
import { flowsApi } from '../services/flows-api';
import { errorText } from '../services/operations-api';
import type { Eligibility } from '../types/flows';

export function useImprovementEligibility(recordId: string, revision: number) {
  const [value, setValue] = useState<Eligibility>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setValue(undefined); setError('');
    void flowsApi.eligibility(recordId, controller.signal).then(setValue).catch(error => {
      if (!controller.signal.aborted) setError(errorText(error));
    });
    return () => controller.abort();
  }, [recordId, revision]);
  return { value, error };
}
