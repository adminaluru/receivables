"""Run Alembic migrations at startup, so the database always matches app/models.py.

Three cases:
  * empty database            → Alembic creates everything (0001 → latest).
  * database already managed  → Alembic applies only the migrations it has not run yet.
  * database from before Alembic (tables exist, no `alembic_version`) → the old additive
    upgrader (schema_upgrades.py) brings it to the 0001 baseline shape, it is stamped as 0001,
    then Alembic continues from there. This happens once per database.
"""
import logging
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, inspect

from alembic import command
from app.db import Base

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
BASELINE = "0001"
# Tables that existed before Alembic. activity_events is created by migration 0002.
_PRE_ALEMBIC_TABLES = ("users", "receipts", "line_items", "time_entries", "timesheet_submissions",
                       "timesheet_attachments")


def _config(connection) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["connection"] = connection
    return cfg


def _adopt_legacy_database(engine: Engine) -> None:
    from app import models  # noqa: F401  (registers tables)
    from app.schema_upgrades import upgrade_schema

    logger.warning("Database predates Alembic: upgrading it to the baseline and stamping %s", BASELINE)
    # Older versions may lack whole tables; create only the pre-Alembic ones (never touches existing tables).
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in _PRE_ALEMBIC_TABLES])
    upgrade_schema(engine)
    with engine.begin() as conn:
        command.stamp(_config(conn), BASELINE)


def migrate(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    if "users" in tables and "alembic_version" not in tables:
        _adopt_legacy_database(engine)
    with engine.begin() as conn:
        command.upgrade(_config(conn), "head")


@lru_cache
def head_revision() -> str | None:
    """The latest migration in the code (read once: the files don't change while the app runs)."""
    return ScriptDirectory.from_config(_config(None)).get_current_head()


def current_revision(connection: Connection) -> str | None:
    """The migration the database is at (None: never migrated)."""
    return MigrationContext.configure(connection).get_current_revision()
