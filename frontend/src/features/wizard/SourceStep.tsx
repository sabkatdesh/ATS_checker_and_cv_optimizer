import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Profile } from '../../api/contract';
import { QueryState } from '../../components/state/QueryState';
import { Card } from '../../components/ui/misc';
import { UserText } from '../../components/UserText';
import { StepNav } from './StepNav';
import { useProfile } from './queries';
import type { Wizard } from './useWizard';

const skillCount = (profile: Profile) =>
  Object.values(profile.skills ?? {}).reduce<number>((n, v) => n + (Array.isArray(v) ? v.length : 0), 0);

function Summary({ profile }: { profile: Profile }) {
  const { t } = useTranslation('wizard');
  const counts = { experience: profile.experience.length, education: profile.education.length, skills: skillCount(profile) };
  const missing = (Object.keys(counts) as (keyof typeof counts)[]).filter((k) => !counts[k]);
  return (
    <Card className="flex flex-col gap-2">
      <p className="m-0 text-lg font-semibold"><UserText>{profile.full_name}</UserText></p>
      {profile.summary && <p className="m-0 line-clamp-3 text-muted"><UserText>{profile.summary}</UserText></p>}
      <ul className="m-0 flex flex-wrap gap-x-4 gap-y-1 p-0 text-sm list-none">
        <li>{t('source.experience', { count: counts.experience })}</li>
        <li>{t('source.education', { count: counts.education })}</li>
        <li>{t('source.skills', { count: counts.skills })}</li>
      </ul>
      {missing.length > 0 && (
        <p className="m-0 font-semibold">{t('source.missing', { items: missing.map((k) => t(`source.item.${k}`)).join(', ') })}</p>
      )}
    </Card>
  );
}

export function SourceStep({ wizard }: { wizard: Wizard }) {
  const { t } = useTranslation('wizard');
  const profile = useProfile();
  return (
    <>
      <QueryState query={profile}>
        {(data) =>
          data ? (
            <>
              <Summary profile={data} />
              <Link to="/profile" className="inline-flex min-h-11 items-center self-start font-semibold text-text">{t('source.change')}</Link>
            </>
          ) : (
            <Card className="flex flex-col gap-2">
              <p className="m-0">{t('source.none')}</p>
              <Link to="/profile" className="inline-flex min-h-11 items-center self-start font-semibold text-text">{t('source.add')}</Link>
            </Card>
          )
        }
      </QueryState>
      <StepNav onBack={wizard.back} onNext={wizard.next} disabled={!profile.data} />
    </>
  );
}
