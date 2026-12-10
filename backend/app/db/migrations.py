"""Alembic as the app sees it (T2, Day 13): where the scripts live, which revision is head, and
where a database stands against it. Migrations themselves run as their own step
(`python -m app.db.upgrade`, before uvicorn in Docker), never from the app; the app only refuses to
start on a stale schema.

Day 22: a schema *newer* than the code is accepted with a warning. That is what a Render rollback
looks like (the previous image on the schema the release after it migrated), and it is safe only
because migrations stay backward compatible for one release (expand/contract,
docs/runbooks/deploy.md, enforced by tests/test_migration_policy.py).
"""
import logging
from dataclasses import dataclass
from enum import Enum

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Connection, Engine, text

from app.core.config import BACKEND_DIR, settings

logger = logging.getLogger(__name__)

# alembic.ini sits at the repo root: /app/alembic.ini in the image, next to /app/backend.
ALEMBIC_INI = BACKEND_DIR.parent / "alembic.ini"


class SchemaNotAtHead(RuntimeError):
    """The database is behind the code's head revision (or has no revision at all)."""


class SchemaState(Enum):
    AT_HEAD = "at head"
    # A revision this code knows, older than its head, or no revision: `upgrade head` fixes it.
    BEHIND = "behind"
    # A revision this code has never seen: written by a newer release (a rollback is running).
    AHEAD = "ahead"


@dataclass(frozen=True)
class SchemaStatus:
    state: SchemaState
    current: str | None
    head: str | None

    def describe(self) -> str:
        return f"database at {self.current or 'no revision'}, code head {self.head}"


class WrongSchema(RuntimeError):
    """The Postgres role's search_path doesn't resolve to DATABASE_SCHEMA."""


def alembic_config() -> Config:
    config = Config(str(ALEMBIC_INI))
    # env.py would otherwise call logging.config.fileConfig and replace the app's (or pytest's)
    # logging setup with alembic.ini's.
    config.attributes["configure_logger"] = False
    return config


def version_table_schema() -> str:
    """Where alembic_version lives: inside the environment's own schema."""
    return settings.DATABASE_SCHEMA


def assert_expected_schema(connection: Connection) -> None:
    """Refuse a connection whose unqualified names would land outside DATABASE_SCHEMA.

    The schema comes from the role's search_path, not the URL. If that setting is lost, CREATE
    TABLE goes to `public` silently; this turns it into an error before anything is written.
    """
    current = connection.execute(text("select current_schema()")).scalar()
    if current != settings.DATABASE_SCHEMA:
        raise WrongSchema(
            f"Connected role resolves to schema {current!r}, expected DATABASE_SCHEMA={settings.DATABASE_SCHEMA!r}. "
            "Check the role's search_path (ALTER ROLE ... SET search_path)."
        )


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(connection: Connection) -> str | None:
    context = MigrationContext.configure(
        connection, opts={"version_table_schema": version_table_schema()}
    )
    return context.get_current_revision()


def is_known_revision(script: ScriptDirectory, revision: str) -> bool:
    try:
        found = script.get_revision(revision)
    except CommandError:
        return False
    # get_revision also resolves a unique prefix ("c9988b"); only an exact id counts as known.
    return found is not None and found.revision == revision


def schema_status(connection: Connection) -> SchemaStatus:
    script = ScriptDirectory.from_config(alembic_config())
    head = script.get_current_head()
    current = current_revision(connection)
    if current == head:
        state = SchemaState.AT_HEAD
    elif current is None or is_known_revision(script, current):
        state = SchemaState.BEHIND
    else:
        state = SchemaState.AHEAD
    return SchemaStatus(state=state, current=current, head=head)


def check_schema_at_startup(engine: Engine) -> SchemaStatus:
    """Fail fast at startup instead of with a missing-column error in a user's request.

    Behind → refuse. Ahead → start, loudly: the previous release running after a rollback.
    """
    with engine.connect() as connection:
        assert_expected_schema(connection)
        status = schema_status(connection)
    if status.state is SchemaState.BEHIND:
        raise SchemaNotAtHead(
            f"Database schema is behind the code ({status.describe()}). "
            "Run `alembic upgrade head` from the repo root (Docker runs `python -m app.db.upgrade` "
            "before uvicorn starts)."
        )
    if status.state is SchemaState.AHEAD:
        logger.warning(
            "Database schema is NEWER than this code (%s): starting anyway, as after a rollback. "
            "Safe only if the newer migrations are backward compatible (docs/runbooks/deploy.md).",
            status.describe(),
        )
    return status
