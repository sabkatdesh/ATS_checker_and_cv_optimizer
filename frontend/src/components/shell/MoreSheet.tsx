import { useTranslation } from 'react-i18next';
import { Dialog } from '../ui/dialog';
import { NavLinkItem } from './NavLinkItem';
import type { NavItem } from './navItems';

export function MoreSheet({ items, onClose }: { items: NavItem[]; onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <Dialog sheet open onOpenChange={(open) => !open && onClose()} title={t('nav.more')} closeLabel={t('close')}>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {items.map((item) => (
          <li key={item.to}><NavLinkItem item={item} onClick={onClose} /></li>
        ))}
      </ul>
    </Dialog>
  );
}
