import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';
import errors from './locales/en/errors.json';
import jobs from './locales/en/jobs.json';

export const resources = { en: { errors, jobs } } as const;

void i18next.use(initReactI18next).init({
  lng: 'en',
  fallbackLng: 'en',
  resources,
  defaultNS: 'errors',
  interpolation: { escapeValue: false },
  initAsync: false,
});

export default i18next;
