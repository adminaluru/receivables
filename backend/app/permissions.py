"""Who may do what to whom: the role permission table, in one place.

Every privileged account action calls `authorize` before changing anything, so the rules can't
drift between routes. Hiding buttons in the UI is a convenience only; this is the enforcement.

    action                      target=user          target=admin         target=super admin
    create                      admin, super admin   admin, super admin   — (never via the API)
    edit name/email             admin, super admin   admin, super admin   nobody
    deactivate / reactivate     admin, super admin   super admin          nobody
    force password change       admin, super admin   admin, super admin   nobody
    issue temporary password    admin, super admin   super admin          nobody
    delete                      super admin          super admin          nobody

Nobody acts on their own account through these actions (own password: /api/auth/change-password).
The super admin account is changed only by scripts/recover_super_admin.py on the host.
"""
from app.errors import Forbidden
from app.models import Role, User


class Perm:
    EDIT = "edit"
    SET_ACTIVE = "set_active"
    FORCE_PASSWORD_CHANGE = "force_password_change"
    RESET_PASSWORD = "reset_password"
    DELETE = "delete"


_EITHER = frozenset(Role.ADMINS)
_SUPER = frozenset({Role.SUPER_ADMIN})

# (action, target role) -> roles allowed to do it. No entry has the super admin as target.
_RULES: dict[tuple[str, str], frozenset[str]] = {
    (Perm.EDIT, Role.USER): _EITHER,
    (Perm.EDIT, Role.ADMIN): _EITHER,
    (Perm.SET_ACTIVE, Role.USER): _EITHER,
    (Perm.SET_ACTIVE, Role.ADMIN): _SUPER,
    (Perm.FORCE_PASSWORD_CHANGE, Role.USER): _EITHER,
    (Perm.FORCE_PASSWORD_CHANGE, Role.ADMIN): _EITHER,
    (Perm.RESET_PASSWORD, Role.USER): _EITHER,
    (Perm.RESET_PASSWORD, Role.ADMIN): _SUPER,
    (Perm.DELETE, Role.USER): _SUPER,
    (Perm.DELETE, Role.ADMIN): _SUPER,
}

# Roles an account may be CREATED with, and who may create them. super_admin is absent on purpose.
_CREATE: dict[str, frozenset[str]] = {Role.USER: _EITHER, Role.ADMIN: _EITHER}


def authorize(actor: User, action: str, target: User) -> None:
    if target.role == Role.SUPER_ADMIN:
        raise Forbidden("The super admin account can only be changed with the recovery script on the server")
    if target.id == actor.id:
        raise Forbidden("You can't do this to your own account")
    if actor.role not in _RULES.get((action, target.role), frozenset()):
        raise Forbidden("Your role can't do this")


def authorize_create(actor: User, role: str) -> None:
    if actor.role not in _CREATE.get(role, frozenset()):
        raise Forbidden("Your role can't create this kind of account")


def visible_audit_roles(viewer: User) -> tuple[str, ...]:
    """Target roles whose audit entries `viewer` may read. Actions on admins and the super admin
    (and use of the recovery script) are for the super admin only."""
    if viewer.role == Role.SUPER_ADMIN:
        return (Role.USER, Role.ADMIN, Role.SUPER_ADMIN)
    if viewer.role == Role.ADMIN:
        return (Role.USER,)
    return ()
