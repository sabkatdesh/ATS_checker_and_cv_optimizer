import { FACTS } from './facts';
import { Contact, LegalLayout, List, OPERATOR, Section } from './LegalLayout';

export function Component() {
  return (
    <LegalLayout title="Privacy Policy">
      <p className="m-0">CV Optimizer is run by {OPERATOR}, an individual in Bangladesh. This page says what is stored about you, why, who else handles it and how long it is kept.</p>
      <Section title="What is stored, and why">
        <List items={[
          'Your email address and sign-in details, to let you in.',
          'What you put in your profile, job posts you paste, your answers, photos you upload, and the CVs and letters made from them, to make your documents.',
          'Your credit history, to keep your balance correct.',
          'Records of each AI call (which step, how long, what it cost), without any of your text, to control costs.',
          'A scrambled form of your internet address and device, to limit abuse of free credits. The address itself is not stored for this.',
        ]} />
      </Section>
      <Section title="Who else handles it">
        <List items={[
          'Supabase (Singapore): database, sign-in and files.',
          'Railway (Singapore): runs the service.',
          'Amazon Web Services, Bedrock: the AI model that reads your CV text and the job post. Requests are normally handled in the United States, and may be handled in other AWS regions when it is busy.',
          'Cloudflare: serves the website, stores encrypted backups and runs the check that you are a person.',
          'Resend: sends sign-in emails.',
          'Sentry: error reports, without your CV text.',
          'Langfuse: timing and cost of AI calls, without your CV text.',
          'Google, only if you choose to sign in with Google.',
        ]} />
        <p className="m-0">Your data is not sold, and there is no advertising.</p>
      </Section>
      <Section title="How long it is kept">
        <List items={[
          'Your account and documents: until you delete them or your account.',
          `After you ask to delete your account: ${FACTS.deletionDays} days, during which you can change your mind. Then it is removed.`,
          `Finished PDFs of accounts that never paid and have been inactive for ${FACTS.inactivePdfDays} days are removed. The text stays, so the PDF can be made again.`,
          `Cost records of AI calls: ${FACTS.costRecordMonths} months.`,
          `Abuse limits: daily counts ${FACTS.signupGuardDays} days.`,
          'A one-way fingerprint of your device, so that each device gets one signup bonus, is kept as long as the service runs.',
          `Data downloads you ask for: ${FACTS.exportHours} hours.`,
          `Encrypted backups: up to ${FACTS.backupWeeks} weeks. A deleted account can remain in them until they expire.`,
          'Credit and payment records are kept without your identity after deletion, for accounting.',
        ]} />
      </Section>
      <Section title="About the AI">
        <p className="m-0">AI rewrites your CV and letters. It can make mistakes. Read everything before you send it to anyone, and remove anything that is not true.</p>
      </Section>
      <Section title="Your choices">
        <p className="m-0">Wherever you live, you can see and correct your data, download it, delete it, and object to how it is used. Download and deletion are in Settings. For anything else, write to <Contact />.</p>
        <p className="m-0">This service is for people aged {FACTS.minimumAge} or older.</p>
      </Section>
    </LegalLayout>
  );
}
