import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useServices } from '../app/context';
import { useAuth } from './auth';

const DEVICE_KEY = 'cvo.device_id';

const read = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const write = (key: string, value: string) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage is blocked: the server still grants the bonus only once.
  }
};

/** A stable random id for this browser. */
export function deviceId() {
  let id = read(DEVICE_KEY);
  if (!id) {
    id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');
    write(DEVICE_KEY, id);
  }
  return id;
}

/** Claims the signup bonus once per person, after the email is confirmed. */
export function useSignupBonus() {
  const { api } = useServices();
  const { userId, confirmed, status } = useAuth();
  const queries = useQueryClient();
  const [result, setResult] = useState<string | null>(null);
  useEffect(() => {
    if (status !== 'signed-in' || !userId || !confirmed) return;
    const key = `cvo.bonus_claimed.${userId}`;
    if (read(key)) return;
    api.claimBonus(deviceId()).then(
      (data) => {
        write(key, '1');
        setResult(data.status);
        void queries.invalidateQueries({ queryKey: ['balance'] });
      },
      () => {},
    );
  }, [api, userId, confirmed, status, queries]);
  return result;
}
