import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { useTheme, type ThemeChoice } from '../../app/theme';
import { useAuth } from '../../auth/auth';
import { Page } from '../../components/shell/Page';
import { Button, buttonClass } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { DataSection } from '../account/DataSection';

export function Component() {
  const { t } = useTranslation('app');
  const { choice, setChoice } = useTheme();
  const { email, signOut } = useAuth();
  return (
    <Page title={t('settings.title')}>
      <Card>
        <fieldset className="m-0 border-0 p-0">
          <legend className="p-0 text-lg font-semibold">{t('settings.theme')}</legend>
          {(['system', 'light', 'dark'] as ThemeChoice[]).map((value) => (
            <label key={value} className="flex min-h-11 cursor-pointer items-center gap-3">
              <input type="radio" name="theme" className="size-5 accent-accent" checked={choice === value} onChange={() => setChoice(value)} />
              {t(`settings.${value}`)}
            </label>
          ))}
        </fieldset>
      </Card>
      <Card className="flex flex-col items-start gap-3">
        <h2 className="m-0 text-lg font-semibold">{t('settings.account')}</h2>
        <p className="m-0 wrap-anywhere">{email}</p>
        <Link to="/auth/update-password" className={buttonClass('secondary')}>{t('settings.password')}</Link>
        <Link to="/legal/privacy" className="inline-flex min-h-11 items-center text-text">{t('settings.privacy')}</Link>
        <Button variant="destructive" onClick={() => void signOut()}>{t('settings.signOut')}</Button>
      </Card>
      <DataSection />
    </Page>
  );
}
