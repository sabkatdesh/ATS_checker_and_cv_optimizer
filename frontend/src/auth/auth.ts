import { createContext, useContext } from 'react';

export type AuthStatus = 'loading' | 'signed-in' | 'expired' | 'signed-out' | 'error';

export interface Auth {
  status: AuthStatus;
  userId: string | null;
  email: string | null;
  confirmed: boolean;
  /** Signed out on purpose, so they belong on the public page, not the sign-in form. */
  left: boolean;
  signOut(): Promise<void>;
  retry(): void;
}

export const AuthContext = createContext<Auth | null>(null);

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error('AuthContext is missing');
  return auth;
}
