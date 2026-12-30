import { FACTS } from './facts';
import { Contact, LegalLayout, List, OPERATOR, Section } from './LegalLayout';

export function Component() {
  return (
    <LegalLayout title="Terms of Service">
      <p className="m-0">These terms are between you and {OPERATOR}. By using CV Optimizer you accept them.</p>
      <Section title="Who can use it">
        <p className="m-0">You must be {FACTS.minimumAge} or older, and use one account for yourself.</p>
      </Section>
      <Section title="Your content">
        <p className="m-0">What you write stays yours. You allow it to be stored and processed only to provide the service. You are responsible for it being true and yours to use.</p>
      </Section>
      <Section title="Credits">
        <List items={[
          'Credits are used to make CVs and letters. The price is shown before you start.',
          'Free credits have no money value and cannot be exchanged or moved.',
          'If a job fails on our side, its credits are returned.',
          'Credits cannot be bought during the beta.',
        ]} />
      </Section>
      <Section title="Fair use">
        <p className="m-0">Do not use the service to make false documents, to attack it, to get free credits with more than one account, or to process other people's data without their permission.</p>
      </Section>
      <Section title="This is a beta">
        <p className="m-0">The service is provided as it is, may change or stop, and may pause new work when its spending limit is reached. AI output can be wrong. No job or interview is promised.</p>
      </Section>
      <Section title="Ending">
        <p className="m-0">You can delete your account in Settings at any time. An account that breaks these terms can be closed.</p>
      </Section>
      <Section title="Contact">
        <p className="m-0">Write to <Contact />.</p>
      </Section>
    </LegalLayout>
  );
}
