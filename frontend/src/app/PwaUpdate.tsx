import { useRegisterSW } from 'virtual:pwa-register/react';
import { UpdatePrompt } from '../components/state/UpdatePrompt';

export function PwaUpdate() {
  const {
    needRefresh: [ready],
    updateServiceWorker,
  } = useRegisterSW();
  return <UpdatePrompt ready={ready} update={() => void updateServiceWorker(true)} />;
}
