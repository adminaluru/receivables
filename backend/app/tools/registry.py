"""The tool registry (Phase 6 Step 3, P6-01a; docs/phase6-agent-architecture-proposal.md, L3).

A tool is a plain function `fn(ctx, args) -> result` with typed input (a Pydantic model) and typed
output. It is the ONLY way an agent, the Ask bar, the test harness or (later) an MCP server reaches
company data. Rules:

    * Two kinds only: "read" (look things up) and "propose" (create a proposal; Step 4). There is
      no "write" kind: an agent never changes data itself.
    * Every tool says whom it serves:
          "admin"  owners and admins, and a company's system agent (the work an admin would look at)
          "self"   the person a delegated run acts for, and only their own records: the person comes
                   from the context, never from the tool's input. A system run has no person.
    * Every tool exports a JSON schema for its input and output (MCP and the Ask bar need exactly
      that), and has a plain description an AI model can read.
    * No AI library is imported here or in any tool, so the framework can change later.

`call` is the single doorway: it checks that the run may use the tool (the agent's own allowlist,
then the audience against the identity), validates the input, and runs the tool in the context's
company-scoped session. Every call, allowed or refused, is one step of the run's trace (P6-14).

Untrusted fields (P6-12, owner 2026-11-11): every free-text field a person typed (comments, notes,
reasons, descriptions, addresses, uploaded file names, email bodies), never the short checked ones
(names, ids, numbers, dates). Each read tool lists the ones it returns; once a run has read one, it
may only propose (services/proposals.py) and that text reaches a model only wrapped as data
(agents/core/guards.py). tests/test_agent_runner.py fails on a free-text field a tool doesn't list.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, get_type_hints

from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models import Role
from app.read_only import agent_read

if TYPE_CHECKING:
    from app.tools.context import AgentContext

Kind = Literal["read", "propose"]
Audience = Literal["admin", "self"]
KINDS: tuple[str, ...] = ("read", "propose")
AUDIENCES: tuple[str, ...] = ("admin", "self")


class ToolRefused(Exception):
    """The run may not use this tool (unknown tool, not on the agent's list, or not for this
    identity). Never shows another company's data or says whether a record exists."""


class ToolInputError(ValueError):
    """The tool's input didn't match its schema."""


class NoArgs(BaseModel):
    """For tools that take no input."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    kind: str
    audience: str
    args_model: type[BaseModel]
    result_type: Any
    fn: Callable[..., Any]
    untrusted: tuple[str, ...] = ()  # the free-text fields it returns (field names in its result)

    def schema(self) -> dict:
        """Name, description, kind, audience, untrusted fields, and JSON schemas for the input and output."""
        return {"name": self.name, "description": self.description, "kind": self.kind, "audience": self.audience,
                "untrusted_fields": list(self.untrusted), "input_schema": self.args_model.model_json_schema(),
                "output_schema": TypeAdapter(self.result_type).json_schema()}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, *, kind: Kind, audience: Audience,
         untrusted: tuple[str, ...] = ()) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register `fn(ctx, args: SomeArgs) -> SomeResult` under `name`. The description is the
    function's docstring; the input and output types come from its annotations. `untrusted`: the
    free-text fields of its result (see the module docstring)."""
    if kind not in KINDS or audience not in AUDIENCES:
        raise ValueError(f"Tool {name}: kind must be one of {KINDS}, audience one of {AUDIENCES}")

    def register(fn: Callable[..., Any]) -> Callable[..., Any]:
        if name in REGISTRY:
            raise ValueError(f"Tool {name} is registered twice")
        hints = get_type_hints(fn)
        args_model, result_type = hints.get("args"), hints.get("return")
        if not (isinstance(args_model, type) and issubclass(args_model, BaseModel)) or result_type is None:
            raise TypeError(f"Tool {name}: annotate `args` with a Pydantic model and the return type")
        description = " ".join((fn.__doc__ or "").split())
        if not description:
            raise ValueError(f"Tool {name}: write a description (the function's docstring)")
        REGISTRY[name] = Tool(name, description, kind, audience, args_model, result_type, fn, tuple(untrusted))
        return fn
    return register


def may_use(ctx: "AgentContext", t: Tool) -> bool:
    """The agent's own list first, then the audience against the identity."""
    if t.name not in ctx.allowed_tools:
        return False
    if t.audience == "self":
        return ctx.person is not None  # a system run acts for nobody: it has no "own" records
    # "admin": the company's system agent, or a delegated run for an owner or admin
    return ctx.person is None or ctx.person.role in Role.ADMINS


def available(ctx: "AgentContext") -> list[Tool]:
    """The tools this run may use (what an agent or the Ask bar is offered)."""
    return [t for t in REGISTRY.values() if may_use(ctx, t)]


def _has_text(value: Any, fields: tuple[str, ...]) -> bool:
    """Whether a result holds any non-empty value in one of these fields."""
    if isinstance(value, BaseModel):
        return any((n in fields and isinstance(v, str) and v.strip()) or _has_text(v, fields) for n, v in value)
    if isinstance(value, (list, tuple)):
        return any(_has_text(v, fields) for v in value)
    return False


def call(ctx: "AgentContext", name: str, args: dict | BaseModel | None = None) -> Any:
    """Run one tool for this context. Refused before anything is read when the run may not use it.
    Stops, time limits and the run's end are checked first (AgentContext.ensure_open)."""
    ctx.ensure_open()
    shown = args.model_dump(mode="json") if isinstance(args, BaseModel) else dict(args or {})
    started = time.perf_counter()
    t = REGISTRY.get(name)
    if t is None or not may_use(ctx, t):
        ctx.trace(name, shown, "refused", "not available to this run", started)
        raise ToolRefused(f"Tool {name!r} is not available to this run")
    try:
        parsed = args if isinstance(args, t.args_model) else t.args_model.model_validate(
            args.model_dump() if isinstance(args, BaseModel) else (args or {}))
    except ValidationError as exc:
        ctx.trace(name, shown, "refused", "input didn't match the tool's schema", started)
        raise ToolInputError(f"Tool {name!r}: {exc.errors(include_url=False)}") from exc
    try:
        if t.kind == "read":
            with agent_read(ctx.db):  # agent reads never write (app/read_only.py)
                result = t.fn(ctx, parsed)
        else:
            result = t.fn(ctx, parsed)
    except Exception as exc:
        ctx.trace(name, shown, "error", f"{type(exc).__name__}: {exc}", started)
        raise
    ctx.trace(name, shown, "ok", "", started)
    ctx.note_seen(result)
    if t.untrusted and _has_text(result, t.untrusted):
        ctx.read_untrusted = True
    return result
