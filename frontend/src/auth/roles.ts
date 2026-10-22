// Role helpers for the UI. This mirrors backend/app/permissions.py ONLY to decide which buttons
// to show — the server enforces every rule, whatever the UI does.
import type { Role, UserOut } from '../api/types'

export const isAdminRole = (role: Role): boolean => role === 'admin' || role === 'super_admin'

/** Where an account lands after signing in: admins on Users, employees on their profile. */
export const homeFor = (role: Role): string => (isAdminRole(role) ? '/admin' : '/overview')

export type AccountAction = 'edit' | 'set_active' | 'reset_password' | 'delete'

const EITHER: Role[] = ['admin', 'super_admin']
const SUPER: Role[] = ['super_admin']

const RULES: Record<AccountAction, Partial<Record<Role, Role[]>>> = {
  edit: { user: EITHER, admin: SUPER },
  set_active: { user: EITHER, admin: EITHER },
  reset_password: { user: EITHER, admin: EITHER },
  delete: { user: SUPER, admin: SUPER },
}

/** Whether `actor` may do `action` to `target` (never the super admin, never yourself). */
/** Only who the accounts are matters (id and role), so any account row will do. */
type Account = Pick<UserOut, 'id' | 'role'>

export function can(actor: Account, action: AccountAction, target: Account): boolean {
  if (target.role === 'super_admin' || target.id === actor.id) return false
  return (RULES[action][target.role] ?? []).includes(actor.role)
}

export const ROLE_LABEL: Record<Role, string> = { user: 'User', admin: 'Admin', super_admin: 'Super admin' }
