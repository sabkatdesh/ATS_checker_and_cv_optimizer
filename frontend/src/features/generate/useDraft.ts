import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useAuth } from '../../auth/auth';

/** The typed job post, kept in memory only and dropped when the person changes. */
export function useDraft() {
  const queries = useQueryClient();
  const { userId } = useAuth();
  const key = ['draft', userId];
  const [draft, setState] = useState(() => queries.getQueryData<string>(key) ?? '');
  const setDraft = (value: string) => {
    queries.setQueryDefaults(['draft'], { gcTime: Infinity });
    queries.setQueryData(key, value);
    setState(value);
  };
  return [draft, setDraft] as const;
}
