"""The agents the runner knows (P6-01c). An agent runs only if it is on this list, and only with the
tools it declares. Each one says its version, its prompt version (a file in app/agents/prompts/<name>/
<version>.md, kept in the repo so every run can name the exact prompt it used), and its triggers:
`daily` (queued each day at the company's agents_daily_time) and/or the events it listens to.

The first real agent (Deadline guard) comes in Step 7; tests register made-up ones.
"""
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
_NAME = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


@dataclass(frozen=True)
class AgentDef:
    name: str
    version: str
    tools: tuple[str, ...]
    run: Callable[[Any, dict], None]  # (AgentContext, the job's payload)
    prompt_version: str = ""
    daily: bool = False
    events: tuple[str, ...] = field(default_factory=tuple)
    # (db, proposal) -> why its condition no longer holds, or None while it still does. Used when a
    # person accepts one of this agent's proposals (services/proposals.accept) and by its own daily
    # re-check: a proposal no longer true is closed as resolved, never carried out.
    no_longer_true: Callable[[Any, Any], str | None] | None = None
    # Facts of its proposals that the app itself can never change once a proposal exists: an accept
    # refused because one changed is logged as fact_changed_outside_app (services/proposals.py).
    outside_app_facts: frozenset[str] = frozenset()
    # Off in production until the company's owner turns it on (agent_autonomy, agents/core/autonomy.py).
    off_in_production: bool = False


AGENTS: dict[str, AgentDef] = {}


def register(agent: AgentDef) -> AgentDef:
    if not _NAME.match(agent.name):
        raise ValueError(f"Agent name {agent.name!r}: lowercase letters, digits and dashes")
    if agent.name in AGENTS:
        raise ValueError(f"Agent {agent.name} is registered twice")
    from app.tools import REGISTRY
    unknown = [t for t in agent.tools if t not in REGISTRY]
    if unknown:
        raise ValueError(f"Agent {agent.name} names unknown tools: {', '.join(unknown)}")
    AGENTS[agent.name] = agent
    return agent


def unregister(name: str) -> None:
    AGENTS.pop(name, None)


@contextmanager
def replaced(agent: AgentDef) -> Iterator[AgentDef]:
    """Tests: `agent` stands in for a registered one of the same name, which is put back afterwards."""
    saved = AGENTS.pop(agent.name, None)
    register(agent)
    try:
        yield agent
    finally:
        AGENTS.pop(agent.name, None)
        if saved is not None:
            AGENTS[saved.name] = saved


def daily_agents() -> list[AgentDef]:
    return [a for a in AGENTS.values() if a.daily]


def listening_to(event: str) -> list[AgentDef]:
    return [a for a in AGENTS.values() if event in a.events]


def prompt(agent: str, version: str) -> str:
    """The prompt file an agent's version names."""
    path = PROMPTS / agent / f"{version}.md"
    if not path.is_file():
        raise FileNotFoundError(f"No prompt {version} for {agent} (expected {path})")
    return path.read_text(encoding="utf-8")
