import { Button } from '../components/ui/button';

/** Where the security check is drawn, and what to do when it cannot be. */
export function Captcha({ attach, failed, retry }: { attach: (el: HTMLDivElement | null) => void; failed: boolean; retry: () => void }) {
  return (
    <>
      <div ref={attach} />
      {failed && (
        <div className="flex flex-col items-start gap-2">
          <p role="alert" className="m-0">The security check could not load. Turn off content blockers, then try again.</p>
          <Button variant="secondary" type="button" onClick={retry}>Try again</Button>
        </div>
      )}
    </>
  );
}
