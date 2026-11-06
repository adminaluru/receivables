"""Database backups that really contain every row — run on the server, from the backend folder.

    python -m scripts.backup dump --out hourwisely.dump      Back up the database (pg_dump, custom format)
    python -m scripts.backup restore --from hourwisely.dump --database scratch_db
                                                             Load a backup into another, empty database
    python -m scripts.backup counts [--database NAME]        Rows per table
    python -m scripts.backup compare --database scratch_db   Rows per table, here and there; exit 1 if any differ

Every company table has FORCE ROW LEVEL SECURITY, which applies to the tables' owner too. Where the
admin login is not a superuser (Azure Flexible Server), a plain pg_dump stops with an error, and a
dump that ignored the rule would silently leave rows out. So every command runs with app.system = on
(PGOPTIONS, the same setting the app's admin connections use) and pg_dump/pg_restore with
--enable-row-security, encrypted like the app (POSTGRES_SSLMODE / POSTGRES_SSLROOTCERT become
PGSSLMODE / PGSSLROOTCERT). After a restore, `compare` checks that every table has the same row count.
Uses the admin login (POSTGRES_* / DATABASE_URL); the password goes in through the environment,
never on the command line. PG_BIN_DIR says where pg_dump and pg_restore are, if not on PATH.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import URL

from app.config import get_settings
from app.db import admin_engine_for

SYSTEM_ON = "-c app.system=on"


def _tool(name: str) -> str:
    folder = get_settings().pg_bin_dir.strip()
    found = shutil.which(name, path=folder) if folder else shutil.which(name)
    if not found:
        raise SystemExit(f"{name} not found. Set PG_BIN_DIR in backend/.env to the folder that holds it.")
    return found


def _url(database: str | None = None) -> URL:
    url = get_settings().sqlalchemy_url()
    if url.get_backend_name() != "postgresql":
        raise SystemExit("Backups need PostgreSQL.")
    return url.set(database=database) if database else url


def _env(url: URL) -> dict[str, str]:
    """pg_dump/pg_restore read these: system mode, the password, and the same encryption as the app."""
    s = get_settings()
    env = dict(os.environ, PGOPTIONS=SYSTEM_ON, PGSSLMODE=s.postgres_sslmode)
    if s.postgres_sslrootcert:
        env["PGSSLROOTCERT"] = s.postgres_sslrootcert
    if url.password:
        env["PGPASSWORD"] = url.password
    return env


def _connection_args(url: URL) -> list[str]:
    return ["--host", url.host or "localhost", "--port", str(url.port or 5432), "--username", url.username or ""]


def dump(out: Path) -> None:
    url = _url()
    subprocess.run([_tool("pg_dump"), "--format=custom", "--enable-row-security", *_connection_args(url),
                    "--dbname", url.database or "", "--file", str(out)], env=_env(url), check=True)


def restore(source: Path, database: str) -> None:
    """Into an existing, empty database (never the configured one: a restore must not overwrite it)."""
    if database == _url().database:
        raise SystemExit("Refusing to restore over the configured database. Restore into a separate, empty one.")
    url = _url(database)
    subprocess.run([_tool("pg_restore"), "--enable-row-security", "--single-transaction", "--exit-on-error",
                    "--no-owner", *_connection_args(url), "--dbname", database, str(source)],
                   env=_env(url), check=True)


def counts(database: str | None = None) -> dict[str, int]:
    """Rows per table, every company's rows included (app.system = on)."""
    engine = admin_engine_for(_url(database))  # app.system = on, and the configured encryption
    try:
        with engine.connect() as conn:
            return {t: conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar_one()
                    for t in sorted(inspect(conn).get_table_names())}
    finally:
        engine.dispose()


def compare(database: str) -> list[str]:
    """Tables whose row count differs between the configured database and `database` (empty = all match)."""
    here, there = counts(), counts(database)
    return [f"{t}: {here.get(t)} here, {there.get(t)} there" for t in sorted(here.keys() | there.keys())
            if here.get(t) != there.get(t)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up and check the database (admin login).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("dump").add_argument("--out", type=Path, required=True)
    p = commands.add_parser("restore")
    p.add_argument("--from", dest="source", type=Path, required=True)
    p.add_argument("--database", required=True)
    commands.add_parser("counts").add_argument("--database")
    commands.add_parser("compare").add_argument("--database", required=True)
    args = parser.parse_args(argv)
    if args.command == "dump":
        dump(args.out)
        print(f"Backed up to {args.out}.")
    elif args.command == "restore":
        restore(args.source, args.database)
        print(f"Restored into {args.database}. Check it with: python -m scripts.backup compare --database {args.database}")
    elif args.command == "counts":
        for table, n in counts(args.database).items():
            print(f"  {table:32} {n}")
    else:
        problems = compare(args.database)
        for line in problems:
            print(f"  differs: {line}")
        print("Every table has the same number of rows." if not problems else f"{len(problems)} table(s) differ.")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
