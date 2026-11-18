"""The app's clock for agents and what they read (owner, 2026-11-18): two separate things.

    now()        the business moment, in UTC. "Today" for a company or a client is this moment in
                 their time zone (services/policies.company_today, services/deadlines).
    monotonic()  elapsed time, for time limits only: a job's AGENT_JOB_SECONDS and the time left for
                 a model call. Never used for dates.

The real clock reads the system. Tests install a FakeClock for the whole process, so the runner's own
thread sees the same business date and elapsed time as the test (no freezegun across threads); the
test moves the date or adds elapsed seconds explicitly.
"""
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone


class Clock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return time.monotonic()


class FakeClock(Clock):
    """A business moment that only moves when told to, and elapsed time that only grows when told to."""

    def __init__(self, at: datetime):
        self._at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        self._elapsed = 0.0
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._at

    def monotonic(self) -> float:
        with self._lock:
            return self._elapsed

    def move_to(self, at: datetime) -> None:
        """Set the business moment (elapsed time is untouched)."""
        with self._lock:
            self._at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)

    def advance(self, seconds: float) -> None:
        """Let `seconds` of elapsed time pass (the business moment moves with it)."""
        with self._lock:
            self._elapsed += seconds
            self._at += timedelta(seconds=seconds)


_REAL = Clock()
_current: Clock = _REAL


def now() -> datetime:
    return _current.now()


def current() -> Clock:
    """The clock in use (tests: their FakeClock)."""
    return _current


def monotonic() -> float:
    return _current.monotonic()


@contextmanager
def using(clock: Clock) -> Iterator[Clock]:
    """Tests: `clock` for the whole process (every thread) until the block ends."""
    global _current
    before, _current = _current, clock
    try:
        yield clock
    finally:
        _current = before
