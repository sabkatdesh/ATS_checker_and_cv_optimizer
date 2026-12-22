import { useTranslation } from 'react-i18next';
import { NavLink } from 'react-router';
import { NAV_ITEM } from './navItems';
import type { NavItem } from './navItems';

export function NavLinkItem({ item, onClick }: { item: NavItem; onClick?: () => void }) {
  const { t } = useTranslation();
  return (
    <NavLink to={item.to} end={item.to === '/'} className={NAV_ITEM} onClick={onClick}>
      <item.icon size={20} aria-hidden />
      <span>{t(`nav.${item.labelKey}`)}</span>
    </NavLink>
  );
}
