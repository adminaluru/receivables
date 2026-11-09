"""The public demo's rules (APP_ENV=demo). Its accounts are shared: every visitor signs in as the same
company owner (or the one demo employee), with the same password. So nobody may change what the next visitor needs (the
password, the profile), and the website's forms are off: nobody should send a real message to a
demo. Everything else a visitor does is put back by the nightly reset (scripts/demo_reset.py)."""
from app.config import get_settings
from app.errors import Forbidden, NotFound
from app.models import Role, User

# The one employee prospects may sign in as, to see the employee side (timesheet, receipts, the camera):
# Northwind's steady employee in scripts/seed.py (active, rates approved, no password change pending).
DEMO_EMPLOYEE_EMAIL = "priya.sharma@northwind.example"

SHARED_ACCOUNT = "This is a shared demo account, so its password and profile can't be changed."


def may_sign_in(user: User) -> bool:
    """Outside the demo, everyone. In the demo: company owners and the one demo employee."""
    if not get_settings().is_demo:
        return True
    return user.role == Role.OWNER or user.email == DEMO_EMPLOYEE_EMAIL


def refuse_for_shared_accounts() -> None:
    """The demo's accounts keep their password and profile for the next visitor."""
    if get_settings().is_demo:
        raise Forbidden(SHARED_ACCOUNT)


def website_forms_off() -> None:
    """Book a demo, Ask us anything, Contact Us, Free Business Assessment: not on the demo."""
    if get_settings().is_demo:
        raise NotFound("The website's forms are off in the demo")
