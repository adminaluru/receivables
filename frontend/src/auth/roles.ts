// Role helpers for the UI. This mirrors backend/app/permissions.py ONLY to decide which buttons
// to show — the server enforces every rule, whatever the UI does.
import type { Role, UserOut } from '../api/types'

export const isAdminRole = (role: Role): boolean => role === 'admin' || role === 'owner'

/** Where an account lands after signing in: admins on Users, employees on their profile. */
export const homeFor = (role: Role): string => (isAdminRole(role) ? '/admin' : '/overview')

/** 'edit' = the sign-in email (and the employee profile); 'edit_name' = the name only. */
export type AccountAction = 'edit' | 'edit_name' | 'set_active' | 'reset_password' | 'delete'

const EITHER: Role[] = ['admin', 'owner']
const OWNER: Role[] = ['owner']

const RULES: Record<AccountAction, Partial<Record<Role, Role[]>>> = {
  edit: { user: EITHER, admin: OWNER },
  edit_name: { user: EITHER, admin: EITHER },
  set_active: { user: EITHER, admin: EITHER },
  reset_password: { user: EITHER, admin: EITHER },
  delete: { user: OWNER, admin: OWNER },
}

/** Whether `actor` may do `action` to `target` (never the owner, never yourself). */
/** Only who the accounts are matters (id and role), so any account row will do. */
type Account = Pick<UserOut, 'id' | 'role'>

export function can(actor: Account, action: AccountAction, target: Account): boolean {
  if (target.role === 'owner' || target.id === actor.id) return false
  return (RULES[action][target.role] ?? []).includes(actor.role)
}

export const ROLE_LABEL: Record<Role, string> = { user: 'User', admin: 'Admin', owner: 'Owner' }
