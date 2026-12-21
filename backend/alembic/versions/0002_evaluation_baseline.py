"""store the majority-class baseline beside the score

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_evaluations", sa.Column("baseline_macro_f1", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("model_evaluations", "baseline_macro_f1")
