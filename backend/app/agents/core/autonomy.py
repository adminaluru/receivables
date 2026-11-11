"""Autonomy: what happens to a proposal of each action (D-24 decision 1; P6-01b).

    off      the agent may not propose this action at all
    propose  a person decides (the default for any action not listed)
    act      code accepts it at once and the normal accept path carries it out. Only for the
             actions on ProposalAction.ACT_ALLOWED (internal flags, staff reminders), never for
             anything that reaches a client contact, and never in the demo.

The setting is the company-level policy field `agent_autonomy` (Policies > Alerts and agents).
No AI ever carries anything out, at any level.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ProposalAction
from app.policy.resolve import resolve_policy

OFF, PROPOSE, ACT = "off", "propose", "act"


def level(db: Session, action: str, as_of: date) -> str:
    """The level set for `action` in the run's company on `as_of` (scoped `db`)."""
    levels = resolve_policy(db, as_of=as_of).get("agent_autonomy") or {}
    return levels.get(action, PROPOSE)


def may_act(action: str, reaches_client: bool) -> bool:
    """Whether "act" can apply here, whatever the setting says: checked again at run time, so a
    stored value can never widen the list."""
    return action in ProposalAction.ACT_ALLOWED and not reaches_client and not get_settings().is_demo
