"""Day 22: migrations stay backward compatible for one release (expand/contract).

A Render rollback runs the previous image on the schema the newer release migrated
(app.db.migrations accepts a newer schema for that reason). That previous code still reads and writes
the old shape, so a new revision's upgrade() may only *expand*: add tables, add nullable columns or
columns with a server default, add indexes. These break the previous release and are refused here:
- op.drop_table / op.drop_column, and renames (rename_table, alter_column with new_column_name): the
  old code still names them;
- op.add_column with a column that is nullable=False and has no server_default: the old code's
  INSERTs omit it and fail;
- op.alter_column(..., nullable=False): the same, for an existing column.

Such a step belongs one release later (contract), once no running release uses the old shape. Mark it
deliberately with a `# contract: <why it is safe now>` comment on the call's first line or the line
directly above it. Raw SQL in op.execute() is not inspected: review it by hand
(docs/runbooks/deploy.md).
"""
import ast
from pathlib import Path
from typing import List, Optional

import pytest
from alembic.script import ScriptDirectory

from app.db.migrations import alembic_config

# Head at v0.4.0, the last release before the policy. Revisions up to it are grandfathered: they ran
# on production long ago, and their downgrades aren't upgrades.
LAST_GRANDFATHERED_REVISION = "c9988b86e73e"
CONTRACT_MARKER = "# contract:"
BREAKING_CALLS = {"drop_table", "drop_column", "rename_table"}


def keyword(call: ast.Call, name: str) -> Optional[ast.expr]:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def is_false(node: Optional[ast.expr]) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def is_not_null_without_default(column: ast.expr) -> bool:
    return (
        isinstance(column, ast.Call)
        and is_false(keyword(column, "nullable"))
        and keyword(column, "server_default") is None
    )


def breaking_reason(call: ast.Call) -> Optional[str]:
    if not isinstance(call.func, ast.Attribute):
        return None
    name = call.func.attr
    if name in BREAKING_CALLS:
        return name
    if name == "alter_column":
        if keyword(call, "new_column_name") is not None:
            return "alter_column(new_column_name=...) renames a column"
        if is_false(keyword(call, "nullable")):
            return "alter_column(nullable=False)"
    if name == "add_column":
        # op.add_column(table, Column(...)) / batch_op.add_column(Column(...))
        columns = [arg for arg in call.args if isinstance(arg, ast.Call)]
        if any(is_not_null_without_default(column) for column in columns):
            return "add_column with nullable=False and no server_default"
    return None


def marked_as_contract(lines: List[str], lineno: int) -> bool:
    own = lines[lineno - 1]
    above = lines[lineno - 2] if lineno >= 2 else ""
    return CONTRACT_MARKER in own or above.strip().startswith(CONTRACT_MARKER)


def policy_violations(source: str) -> List[str]:
    """Breaking calls inside upgrade() without a contract marker, as "line N: reason"."""
    lines = source.splitlines()
    found: List[str] = []
    for node in ast.parse(source).body:
        if not (isinstance(node, ast.FunctionDef) and node.name == "upgrade"):
            continue
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            reason = breaking_reason(call)
            if reason and not marked_as_contract(lines, call.lineno):
                found.append(f"line {call.lineno}: {reason}")
    return found


def revisions_under_policy() -> List[Path]:
    """Every revision newer than the grandfathered head, newest first (history is linear)."""
    paths: List[Path] = []
    for revision in ScriptDirectory.from_config(alembic_config()).walk_revisions():
        if revision.revision == LAST_GRANDFATHERED_REVISION:
            return paths
        assert revision.path is not None
        paths.append(Path(revision.path))
    raise AssertionError(f"{LAST_GRANDFATHERED_REVISION} is not in the revision history")


def test_new_revisions_only_expand_the_schema() -> None:
    problems = {
        path.name: violations
        for path in revisions_under_policy()
        if (violations := policy_violations(path.read_text(encoding="utf-8")))
    }
    assert problems == {}, (
        "These upgrades would break the previous release after a rollback. Split them into an expand "
        f"step now and a contract step next release, or mark the call with '{CONTRACT_MARKER} <why>': {problems}"
    )


def revision(upgrade_body: str) -> str:
    """A revision module whose downgrade() is full of breaking calls, which are allowed there."""
    return (
        "import sqlalchemy as sa\nfrom alembic import op\n\n"
        f"def upgrade() -> None:\n{upgrade_body}\n\n"
        "def downgrade() -> None:\n"
        "    op.drop_column('documents', 'x')\n"
        "    op.drop_table('things')\n"
    )


@pytest.mark.parametrize(
    "body",
    [
        "    op.create_table('things', sa.Column('id', sa.Integer(), nullable=False))",
        "    op.add_column('documents', sa.Column('x', sa.Integer(), nullable=True))",
        "    op.add_column('documents', sa.Column('x', sa.Integer()))",
        "    op.add_column('documents', sa.Column('x', sa.Integer(), nullable=False, server_default='0'))",
        "    op.create_index('ix_documents_x', 'documents', ['x'])",
        "    op.alter_column('documents', 'x', nullable=True)",
    ],
)
def test_expand_steps_pass(body: str) -> None:
    assert policy_violations(revision(body)) == []


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("    op.drop_table('things')", "drop_table"),
        ("    op.drop_column('documents', 'x')", "drop_column"),
        ("    op.rename_table('things', 'stuff')", "rename_table"),
        ("    op.alter_column('documents', 'x', new_column_name='y')", "renames a column"),
        ("    op.alter_column('documents', 'x', nullable=False)", "alter_column(nullable=False)"),
        ("    op.add_column('documents', sa.Column('x', sa.Integer(), nullable=False))", "no server_default"),
        (
            "    with op.batch_alter_table('documents') as batch_op:\n        batch_op.drop_column('x')",
            "drop_column",
        ),
    ],
)
def test_contract_steps_fail_without_a_marker(body: str, reason: str) -> None:
    violations = policy_violations(revision(body))

    assert len(violations) == 1 and reason in violations[0]


def test_a_contract_marker_allows_the_step() -> None:
    above = "    # contract: nothing reads documents.x since v0.5.0\n    op.drop_column('documents', 'x')"
    inline = "    op.drop_column('documents', 'x')  # contract: unused since v0.5.0"

    assert policy_violations(revision(above)) == []
    assert policy_violations(revision(inline)) == []
