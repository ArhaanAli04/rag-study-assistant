"""Migrate before uvicorn starts (Day 22): `python -m app.db.upgrade`, run by the image's CMD.

It is `alembic upgrade head` with one exception. A database at a revision this code has never seen is
newer than the code: the previous image is starting after a Render rollback. `alembic upgrade head`
would stop there with "Can't locate revision" and the rollback would never start, so this logs a
warning and exits 0 instead; the app then starts on the newer schema (check_schema_at_startup).
"""
import logging
import sys

from alembic import command

from app.core.config import settings
from app.db.migrations import SchemaState, alembic_config, assert_expected_schema, schema_status
from app.db.session import build_engine

logger = logging.getLogger("app.db.upgrade")


def upgrade_unless_ahead() -> SchemaState:
    """Bring the database to head; leave a newer one alone. Returns the state found before."""
    engine = build_engine(settings.DATABASE_URL.get_secret_value())
    try:
        with engine.connect() as connection:
            assert_expected_schema(connection)
            status = schema_status(connection)
    finally:
        engine.dispose()

    if status.state is SchemaState.AT_HEAD:
        logger.info("Schema at head (%s): nothing to migrate", status.head)
    elif status.state is SchemaState.AHEAD:
        logger.warning(
            "Schema is NEWER than this code (%s): not migrating. Expected only during a rollback "
            "(docs/runbooks/deploy.md).",
            status.describe(),
        )
    else:
        logger.info("Migrating: %s", status.describe())
        command.upgrade(alembic_config(), "head")
    return status.state


def main() -> int:
    # The CMD's output is the deploy log: alembic's "Running upgrade x -> y" lines must reach it.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    upgrade_unless_ahead()
    return 0


if __name__ == "__main__":
    sys.exit(main())
