import { useRef, useState } from 'react';
import { useRegisterSW } from 'virtual:pwa-register/react';
import { UpdatePrompt } from '../components/state/UpdatePrompt';

export function PwaUpdate() {
  const asked = useRef(false);
  // Another tab already switched to the new version; this one reloads only when asked to.
  const [elsewhere, setElsewhere] = useState(false);
  const {
    needRefresh: [ready],
    updateServiceWorker,
  } = useRegisterSW({
    onNeedReload: () => (asked.current ? window.location.reload() : setElsewhere(true)),
  });
  const update = () => {
    if (elsewhere) return window.location.reload();
    asked.current = true;
    void updateServiceWorker(true);
  };
  return <UpdatePrompt ready={ready || elsewhere} update={update} />;
}
