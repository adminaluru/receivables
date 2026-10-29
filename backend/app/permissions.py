"""Who may do what to whom: the role permission table, in one place.

Every privileged account action calls `authorize` before changing anything, so the rules can't
drift between routes. Hiding buttons in the UI is a convenience only; this is the enforcement.

    action                      target=user          target=admin         target=owner
    create                      admin, owner   admin, owner   — (never via the API)
    edit name                   admin, owner   admin, owner   nobody
    edit email (and profile)    admin, owner   owner          nobody
    deactivate / reactivate     admin, owner   admin, owner   nobody
    issue temporary password    admin, owner   admin, owner   nobody
    delete                      owner          owner          nobody

Nobody acts on their own account through these actions (own password: /api/auth/change-password).
The owner account is changed only by scripts/recover_owner.py on the host.
"""
from app.errors import Forbidden
from app.models import AUDIT_POLICY_TARGET, Role, User


class Perm:
    EDIT = "edit"            # sign-in email, and the employee profile assignment
    EDIT_NAME = "edit_name"
    SET_ACTIVE = "set_active"
    RESET_PASSWORD = "reset_password"
    DELETE = "delete"


_EITHER = frozenset(Role.ADMINS)
_OWNER = frozenset({Role.OWNER})

# (action, target role) -> roles allowed to do it. No entry has the owner as target.
_RULES: dict[tuple[str, str], frozenset[str]] = {
    (Perm.EDIT, Role.USER): _EITHER,
    (Perm.EDIT, Role.ADMIN): _OWNER,  # an admin's sign-in email is changed by the owner only
    (Perm.EDIT_NAME, Role.USER): _EITHER,
    (Perm.EDIT_NAME, Role.ADMIN): _EITHER,  # the owner is emailed when an admin does it
    (Perm.SET_ACTIVE, Role.USER): _EITHER,
    (Perm.SET_ACTIVE, Role.ADMIN): _EITHER,
    (Perm.RESET_PASSWORD, Role.USER): _EITHER,
    (Perm.RESET_PASSWORD, Role.ADMIN): _EITHER,
    (Perm.DELETE, Role.USER): _OWNER,
    (Perm.DELETE, Role.ADMIN): _OWNER,
}

# Roles an account may be CREATED with, and who may create them. owner is absent on purpose.
_CREATE: dict[str, frozenset[str]] = {Role.USER: _EITHER, Role.ADMIN: _EITHER}


def authorize(actor: User, action: str, target: User) -> None:
    if target.role == Role.OWNER:
        raise Forbidden("The owner account can only be changed with the recovery script on the server")
    if target.id == actor.id:
        raise Forbidden("You can't do this to your own account")
    if actor.role not in _RULES.get((action, target.role), frozenset()):
        raise Forbidden("Your role can't do this")


def authorize_create(actor: User, role: str) -> None:
    if actor.role not in _CREATE.get(role, frozenset()):
        raise Forbidden("Your role can't create this kind of account")


def visible_audit_roles(viewer: User) -> tuple[str, ...]:
    """Target roles whose audit entries `viewer` may read. Actions on admins and the owner
    (and use of the recovery script) are for the owner only."""
    if viewer.role == Role.OWNER:
        return (Role.USER, Role.ADMIN, Role.OWNER, AUDIT_POLICY_TARGET)
    if viewer.role == Role.ADMIN:
        return (Role.USER, AUDIT_POLICY_TARGET)  # policy changes: the owner and every admin
    return ()
