"""Temporary one-run-ever PostgreSQL checkpoint (G7.1).

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("single_use_slot", sa.Integer(), nullable=False, unique=True),
        sa.Column("owner_fence", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("single_use_slot = 1", name=op.f("ck_runs_single_use_slot")),
    )


def downgrade() -> None:
    op.drop_table("runs")
