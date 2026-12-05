"""Autonomy: what happens to a proposal of each action (D-24 decision 1; P6-01b), and whether an agent
runs at all for a company (owner, 2026-11-18).

    off      the agent may not propose this action at all (or, for an agent: it doesn't run)
    propose  a person decides (the default for any action not listed)
    act      code accepts it at once and the normal accept path carries it out. Only for the
             actions on ProposalAction.ACT_ALLOWED (internal flags, staff reminders), never for
             anything that reaches a client contact, and never in the demo.

The setting is the company-level policy field `agent_autonomy` (Policies > Alerts and agents), a map
whose keys are actions (`internal_flag: act`) or agents, written with underscores (`deadline_guard:
propose`). A proposal gets the lower of its agent's level and its action's level.

An agent not listed adds no limit of its own: its actions' levels decide (propose unless set). The one
exception: an agent marked off_in_production is OFF in production until the owner turns it on. Demo and
development hold only fictional companies, so there it proposes like any other agent.
No AI ever carries anything out, at any level.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ProposalAction
from app.policy.resolve import resolve_policy

OFF, PROPOSE, ACT = "off", "propose", "act"
_ORDER = {OFF: 0, PROPOSE: 1, ACT: 2}


def agent_key(agent: str) -> str:
    """An agent's key in agent_autonomy: "deadline-guard" -> "deadline_guard"."""
    return agent.replace("-", "_")


def _in_production() -> bool:  # replaced in tests
    from app import config
    return config.get_settings().app_env == "production"


def _levels(db: Session, as_of: date) -> dict:
    return resolve_policy(db, as_of=as_of).get("agent_autonomy") or {}


def agent_level(db: Session, agent: str, as_of: date) -> str:
    """The level set for `agent` in the run's company on `as_of` (scoped `db`). Not set: act (no limit of
    its own, its actions' levels decide), or off for an off_in_production agent in production."""
    from app.agents.core.agents import AGENTS
    set_ = _levels(db, as_of).get(agent_key(agent))
    if set_ is not None:
        return set_
    known = AGENTS.get(agent)
    return OFF if known is not None and known.off_in_production and _in_production() else ACT


def level(db: Session, action: str, as_of: date, agent: str | None = None) -> str:
    """The level for `action` (scoped `db`): the lower of the action's and, given one, the agent's."""
    action_level = _levels(db, as_of).get(action, PROPOSE)
    if agent is None:
        return action_level
    return min(action_level, agent_level(db, agent, as_of), key=_ORDER.__getitem__)


def may_act(action: str, reaches_client: bool) -> bool:
    """Whether "act" can apply here, whatever the setting says: checked again at run time, so a
    stored value can never widen the list."""
    return action in ProposalAction.ACT_ALLOWED and not reaches_client and not get_settings().is_demo
