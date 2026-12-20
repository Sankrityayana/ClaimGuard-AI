"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-20
"""
from alembic import op

from app.database.models import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One metadata source, so the migration and the models cannot drift apart.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
