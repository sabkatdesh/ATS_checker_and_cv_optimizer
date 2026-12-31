// What the legal pages promise. A backend test compares these with what the server does.
export const LEGAL_REVIEWED = false;
export const UPDATED = '31 December 2026';
export const FACTS = {
  minimumAge: 18,
  deletionDays: 7,
  inactivePdfDays: 180,
  costRecordMonths: 13,
  signupGuardDays: 30,
  exportHours: 24,
  backupWeeks: 8,
} as const;
