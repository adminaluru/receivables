// Design tokens: the raw colours, type and shape of the product look. theme.ts turns them into the
// MUI theme; pages use theme values (primary.main, brand.ink, …), never these hex codes directly.
// Text colours here meet 4.5:1 contrast on the backgrounds they are paired with.

export const color = {
  ink: '#0B1D26',          // dark sections, primary text
  panel: '#11293A',        // deep panel on dark sections
  accent: '#3FD3B5',       // teal accent, on dark backgrounds only
  teal: '#0F7B6C',         // on light: links, labels, primary buttons
  tealDark: '#0A5C51',     // on light: hover, "paid", success text
  mist: '#EEF3F2',         // light sections, page background
  white: '#FFFFFF',
  mutedOnLight: '#3B5560',
  mutedOnDark: '#B7C9CC',
  border: '#DCE5E4',       // dividers and card edges (decorative)
  inputBorder: '#7C9196',  // form field outlines: 3:1 against white, so fields stay visible
  warning: { text: '#8A4B00', bg: '#FFF4E5' },
  critical: { text: '#A3261A', bg: '#FDECEA' },
  success: { text: '#0A5C51', bg: '#E3F5F1' },
} as const

/** Receivables aging, in bucket order: no due date yet (neutral), not yet due, then 1–30, 31–60,
 *  61–90 and over 90 days late. Checked with the dataviz palette validator (light surface): every
 *  check passes; amber is under 3:1 on white, so the bar always has a labelled legend with amounts. */
export const agingRamp = ['#7C9196', '#1F9E8A', '#C9971A', '#D0442E', '#8E2F8C', '#3F5FC4'] as const

export const font = {
  sans: '"Manrope", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  mono: '"JetBrains Mono", ui-monospace, "SFMono-Regular", Consolas, monospace',
} as const

export const radius = {
  pill: 999,
  card: 20,
  input: 12,
} as const

/** Smallest height for buttons and other tap targets. */
export const MIN_TAP = 44
