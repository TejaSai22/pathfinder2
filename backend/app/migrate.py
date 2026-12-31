"""
Bring the database schema up to date when the app starts.

- New, empty database: run every migration.
- Database already managed by Alembic: run any migrations it hasn't had yet.
- Database made by the old startup code (Base.metadata.create_all, before
  migrations existed): if its schema matches the baseline migration exactly,
  record it as being at the baseline, then run anything newer. If it doesn't
  match, stop with a list of the differences instead of guessing.
"""
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Connection

from app.database import Base, engine
import app.models  # noqa: F401  (registers every table on Base.metadata)

BACKEND_DIR = Path(__file__).resolve().parent.parent
BASELINE_REVISION = "0001"


class SchemaMismatchError(RuntimeError):
    pass


def alembic_config(connection: Connection | None = None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def schema_differences(connection: Connection) -> list:
    """What Alembic would change to make the database match the models."""
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    return compare_metadata(context, Base.metadata)


def _migrate(connection: Connection) -> None:
    cfg = alembic_config(connection)
    tables = set(inspect(connection).get_table_names())

    if "alembic_version" not in tables and "users" in tables:
        diffs = schema_differences(connection)
        if diffs:
            listed = "\n".join(f"  - {d}" for d in diffs)
            raise SchemaMismatchError(
                "This database was created before migrations were added, and its "
                "schema doesn't match the baseline migration, so it can't be "
                "upgraded automatically. Differences found:\n"
                f"{listed}\n"
                "Bring the database in line with the models (or start from an "
                "empty database), then restart."
            )
        print(f"Existing database matches the baseline schema; marking it as migration revision {BASELINE_REVISION}.")
        command.stamp(cfg, BASELINE_REVISION)

    command.upgrade(cfg, "head")


async def run_migrations() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(_migrate)
