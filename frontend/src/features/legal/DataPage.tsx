import { FACTS } from './facts';
import { Contact, LegalLayout, List, Section } from './LegalLayout';

export function Component() {
  return (
    <LegalLayout title="Your data and cookies">
      <Section title="No tracking">
        <p className="m-0">There are no analytics and no advertising cookies, so there is no cookie banner.</p>
      </Section>
      <Section title="What your browser keeps">
        <List items={[
          'Your sign-in, so you stay signed in.',
          'Your choices, such as the colour theme and the last template.',
          'The app itself, so it opens quickly.',
          'Cloudflare Turnstile runs its check that you are a person on the sign-in forms.',
        ]} />
        <p className="m-0">Clearing your browser data removes all of this and signs you out.</p>
      </Section>
      <Section title="Download or delete">
        <p className="m-0">Open Settings. You can download a zip file of your data twice a day, or delete your account. Deletion happens after {FACTS.deletionDays} days.</p>
        <p className="m-0">For help, write to <Contact />.</p>
      </Section>
    </LegalLayout>
  );
}
