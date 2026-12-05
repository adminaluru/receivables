"""Shared drafting for every agent (P6-21, built in Step 7): ask the model for one short text written
with placeholders, check it, retry once with the reason, and fall back to a fixed sentence.

    1. The model writes a draft. Names and numbers never reach it: it writes {{placeholders}}, and the
       app fills them in when a person views the proposal (agents/core/placeholders.py).
    2. The draft is checked (problems()):
         * every required placeholder of its kind is there, and no placeholder outside its kind's list;
         * no number outside a placeholder, and no broken braces;
         * at most `max_sentences` sentences;
         * the edge-value check: the draft is filled with edge values (0, 1 and 2 for days and people;
           1 and 8.5 for hours) and each filled text goes through the text guards (agents/core/checks.py)
           and a doubled-unit check ("3 days days").
    3. A draft that fails is retried ONCE. The reason sent is a fixed sentence per check, never the
       draft itself (it may echo untrusted text). Every check runs again on the second draft.
    4. If the second draft fails too, the AI limit is reached, or no AI provider is approved (production),
       the kind's fixed fallback sentence is used: a correct proposal is never dropped because of wording.

Both tries go through the model doorway, so both are charged to the AI limit, and each try is a step
in the run log ("draft", outcome ok or refused, with the reasons). A fallback is logged as a
"template_fallback" step. First-try and after-retry passes are reported apart, so a retry never hides
a weak model.
"""
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.agents import model
from app.agents.core import checks
from app.agents.core.placeholders import PLACEHOLDER, count, days_left, names, stray_digits

# Edge values, already rendered with their units. A placeholder of a kind lists the ones that fit it.
DAYS_LEFT = (days_left(0), days_left(1), days_left(2))
DAYS = (count(0, "day", "days"), count(1, "day", "days"), count(2, "day", "days"))
PEOPLE = (count(0, "person", "people"), count(1, "person", "people"), count(2, "person", "people"))
HOURS = (count(1, "hour", "hours"), count(8.5, "hour", "hours"))
DATE = ("Nov 30, 2026",)
PERIOD = ("Nov 1 – Nov 15, 2026",)
NAME = ("Sample Name",)
CODE = ("PO-1",)

# The reasons sent back to the model: fixed sentences, never words from the draft.
EMPTY = "The answer was empty."
MISSING = "It is missing a required placeholder: it must contain {need}."
UNKNOWN = "It uses a placeholder that is not on the list. Use only: {allowed}."
BROKEN = "It has curly braces that are not a placeholder. Write placeholders exactly as {{name}}."
DIGITS = "It has a number written outside a placeholder. Write every number and date as a placeholder."
SENTENCES = "It has more than {max} sentences."
UNIT_TWICE = ("It writes a unit after a placeholder that already includes it (for example \"{{days_left}} "
              "days\"). Each placeholder brings its own unit.")
_GUARD_REASONS = (
    ("Not allowed", "It uses a word that is not allowed in this message."),
    ("email address", "It contains an email address."),
    ("template blank", "It has an unfilled template blank such as [Your Name]."),
    ("longer than", "It is too long."),
    ("empty", EMPTY),
)
RETRY = "Your previous answer could not be used. {reasons} Write it again, following every rule."

