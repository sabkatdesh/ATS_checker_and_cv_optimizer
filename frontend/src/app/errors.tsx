import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { Page } from '../components/shell/Page';
import { Button, buttonClass } from '../components/ui/button';

export function NotFound() {
  const { t } = useTranslation();
  return (
    <Page title={t('notFound.title')}>
      <p className="m-0">{t('notFound.body')}</p>
      <Link to="/" className={buttonClass()}>{t('notFound.home')}</Link>
    </Page>
  );
}

export function RouteError() {
  const { t } = useTranslation();
  return (
    <Page title={t('crash.title')}>
      <p className="m-0">{t('crash.body')}</p>
      <Button onClick={() => window.location.reload()}>{t('crash.reload')}</Button>
    </Page>
  );
}
