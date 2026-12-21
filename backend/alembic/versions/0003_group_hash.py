"""store a hashed group key for the split

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import context, op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _has_column(table, column):
    # Same guard as 0002: 0001 builds from the current models, so the column may already
    # exist on a fresh database.
    if context.is_offline_mode():
        # --sql mode has no connection to inspect; emitting the ALTER is correct there,
        # because the script targets a database that is already at the previous revision.
        return False
    inspector = sa.inspect(op.get_bind())
    return column in {item["name"] for item in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("denial_records", "group_hash"):
        op.add_column(
            "denial_records", sa.Column("group_hash", sa.String(length=12), nullable=True)
        )
        op.create_index("ix_denial_records_group_hash", "denial_records", ["group_hash"])


def downgrade() -> None:
    op.drop_index("ix_denial_records_group_hash", table_name="denial_records")
    op.drop_column("denial_records", "group_hash")
