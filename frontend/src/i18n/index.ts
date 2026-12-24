import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';
import app from './locales/en/app.json';
import auth from './locales/en/auth.json';
import common from './locales/en/common.json';
import errors from './locales/en/errors.json';
import jobs from './locales/en/jobs.json';
import profile from './locales/en/profile.json';
import templates from './locales/en/templates.json';
import work from './locales/en/work.json';

export const resources = { en: { app, auth, common, errors, jobs, profile, templates, work } } as const;

void i18next.use(initReactI18next).init({
  lng: 'en',
  fallbackLng: 'en',
  resources,
  defaultNS: 'common',
  interpolation: { escapeValue: false },
  initAsync: false,
});

export default i18next;
