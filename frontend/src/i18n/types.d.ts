import type { resources } from './index';
import type letter from './locales/en/lazy/letter.json';
import type account from './locales/en/lazy/account.json';
import type admin from './locales/en/lazy/admin.json';
import type live from './locales/en/lazy/live.json';
import type profile from './locales/en/lazy/profile.json';
import type result from './locales/en/lazy/result.json';
import type review from './locales/en/lazy/review.json';
import type templates from './locales/en/lazy/templates.json';
import type wizard from './locales/en/lazy/wizard.json';

declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'common';
    resources: (typeof resources)['en'] & { account: typeof account; admin: typeof admin; letter: typeof letter; live: typeof live; profile: typeof profile; result: typeof result; review: typeof review; templates: typeof templates; wizard: typeof wizard };
  }
}
