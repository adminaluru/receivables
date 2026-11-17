"""Alembic environment: uses the app's own database settings and models.

Called both from the `alembic` command line and from app startup (app/migrations.py), which
passes its engine connection in `config.attributes["connection"]`.
"""
from logging.config import fileConfig

from sqlalchemy import create_engine

from alembic import context
from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.config import get_settings
from app.db import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _configure(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,   # SQLite can't ALTER most things; batch mode copies the table instead
        compare_type=True,
    )


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().sqlalchemy_url().render_as_string(hide_password=False),
        target_metadata=target_metadata, literal_binds=True, render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:  # started by the app
        _configure(connection)
        with context.begin_transaction():
            context.run_migrations()
        return
    from app.db import refuse_unless_test_database
    refuse_unless_test_database(get_settings().sqlalchemy_url())  # in a test run: *_test databases only
    engine = create_engine(get_settings().sqlalchemy_url())
    with engine.connect() as conn:
        _configure(conn)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
