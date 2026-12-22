import { useTranslation } from 'react-i18next';
import { Page } from '../../components/shell/Page';

export default function JobsPage() {
  const { t } = useTranslation('app');
  return (
    <Page title={t('jobs.title')}>
      <p className="m-0">{t('jobs.body')}</p>
    </Page>
  );
}
