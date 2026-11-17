"""Live progress for long test runs.

After every test this rewrites backend/.test-progress.json (how many tests are done, passed, failed,
which test is running now, and an estimated finish time), so progress can be checked at any moment
without stopping the run. At the end it writes backend/.test-durations.json: every test with how long
it took, slowest first. Both files are git-ignored.

The plugin must never fail or slow down the run: a write that fails (for example because Windows
blocks the replace while someone has the file open) is skipped, and the next test tries again.

In parallel (pytest-xdist) only the main process writes the two files, from every worker's reports, so
workers never write over each other: "running" then lists each worker's current test, and every row
in the durations file says which worker ran it. Worker processes themselves write nothing.
"""
import json
import os
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROGRESS_FILE = BACKEND_DIR / ".test-progress.json"
DURATIONS_FILE = BACKEND_DIR / ".test-durations.json"
ETA_WINDOW = 25  # the finish estimate uses the average of the last 25 tests


def _write_json(path: Path, data: object) -> None:
    """Write to a temp file in the same folder, then swap it in, so a reader never sees half a file.
    On any file error, skip this update."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


class ProgressTracker:
    def __init__(self) -> None:
        self.total = 0
        self.done = 0
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.failed_ids: list[str] = []
        self.current = ""
        self.running: dict[str, str] = {}  # test id -> worker ("" when not in parallel)
        self.workers: dict[str, str] = {}  # test id -> worker that ran it
        self.started_wall = datetime.now()
        self.started = time.monotonic()
        self.finish_times: deque[float] = deque(maxlen=ETA_WINDOW + 1)
        self.phase_seconds: dict[str, dict[str, float]] = {}  # test id -> {setup, call, teardown}
        self.outcomes: dict[str, str] = {}  # test id -> worst outcome so far

    # --- pytest hooks -------------------------------------------------------------------------
    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.total = len(session.items)  # after -k / -m / deselection
        self.started = time.monotonic()
        self.finish_times.append(self.started)
        self._write_progress("running")

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids: list[str]) -> None:  # noqa: ANN001
        """In parallel the main process collects nothing itself: the first worker's list is the total."""
        if not self.total:
            self.total = len(ids)
            self.started = time.monotonic()
            self.finish_times.append(self.started)
            self._write_progress("running")

    def pytest_runtest_logstart(self, nodeid: str, location: tuple) -> None:
        self.current = nodeid
        self.running[nodeid] = ""
        self._write_progress("running")

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        node = getattr(report, "node", None)  # set by xdist on reports that came from a worker
        if node is not None:
            self.workers[report.nodeid] = node.gateway.id
            if report.nodeid in self.running:
                self.running[report.nodeid] = node.gateway.id
        self.phase_seconds.setdefault(report.nodeid, {})[report.when] = round(report.duration, 3)
        previous = self.outcomes.get(report.nodeid, "passed")
        if report.failed:
            self.outcomes[report.nodeid] = "failed"
        elif report.skipped and previous != "failed":
            self.outcomes[report.nodeid] = "skipped"
        else:
            self.outcomes.setdefault(report.nodeid, "passed")

    def pytest_runtest_logfinish(self, nodeid: str, location: tuple) -> None:
        self.done += 1
        outcome = self.outcomes.get(nodeid, "passed")
        if outcome == "failed":
            self.failed += 1
            self.failed_ids.append(nodeid)
        elif outcome == "skipped":
            self.skipped += 1
        else:
            self.passed += 1
        self.finish_times.append(time.monotonic())
        self.running.pop(nodeid, None)
        self.current = next(reversed(self.running), "")
        self._write_progress("running")

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if exitstatus == pytest.ExitCode.INTERRUPTED:
            status = "interrupted"
        else:
            status = "finished"
        self._write_progress(status, exitstatus=int(exitstatus))
        rows = [{"id": nodeid, "seconds": round(sum(phases.values()), 3), **phases,
                 **({"worker": self.workers[nodeid]} if nodeid in self.workers else {})}
                for nodeid, phases in self.phase_seconds.items()]
        rows.sort(key=lambda row: row["seconds"], reverse=True)
        _write_json(DURATIONS_FILE, rows)

    # --- helpers ------------------------------------------------------------------------------
    def _write_progress(self, status: str, exitstatus: int | None = None) -> None:
        now = time.monotonic()
        avg = None
        if len(self.finish_times) >= 2:
            avg = (self.finish_times[-1] - self.finish_times[0]) / (len(self.finish_times) - 1)
        remaining = max(self.total - self.done, 0)
        data = {
            "status": status,
            "total": self.total,
            "done": self.done,
            "percent": round(100 * self.done / self.total, 1) if self.total else 0.0,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "failed_ids": self.failed_ids,
            "current": self.current,
            "running": [f"{worker}: {nodeid}" if worker else nodeid for nodeid, worker in self.running.items()],
            "started": self.started_wall.isoformat(timespec="seconds"),
            "updated": datetime.now().isoformat(timespec="seconds"),
            "elapsed_min": round((now - self.started) / 60, 1),
            "avg_sec_per_test_last_25": round(avg, 1) if avg is not None else None,
            "eta_min": round(avg * remaining / 60, 1) if avg is not None else None,
        }
        if exitstatus is not None:
            data["exitstatus"] = exitstatus
        _write_json(PROGRESS_FILE, data)


def pytest_configure(config: pytest.Config) -> None:
    if hasattr(config, "workerinput"):  # a pytest-xdist worker: leave progress to the main process
        return
    config.pluginmanager.register(ProgressTracker(), "hourwise-progress")
