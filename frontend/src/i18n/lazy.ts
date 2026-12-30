// Strings that only some screens need. Their route loads them before it renders.
import i18n from './index.ts';

const files = import.meta.glob<{ default: object }>('./locales/en/lazy/*.json');

export type LazyNamespace = 'profile' | 'templates' | 'wizard' | 'live' | 'result' | 'review' | 'letter' | 'account' | 'admin';

export async function loadNamespace(ns: LazyNamespace) {
  if (i18n.hasResourceBundle('en', ns)) return;
  const load = files[`./locales/en/lazy/${ns}.json`];
  if (!load) throw new Error(`Unknown namespace: ${ns}`);
  i18n.addResourceBundle('en', ns, (await load()).default);
}

/** A route's lazy(): the page and its strings, together. */
export const withStrings =
  <T>(page: () => Promise<T>, ...namespaces: LazyNamespace[]) =>
  async () => {
    const [module] = await Promise.all([page(), ...namespaces.map(loadNamespace)]);
    return module;
  };
