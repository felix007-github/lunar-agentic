export type LunarCitationState = 'resolved' | 'unresolved' | 'unverified';

function normalizeCitationMetaKey(value: unknown) {
  return String(value ?? '')
    .trim()
    .toLowerCase();
}

function parseCitationDataAnno(dataAnno: unknown): unknown {
  if (!dataAnno || typeof dataAnno !== 'string') {
    return dataAnno || null;
  }

  try {
    return JSON.parse(dataAnno);
  } catch {
    return null;
  }
}

function findCitationMetaValue(value: unknown, targetKey: string): unknown {
  if (!value || typeof value !== 'object') {
    return '';
  }

  if (Array.isArray(value)) {
    for (const item of value) {
      const found = findCitationMetaValue(item, targetKey);
      if (found !== '') {
        return found;
      }
    }
    return '';
  }

  const record = value as Record<string, unknown>;
  if (normalizeCitationMetaKey(record.name) === targetKey) {
    return record.value ?? '';
  }

  for (const [key, child] of Object.entries(record)) {
    if (normalizeCitationMetaKey(key) === targetKey) {
      return child ?? '';
    }
    const found = findCitationMetaValue(child, targetKey);
    if (found !== '') {
      return found;
    }
  }

  return '';
}

function isTrue(value: unknown) {
  return (
    value === true ||
    (typeof value === 'string' && value.trim().toLowerCase() === 'true')
  );
}

export function getLunarCitationState(dataAnno: unknown): LunarCitationState {
  const metadata = parseCitationDataAnno(dataAnno);
  if (isTrue(findCitationMetaValue(metadata, 'unverified'))) {
    return 'unverified';
  }
  return String(findCitationMetaValue(metadata, 'lni') ?? '').trim()
    ? 'resolved'
    : 'unresolved';
}

export function getLunarCitationAttributes(dataAnno: unknown) {
  const state = getLunarCitationState(dataAnno);
  return {
    'data-citation-state': state,
    'data-citation-tooltip':
      state === 'unresolved'
        ? 'not resolved'
        : state === 'unverified'
        ? 'Unverified citation.'
        : '',
  };
}
