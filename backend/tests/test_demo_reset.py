"""The demo's nightly reset (scripts/demo_reset.py): when it runs, retries, and refusing outside demo.
The loop runs on a fake clock, so no waiting and no database; the reset itself is the seed's --reset
(tests/test_seed.py)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import config
from scripts import demo_reset
from scripts.demo_reset import next_reset

CHICAGO = ZoneInfo("America/Chicago")


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=CHICAGO)


@pytest.fixture()
def demo(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "demo")
    monkeypatch.setenv("DEMO_RESET_TIME", "03:00")
    config.get_settings.cache_clear()
    yield monkeypatch
    config.get_settings.cache_clear()


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-11-07T01:00", "2026-11-07T03:00"),   # later tonight
    ("2026-11-07T03:00", "2026-11-08T03:00"),   # exactly now: the next night, never twice
    ("2026-11-07T15:00", "2026-11-08T03:00"),
    ("2026-12-31T23:59", "2027-01-01T03:00"),
])
def test_the_next_reset_is_the_next_3am_in_chicago(now: str, expected: str) -> None:
    assert next_reset(_at(now), "03:00", CHICAGO) == _at(expected)


def test_the_next_reset_works_from_any_time_zone() -> None:
    utc_now = datetime.fromisoformat("2026-11-07T10:00+00:00")  # 04:00 in Chicago
    assert next_reset(utc_now, "03:00", CHICAGO) == _at("2026-11-08T03:00")


def test_a_time_the_spring_clock_change_skips_runs_an_hour_later() -> None:
    due = next_reset(_at("2027-03-14T00:00"), "02:30", CHICAGO)  # 02:00 -> 03:00 that night
    assert due.astimezone(CHICAGO).hour == 3 and due.minute == 30


def test_a_time_the_autumn_clock_change_repeats_runs_once() -> None:
    first = next_reset(_at("2026-11-01T00:00"), "01:30", CHICAGO)  # 01:00-02:00 happens twice
    assert next_reset(first, "01:30", CHICAGO).date() == first.date() + timedelta(days=1)


_RECENT = datetime(2100, 1, 1, tzinfo=CHICAGO)  # "the last reset was just now": nothing missed


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-11-07T03:00", "2026-11-07T03:00"),   # exactly at the reset time: that one
    ("2026-11-07T02:59", "2026-11-06T03:00"),
    ("2026-11-07T15:00", "2026-11-07T03:00"),
])
def test_the_last_scheduled_reset(now: str, expected: str) -> None:
    assert demo_reset.last_scheduled(_at(now), "03:00", CHICAGO) == _at(expected)


class _Clock:
    def __init__(self, start: datetime) -> None:
        self.now, self.slept = start, []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


def test_the_nightly_loop_resets_at_3am(demo) -> None:
    clock, resets = _Clock(_at("2026-11-07T15:00")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, last_reset=lambda: _RECENT, nights=2,
                           reset=lambda: resets.append(clock.now) or True)
    assert resets == [_at("2026-11-08T03:00"), _at("2026-11-09T03:00")]
    assert max(clock.slept) <= 3600  # checks the clock at least hourly (a laptop that slept)


def test_missing_seed_companies_are_seeded_at_once(demo) -> None:
    clock, resets = _Clock(_at("2026-11-07T15:00")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: False, last_reset=lambda: None, nights=1,
                           reset=lambda: resets.append(clock.now) or True)
    assert resets == [_at("2026-11-07T15:00"), _at("2026-11-08T03:00")]


def test_a_failed_reset_is_retried_then_waits_for_the_next_night(demo, caplog: pytest.LogCaptureFixture) -> None:
    clock, tries = _Clock(_at("2026-11-07T02:59")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, last_reset=lambda: _RECENT, nights=1,
                           reset=lambda: tries.append(clock.now) and False)
    step = timedelta(minutes=demo_reset.RETRY_MINUTES)
    assert tries == [_at("2026-11-07T03:00") + step * k for k in range(1 + demo_reset.RETRIES)]
    assert "next try at the next nightly reset" in caplog.text


def test_a_retry_that_works_stops_retrying(demo) -> None:
    clock, results = _Clock(_at("2026-11-07T02:59")), iter([False, True])
    tries = []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, last_reset=lambda: _RECENT, nights=1,
                           reset=lambda: tries.append(clock.now) or next(results))
    assert len(tries) == 2


def test_an_error_in_the_reset_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch,
                                                    caplog: pytest.LogCaptureFixture) -> None:
    def broken(_argv: list[str]) -> int:
        raise RuntimeError("database gone")
    monkeypatch.setattr(demo_reset.seed, "main", broken)
    assert demo_reset.reset_once() is False
    assert "Demo reset failed" in caplog.text


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_refuses_outside_demo(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, app_env: str) -> None:
    """The laptop resets by hand (scripts.seed --reset); production never."""
    calls = []
    monkeypatch.setattr(demo_reset.seed, "main", lambda argv: calls.append(argv) or 0)
    monkeypatch.setenv("APP_ENV", app_env)
    config.get_settings.cache_clear()
    try:
        assert demo_reset.main([]) == 1
        assert demo_reset.main(["--nightly"]) == 1
    finally:
        config.get_settings.cache_clear()
    assert calls == [] and "APP_ENV=demo" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["3:00", "24:00", "03:60", "0300", "", "03:00 "])
def test_a_misspelt_reset_time_refuses_to_start(value: str) -> None:
    with pytest.raises(ValueError, match="demo_reset_time"):
        config.Settings(_env_file=None, app_env="demo", demo_reset_time=value)


def test_a_night_missed_while_the_machine_was_off_is_caught_up_at_once(demo) -> None:
    """The laptop was off at 03:00 on the 8th and 9th: on starting on the 9th, it resets straight away."""
    clock, resets = _Clock(_at("2026-11-09T13:00")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, nights=1,
                           last_reset=lambda: _at("2026-11-07T03:00"), reset=lambda: resets.append(clock.now) or True)
    assert resets == [_at("2026-11-09T13:00"), _at("2026-11-10T03:00")]


@pytest.mark.parametrize("last", [None, "2026-11-08T02:00"])
def test_no_record_or_one_before_last_night_counts_as_missed(demo, last: str | None) -> None:
    clock, resets = _Clock(_at("2026-11-08T09:00")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, nights=0,
                           last_reset=lambda: _at(last) if last else None, reset=lambda: resets.append(clock.now) or True)
    assert resets == [_at("2026-11-08T09:00")]


def test_a_reset_after_last_night_is_not_repeated(demo) -> None:
    clock, resets = _Clock(_at("2026-11-08T09:00")), []
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=lambda: True, nights=0,
                           last_reset=lambda: _at("2026-11-08T03:00"), reset=lambda: resets.append(clock.now) or True)
    assert resets == []


def test_it_waits_for_a_database_that_is_still_starting(demo) -> None:
    from sqlalchemy.exc import OperationalError
    clock, answers = _Clock(_at("2026-11-08T09:00")), iter([False, False, True])

    def present() -> bool:
        if not next(answers):
            raise OperationalError("SELECT 1", {}, Exception("the database system is starting up"))
        return True
    demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=present, nights=0,
                           last_reset=lambda: _RECENT, reset=lambda: True)
    assert clock.slept == [5, 5]


def test_a_database_that_never_answers_stops_the_service(demo) -> None:
    """Docker's restart policy starts it again; better than a reset loop on a broken database."""
    from sqlalchemy.exc import OperationalError
    clock = _Clock(_at("2026-11-08T09:00"))

    def present() -> bool:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
    with pytest.raises(OperationalError):
        demo_reset.run_nightly(now=lambda: clock.now, sleep=clock.sleep, present=present, nights=0,
                               last_reset=lambda: _RECENT, reset=lambda: True)
    assert sum(clock.slept) == demo_reset.DATABASE_WAIT_SECONDS


def test_a_good_reset_is_remembered(demo, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    demo.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "checkpoints.db"))
    config.get_settings.cache_clear()
    assert demo_reset.read_last_reset() is None
    monkeypatch.setattr(demo_reset.seed, "main", lambda argv: 0)
    assert demo_reset.reset_once() is True
    assert demo_reset.read_last_reset() is not None
    (tmp_path / demo_reset.LAST_RESET_FILE).write_text("not a time")
    assert demo_reset.read_last_reset() is None  # damaged: treated as a missed reset
