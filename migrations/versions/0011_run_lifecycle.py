"""Record lifecycle and immutable input metadata for shared local runs."""

import sqlalchemy as sa
from alembic import op

from src.db.types import JsonDoc

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM runs)")):
        raise ValueError("G7.4B2 requires an unused 0010 checkpoint; preserve historical data.")
    op.add_column("runs", sa.Column("started_at", sa.DateTime(timezone=True)))
    op.add_column("runs", sa.Column("heartbeat_at", sa.DateTime(timezone=True)))
    op.add_column("runs", sa.Column("finish_reason", sa.String(64)))
    op.add_column("runs", sa.Column("run_inputs", JsonDoc))
    # Existing terminal trigger protects all columns after terminalization.
    op.execute("""
        CREATE FUNCTION protect_run_inputs() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.run_inputs IS DISTINCT FROM OLD.run_inputs THEN
                RAISE EXCEPTION 'Run inputs are immutable' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute(
        "CREATE TRIGGER protect_run_inputs BEFORE UPDATE ON runs FOR EACH ROW EXECUTE FUNCTION protect_run_inputs()"
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM runs)")):
        raise ValueError("Cannot downgrade a used checkpoint.")
    op.execute("DROP TRIGGER protect_run_inputs ON runs")
    op.execute("DROP FUNCTION protect_run_inputs()")
    for column in ("run_inputs", "finish_reason", "heartbeat_at", "started_at"):
        op.drop_column("runs", column)
