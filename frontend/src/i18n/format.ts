import i18n from './index';

export const formatDate = (iso: string) =>
  new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeZone: 'Asia/Dhaka' }).format(new Date(iso));

export const formatNumber = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
