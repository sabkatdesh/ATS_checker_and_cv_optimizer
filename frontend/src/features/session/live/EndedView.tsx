import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { useAnnounce } from '../../../components/announce';
import { buttonClass } from '../../../components/ui/button';
import { Card } from '../../../components/ui/misc';
import i18n from '../../../i18n/index';

interface Props {
  status: 'cancelled' | 'expired' | 'error' | 'ineligible';
  refund: { captured: number; released: number } | null;
  errorCode: string | null | undefined;
}

export function EndedView({ status, refund, errorCode }: Props) {
  const { t } = useTranslation('live');
  const announce = useAnnounce();
  const title = t(`ended.${status}.title`);
  // A code with its own words says more than "something failed".
  const reason = errorCode && i18n.exists(`errors:${errorCode}`) ? i18n.t(`errors:${errorCode}` as 'errors:generic') : t(`ended.${status}.text`);
  const money = refund && (refund.released ? t('ended.returned', { count: refund.released }) : t('ended.kept'));
  useEffect(() => announce(`${title}. ${money ?? ''}`, status === 'error' ? 'assertive' : 'polite'), [announce, title, money, status]);
  return (
    <Card className="flex flex-col items-start gap-3">
      <h2 className="m-0 text-xl font-semibold">{title}</h2>
      <p className="m-0">{reason}</p>
      {money && <p className="m-0 font-semibold">{money}</p>}
      <div className="flex flex-wrap gap-2">
        <Link to="/new" className={buttonClass()}>{t('ended.again')}</Link>
        <Link to="/history" className={buttonClass('ghost')}>{t('ended.history')}</Link>
      </div>
    </Card>
  );
}
