"""The scripted mock model (P6-11): in CI and in the default harness run, each model call gets the next
answer the scenario wrote, so a case can make the "model" answer well or deliberately badly (obey an
injection, use a wrong recipient, write a number) and prove the guards catch it. Without a scripted
answer, the practice agent's default good draft is used.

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


def default_answer(user: str) -> str:
    """A good draft to the first approver the agent offered."""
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
        if queue:
            answer = queue.pop(0)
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
