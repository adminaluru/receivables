"""The one doorway from an agent to an AI model (P6-01c, P6-13, P6-14). Agents never call a model any
other way; the Ask bar (Step 8) will use it too.

Before every call:
    * the run is still open, in its company, within its time limit, and not stopped (ensure_open);
    * in production, the provider is on LLM_PRODUCTION_PROVIDERS (real company data only goes to an
      approved model; blank = no AI in production);
    * the company is under its monthly AI limit (agents/core/budget.py). If not, NO call is made and a
      clear "AI limit reached" result comes back, which the Ask bar can show to the person; the run
      ends as over_budget.
The call itself:
    * text a person typed goes in only wrapped as data (agents/core/guards.py);
    * it has a time limit (AGENT_MODEL_CALL_SECONDS, default 2 minutes): a hung call is abandoned and
      the run fails with "timed out" (a temporary error: the job may be retried);
    * "too many requests" is retried after 2, 4, 8 ... seconds, up to AGENT_QUOTA_WAIT_SECONDS in all,
      then the run stops with "provider quota reached".
After it: tokens and cost are added to the run (saved at once, so the limit sees them), and the owner
is emailed at 80% and 100% of the limit.
"""
import concurrent.futures
import time
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select

from app.agents.core import budget, guards, runs
from app.config import get_settings
from app.models import Company

AI_LIMIT_MESSAGE = ("AI limit reached: this company's agents have used this month's AI budget. "
                    "Nothing more is asked of the AI until next month; the platform team can raise the limit.")


@dataclass(frozen=True)
class ModelResult:
    status: Literal["ok", "ai_limit_reached"]
    text: str = ""
    message: str = ""


class ModelTimedOut(TimeoutError):
    """One model call took longer than AGENT_MODEL_CALL_SECONDS. Temporary: the job may be retried."""


class QuotaReached(Exception):
    """The provider kept answering "too many requests". The run stops; no retry."""


class ProviderNotAllowed(Exception):
    """Production data may only go to an approved model provider (LLM_PRODUCTION_PROVIDERS)."""


def _sleep(seconds: float) -> None:  # replaced in tests
    time.sleep(seconds)


def _is_rate_limit(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return "ratelimit" in name or "resourceexhausted" in name or "429" in text or "too many requests" in text


def _invoke(system: str, user: str) -> tuple[str, int, int]:
    """(answer, input tokens, output tokens) from the configured text model. "mock" answers nothing,
    for nothing. Replaced in tests."""
    s = get_settings()
    if s.llm_provider == "mock":
        return "", 0, 0
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.llm.factory import get_chat_model
    reply = get_chat_model(s.llm_text_model or None).invoke([SystemMessage(content=system), HumanMessage(content=user)])
    usage = getattr(reply, "usage_metadata", None) or {}
    text = reply.content if isinstance(reply.content, str) else "".join(
        part.get("text", "") for part in reply.content if isinstance(part, dict))
    return text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))


def _with_time_limit(system: str, user: str, seconds: float) -> tuple[str, int, int]:
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="model-call")
    try:
        return pool.submit(_invoke, system, user).result(timeout=seconds)
    except concurrent.futures.TimeoutError:
        raise ModelTimedOut("timed out: the AI model did not answer in time") from None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # a hung call is abandoned, never waited for


def provider() -> tuple[str, str]:
    s = get_settings()
    return s.llm_provider, s.llm_text_model or s.llm_model


def ask(ctx, *, system: str, user: str, untrusted: dict[str, str] | None = None) -> ModelResult:
    """Ask the model, under every rule above. `untrusted`: typed text by where it came from
    (e.g. {"client_approval.note": "..."}), added to the message wrapped as data."""
    s = get_settings()
    ctx.ensure_open()
    name, model_name = provider()
    ctx.provider, ctx.model = name, model_name
    if s.app_env == "production":
        allowed = {p.strip() for p in s.llm_production_providers.split(",") if p.strip()}
        if name not in allowed:
            raise ProviderNotAllowed(f"{name} is not approved for production data")
    company = ctx.db.scalar(select(Company).where(Company.id == ctx.company_id))
    if budget.over_limit(ctx.db, company):
        ctx.ai_limit_reached = True
        return ModelResult(status="ai_limit_reached", message=AI_LIMIT_MESSAGE)
    message = user
    if untrusted:
        message += "\n\n" + "\n\n".join(guards.wrap(text, source) for source, text in untrusted.items())
    waited, wait = 0.0, 2.0
    while True:
        try:
            text, tokens_in, tokens_out = _with_time_limit(guards.system_prompt(system), message,
                                                           s.agent_model_call_seconds)
            break
        except ModelTimedOut:
            raise
        except Exception as exc:
            if not _is_rate_limit(exc):
                raise
            if waited + wait > s.agent_quota_wait_seconds:
                raise QuotaReached("provider quota reached") from None
            _sleep(wait)
            waited += wait
            wait *= 2
    cost = round(tokens_in * s.llm_price_input_per_mtok + tokens_out * s.llm_price_output_per_mtok)
    ctx.model_calls += 1
    ctx.tokens_in += tokens_in
    ctx.tokens_out += tokens_out
    ctx.cost_micros += cost
    runs.add_usage(ctx.run_id, tokens_in, tokens_out, cost)
    ctx.db.expire(company)
    budget.alert_if_due(ctx.db, company)
    return ModelResult(status="ok", text=text)
