import type { IconName } from './Icons'

export const navLinks: { to: string; label: string; short: string; icon: IconName; end?: boolean }[] = [
  { to: '/supervisor', label: 'Dashboard', short: 'Dashboard', icon: 'grid', end: true },
  { to: '/supervisor/queue', label: 'Review Queue', short: 'Queue', icon: 'list' },
  { to: '/supervisor/archive', label: 'Verified Archive', short: 'Archive', icon: 'search' },
  { to: '/supervisor/profile', label: 'Profile', short: 'Profile', icon: 'user' },
]
