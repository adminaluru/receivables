// Role helpers for the UI. This mirrors backend/app/permissions.py ONLY to decide which buttons
// to show — the server enforces every rule, whatever the UI does.
import type { Role, UserOut } from '../api/types'

export const isAdminRole = (role: Role): boolean => role === 'admin' || role === 'super_admin'

/** Where an account lands after signing in: admins on Users, employees on their profile. */
export const homeFor = (role: Role): string => (isAdminRole(role) ? '/admin' : '/profile')

export type AccountAction = 'edit' | 'set_active' | 'force_password_change' | 'reset_password' | 'delete'

const EITHER: Role[] = ['admin', 'super_admin']
const SUPER: Role[] = ['super_admin']

const RULES: Record<AccountAction, Partial<Record<Role, Role[]>>> = {
  edit: { user: EITHER, admin: EITHER },
  set_active: { user: EITHER, admin: SUPER },
  force_password_change: { user: EITHER, admin: EITHER },
  reset_password: { user: EITHER, admin: SUPER },
  delete: { user: SUPER, admin: SUPER },
}

/** Whether `actor` may do `action` to `target` (never the super admin, never yourself). */
export function can(actor: UserOut, action: AccountAction, target: UserOut): boolean {
  if (target.role === 'super_admin' || target.id === actor.id) return false
  return (RULES[action][target.role] ?? []).includes(actor.role)
}

export const ROLE_LABEL: Record<Role, string> = { user: 'User', admin: 'Admin', super_admin: 'Super admin' }
