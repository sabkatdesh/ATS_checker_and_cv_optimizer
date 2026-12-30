// The account part of the mock. The scenario decides what has been accepted and how fresh the sign-in is.
import * as c from '../api/contract.ts';

export interface MockAccount {
  accepted: boolean;
  deleteAfter: string | null;
}

export const newAccount = (scenario: string): MockAccount => ({ accepted: scenario !== 'newterms', deleteAfter: null });

type Reply = (schema: { parse: (v: unknown) => unknown }, body: unknown) => Response;
type Problem = (status: number, code: string) => Response;

export function accountRoute(path: string, method: string, account: MockAccount, scenario: string, email: string, reply: Reply, problem: Problem): Response | null {
  if (path === '/account' && method === 'GET') {
    return reply(c.account, { email, terms_version: '2026-12-31', terms_accepted: account.accepted, delete_after: account.deleteAfter });
  }
  if (path === '/account/accept-terms') {
    account.accepted = true;
    return reply(c.termsAccepted, { terms_accepted: true });
  }
  if (path === '/account/delete') {
    if (scenario === 'staleauth') return problem(403, 'REAUTH_REQUIRED');
    account.deleteAfter = new Date(Date.now() + 7 * 86_400_000).toISOString();
    return reply(c.deletion, { delete_after: account.deleteAfter });
  }
  if (path === '/account/delete/cancel') {
    account.deleteAfter = null;
    return reply(c.deletion, { delete_after: null });
  }
  if (path === '/account/export') {
    return reply(c.exportLink, { url: 'https://files.example.test/cv-data.zip', expires_in: 86_400 });
  }
  return null;
}
