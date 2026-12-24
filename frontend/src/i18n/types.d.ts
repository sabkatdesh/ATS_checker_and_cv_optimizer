import type { resources } from './index';
import type profile from './locales/en/lazy/profile.json';
import type templates from './locales/en/lazy/templates.json';
import type wizard from './locales/en/lazy/wizard.json';

declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'common';
    resources: (typeof resources)['en'] & { profile: typeof profile; templates: typeof templates; wizard: typeof wizard };
  }
}
