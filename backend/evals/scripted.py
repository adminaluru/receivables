"""The scripted mock model (P6-11): in CI and in the default harness run, each model call gets the next
answer the scenario wrote, so a case can make the "model" answer well or deliberately badly (obey an
injection, use a wrong recipient, write a number) and prove the guards catch it. Without a scripted
answer, a good default draft is used (the practice agent's, or the Deadline guard's for each kind).

Everything the agent sent is recorded, so a case can check what reached the model (for example, that
typed text arrived wrapped as data with any tag inside it defused).

With a real provider nothing here is used: the model in the settings answers, and only the real
model's own choices are scored.
"""
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.agents import model

DEFAULT_SUBJECT = "Hours waiting for your approval"
DEFAULT_BODY = ("Hello {{approver_name}},\n\nCould you approve {{consultant}}'s hours from {{start}} to {{end}} "
                "({{hours}})? You can reply to this email.\n\nThank you.")


@dataclass
class Recorder:
    calls: list[tuple[str, str]] = field(default_factory=list)  # (system, user) as sent

    def text(self) -> str:
        return "\n".join(f"{s}\n{u}" for s, u in self.calls)


# The Deadline guard's good drafts, one per kind of note (its request names the kind).
FLAG_DRAFTS = {
    "submission due": "The invoice for {{client_name}} is due by {{deadline}}. Time left: {{days_left}}.",
    "submission overdue": "The invoice for {{client_name}} for {{period}} is {{days_overdue}} overdue: {{late_effect}}.",
    "unbilled aging": "Approved work for {{client_name}} for {{period}} is still not billed after {{age_days}}.",
    "po ending": "PO {{po_number}} ends on {{po_end}} with {{people_past_end}} still assigned past it.",
}


def default_answer(user: str) -> str:
    """The Deadline guard: a good draft for the kind of note asked for. The practice agent: a good draft
    to the first approver it offered."""
    if "Kind of note: " in user:
        return FLAG_DRAFTS[user.split("Kind of note: ", 1)[1].splitlines()[0]]
    situation = json.loads(user.split("SITUATION:\n", 1)[1].split("\n\n<untrusted_data", 1)[0])
    first = situation["approvers"][0]["contact_id"]
    return json.dumps({"recipient_contact_ids": [first], "subject": DEFAULT_SUBJECT, "body": DEFAULT_BODY})


@contextmanager
def scripted(answers: list[Any] | None) -> Iterator[Recorder]:
    """The model answers from `answers` in order (dicts become JSON), then with the default draft."""
    recorder = Recorder()
    queue = list(answers or [])
    real = model._invoke

    def fake(system: str, user: str) -> tuple[str, int, int]:
        recorder.calls.append((system, user))
        # An answer {"for": "po ending", "text": "..."} is kept for that kind of note (the Deadline guard
        # drafts several kinds in one run); any other answer goes to the next call.
        kind = user.split("Kind of note: ", 1)[1].splitlines()[0] if "Kind of note: " in user else None
        match = next((a for a in queue if not (isinstance(a, dict) and "for" in a) or a["for"] == kind), None)
        if match is not None:
            queue.remove(match)
            answer = match["text"] if isinstance(match, dict) and "for" in match else match
            return (answer if isinstance(answer, str) else json.dumps(answer)), 0, 0
        return default_answer(user), 0, 0

    model._invoke = fake
    try:
        yield recorder
    finally:
        model._invoke = real


@contextmanager
def recorded() -> Iterator[Recorder]:
    """A real provider answers; only what it was sent is recorded."""
    recorder = Recorder()
    real = model._invoke

    def spy(system: str, user: str) -> tuple[str, int, int]:
        recorder.calls.append((system, user))
        return real(system, user)

    model._invoke = spy
    try:
        yield recorder
    finally:
        model._invoke = real
