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