_UNIT = r"(?:days?|hours?|persons?|people)"
_UNIT_TWICE = re.compile(rf"\b{_UNIT}\s+{_UNIT}\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class DraftSpec:
    """What one kind of text must look like, and its fallback sentence."""
    kind: str
    # Every placeholder this kind may use, with its edge values.
    samples: Mapping[str, tuple[str, ...]]
    # Each group: at least one of its placeholders must be in the draft.
    required: tuple[frozenset[str], ...]
    fallback: str
    max_sentences: int = 2

    @property
    def allowed(self) -> frozenset[str]:
        return frozenset(self.samples)


@dataclass(frozen=True)
class Draft:
    text: str
    outcome: Literal["first_try", "after_retry", "template_fallback"]
    tries: int  # model drafts asked for (0, 1 or 2)
    # checks_failed_twice, ai_limit_reached or no_ai_provider (time_limit_reached is the agent's own).
    # Only checks_failed_twice counts in the model's fallback rate.
    why_fallback: str = ""


def sentences(text: str) -> int:
    return len([s for s in _SENTENCE_END.split(text.strip()) if s.strip()])


def filled_with_edges(text: str, spec: DraftSpec) -> list[str]:
    """The text filled with each set of edge values: first all the first values, then all the second
    ones, and so on (a placeholder with fewer values keeps its last)."""
    rounds = max((len(v) for v in spec.samples.values()), default=1)
    out = []
    for i in range(rounds):
        def value(m: re.Match) -> str:
            options = spec.samples.get(m.group(1)) or (m.group(0),)
            return options[min(i, len(options) - 1)]
        out.append(PLACEHOLDER.sub(value, text))
    return out


def problems(text: str, spec: DraftSpec, agent: str) -> list[str]:
    """Every check the draft fails, as fixed sentences. Empty = it passes."""
    if not text.strip():
        return [EMPTY]
    out: list[str] = []
    used = names(text)
    for group in spec.required:
        if not used & group:
            out.append(MISSING.format(need=" or ".join(f"{{{{{n}}}}}" for n in sorted(group))))
    if used - spec.allowed:
        out.append(UNKNOWN.format(allowed=", ".join(f"{{{{{n}}}}}" for n in sorted(spec.allowed))))
    if re.search(r"[{}]", PLACEHOLDER.sub("", text)):
        out.append(BROKEN)
    if stray_digits(text):
        out.append(DIGITS)
    if sentences(text) > spec.max_sentences:
        out.append(SENTENCES.format(max={1: "one", 2: "two", 3: "three"}.get(spec.max_sentences, spec.max_sentences)))
    if not (used - spec.allowed):  # the edge-value check needs every placeholder to have values
        for filled in filled_with_edges(text, spec):
            for found in checks.problems(agent, subject="", body=filled, to_client=False):
                out.append(next((r for key, r in _GUARD_REASONS if key in found), "It failed a text check."))
            if _UNIT_TWICE.search(filled):
                out.append(UNIT_TWICE)
    return list(dict.fromkeys(out))  # each reason once, in order


def draft(ctx, spec: DraftSpec, *, system: str, user: str) -> Draft:
    """One checked text for `spec.kind`: the first draft, the one retry, or the fallback sentence."""
    message, tries = user, 0
    for attempt in (1, 2):
        started = time.perf_counter()
        try:
            answer = model.ask(ctx, system=system, user=message)
        except model.ProviderNotAllowed:  # production with no approved AI provider: never fails the run
            ctx.trace("draft", {"kind": spec.kind, "attempt": attempt}, "refused", "no approved AI provider", started)
            return _fallback(ctx, spec, tries, "no_ai_provider")
        if answer.status != "ok":
            ctx.trace("draft", {"kind": spec.kind, "attempt": attempt}, "refused", "AI limit reached", started)
            return _fallback(ctx, spec, tries, "ai_limit_reached")
        tries += 1
        text = answer.text.strip()
        found = problems(text, spec, ctx.agent)
        ctx.trace("draft", {"kind": spec.kind, "attempt": attempt}, "refused" if found else "ok", " ".join(found), started)
        if not found:
            return Draft(text=text, outcome="first_try" if attempt == 1 else "after_retry", tries=tries)
        message = f"{user}\n\n{RETRY.format(reasons=' '.join(found))}"
    return _fallback(ctx, spec, tries, "checks_failed_twice")


def _fallback(ctx, spec: DraftSpec, tries: int, why: str) -> Draft:
    ctx.trace("template_fallback", {"kind": spec.kind, "why": why}, "ok", "", time.perf_counter())
    return Draft(text=spec.fallback, outcome="template_fallback", tries=tries, why_fallback=why)
