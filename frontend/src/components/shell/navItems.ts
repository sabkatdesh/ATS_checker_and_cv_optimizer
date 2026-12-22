import { Briefcase, Coins, FilePlus2, History, House, Mail, Settings, User, type LucideIcon } from 'lucide-react';
import type { FlagName } from '../../app/flags';

export interface NavItem {
  to: string;
  labelKey: 'home' | 'new' | 'history' | 'profile' | 'credits' | 'letters' | 'settings' | 'jobs';
  icon: LucideIcon;
  slot: 'primary' | 'more';
  flag?: FlagName;
}

export const NAV: NavItem[] = [
  { to: '/', labelKey: 'home', icon: House, slot: 'primary' },
  { to: '/new', labelKey: 'new', icon: FilePlus2, slot: 'primary' },
  { to: '/history', labelKey: 'history', icon: History, slot: 'primary' },
  { to: '/profile', labelKey: 'profile', icon: User, slot: 'primary' },
  { to: '/credits', labelKey: 'credits', icon: Coins, slot: 'more' },
  { to: '/cover-letters', labelKey: 'letters', icon: Mail, slot: 'more' },
  { to: '/settings', labelKey: 'settings', icon: Settings, slot: 'more' },
  { to: '/jobs', labelKey: 'jobs', icon: Briefcase, slot: 'more', flag: 'jobs_hub' },
];

export const NAV_ITEM = 'flex min-h-14 flex-col items-center justify-center gap-0.5 rounded-md text-sm text-muted no-underline aria-[current=page]:font-semibold aria-[current=page]:text-text md:min-h-11 md:flex-row md:justify-start md:gap-3 md:px-3 md:text-base md:aria-[current=page]:bg-surface-2';
