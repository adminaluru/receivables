// The product's name, in ONE place. Everything that shows the name (app bar, sign-in, landing
// page, browser tab via vite.config.ts) reads it from here, so a rename is a one-line change.
// The backend has its own copy for emails: backend/app/branding.py.
export const APP_NAME = 'Hourwisely'

/** Name in the footer copyright. The product name for now; add "Inc"/"LLC" only once the
 *  company is formally registered. Empty would show a visible "legal name needed" marker. */
export const LEGAL_NAME = APP_NAME
export const COPYRIGHT_YEAR = 2026
