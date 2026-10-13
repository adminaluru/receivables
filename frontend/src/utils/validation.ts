// Field rules for forms, matching the server's (backend/app/schemas.py) so people see the problem
// next to the field before submitting. The server still checks everything; this is for usability.
// Each function returns an error message, or '' when the value is fine.

const PHONE_CHARS = /^\+?[0-9\s().-]+$/
// Letters (any language), spaces, apostrophes, hyphens and dots; at least one letter.
const NAME_CHARS = /^\p{L}+(?:[\s'.-]+\p{L}+)*\.?$/u
// Deliberately simple: something@something.something. The server does the strict check.
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function phoneError(value: string): string {
  const v = value.trim()
  if (!v) return ''
  const digits = v.replace(/\D/g, '').length
  return PHONE_CHARS.test(v) && digits >= 7 && digits <= 15
    ? ''
    : 'Enter a valid phone number: digits, spaces and + ( ) - . only (7 to 15 digits)'
}

export function nameError(value: string, required = false): string {
  const v = value.trim()
  if (!v) return required ? 'Name is required' : ''
  return NAME_CHARS.test(v) ? '' : 'Use letters, spaces, apostrophes, hyphens and dots only'
}

export function emailError(value: string, required = false): string {
  const v = value.trim()
  if (!v) return required ? 'E-mail is required' : ''
  return EMAIL.test(v) ? '' : 'Enter a valid e-mail address, like name@example.com'
}

export const requiredError = (value: string, label: string): string => (value.trim() ? '' : `${label} is required`)

/** For date inputs (YYYY-MM-DD strings): the end must not come before the start. */
export function dateOrderError(start: string, end: string): string {
  if (end && !start) return 'Set the start date first'
  return start && end && end < start ? "End date can't be before the start date" : ''
}

/** Turns a map of field → error into MUI TextField props, shown only once `show` is true. */
export function fieldErrors<K extends string>(errors: Partial<Record<K, string>>, show: boolean) {
  return (field: K) => {
    const message = show ? errors[field] ?? '' : ''
    return message ? { error: true, helperText: message } : {}
  }
}

export const hasErrors = (errors: Record<string, string | undefined>) => Object.values(errors).some(Boolean)
