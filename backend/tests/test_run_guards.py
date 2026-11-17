"""The test suite's own guards (P6-19): one run at a time on a database server."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import BASE_DATABASE_URL

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not BASE_DATABASE_URL.startswith("postgresql"), reason="the run lock is on PostgreSQL")
def test_a_second_run_stops_at_once_while_this_one_runs() -> None:
    """This run holds the advisory lock (taken once, by the main process, even with -n N), so a second
    run on the same test database refuses to start: it never touches a table."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_XDIST")}
    env["TEST_DATABASE_URL"] = BASE_DATABASE_URL  # the run's own test database, not this worker's copy
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                          "tests/test_run_guards.py"], cwd=BACKEND, env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == pytest.ExitCode.USAGE_ERROR, out.stdout + out.stderr
    assert "Another test run is already using" in out.stdout + out.stderr
