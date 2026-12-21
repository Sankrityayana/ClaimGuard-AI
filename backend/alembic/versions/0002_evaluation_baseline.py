"""store the majority-class baseline beside the score

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import context, op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _has_column(table, column):
    # 0001 creates the schema from the current models, so a fresh database already has this
    # column. Without the guard, `upgrade head` fails on a new database with "duplicate column".
    if context.is_offline_mode():
        # --sql mode has no connection to inspect; emitting the ALTER is correct there,
        # because the script targets a database that is already at the previous revision.
        return False
    inspector = sa.inspect(op.get_bind())
    return column in {item["name"] for item in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("model_evaluations", "baseline_macro_f1"):
        op.add_column(
            "model_evaluations", sa.Column("baseline_macro_f1", sa.Float(), nullable=True)
        )


def downgrade() -> None:
    op.drop_column("model_evaluations", "baseline_macro_f1")
