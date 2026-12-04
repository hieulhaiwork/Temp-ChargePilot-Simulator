"""Persistent account kinds and owned vehicles (G7.4B identity checkpoint).

No import or invented ownership for historical operational data.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _require_empty():
    conn = op.get_bind()
    for table in ("runs", "users", "bookings"):
        if conn.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise ValueError("G7.4B identity migration requires an unused checkpoint; preserve existing data.")


def upgrade():
    _require_empty()
    op.add_column("users", sa.Column("account_kind", sa.String(16), nullable=False, server_default="account"))
    op.add_column("users", sa.Column("origin_run_id", sa.String(64), nullable=True))
    op.create_foreign_key("fk_users_origin_run_id_runs", "users", "runs", ["origin_run_id"], ["run_id"])
    op.create_check_constraint(
        op.f("ck_users_account_kind"),
        "users",
        "(account_kind = 'account' AND origin_run_id IS NULL) OR "
        "(account_kind = 'background' AND origin_run_id IS NOT NULL AND role = 'resident' AND password_hash IS NULL) OR "
        "(account_kind = 'local_operator' AND origin_run_id IS NULL AND role = 'operator' AND password_hash IS NULL)",
    )
    op.create_table(
        "owned_vehicles",
        sa.Column("vehicle_id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(32), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("model_id", sa.String(32), sa.ForeignKey("vehicle_models.model_id"), nullable=False),
        sa.Column("nickname", sa.String(80), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("owner_id", "vehicle_id", "model_id", name="uq_owned_vehicle_owner_model"),
        sa.CheckConstraint("NOT is_default OR archived_at IS NULL", name=op.f("ck_owned_vehicles_default_active")),
    )
    op.create_index("ix_owned_vehicles_owner", "owned_vehicles", ["owner_id"])
    op.create_index(
        "uq_owned_vehicles_default",
        "owned_vehicles",
        ["owner_id"],
        unique=True,
        postgresql_where=sa.text("is_default AND archived_at IS NULL"),
    )
    op.add_column("bookings", sa.Column("owned_vehicle_id", sa.String(32), nullable=True))
    op.create_foreign_key(
        "fk_bookings_owned_vehicle",
        "bookings",
        "owned_vehicles",
        ["resident_id", "owned_vehicle_id", "vehicle_model_id"],
        ["owner_id", "vehicle_id", "model_id"],
    )
    op.create_check_constraint(
        op.f("ck_bookings_owned_vehicle_pin"), "bookings", "owned_vehicle_id IS NULL OR vehicle_model_id IS NOT NULL"
    )
    op.execute("""
        CREATE FUNCTION protect_owned_identity() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.vehicle_id IS DISTINCT FROM OLD.vehicle_id OR NEW.owner_id IS DISTINCT FROM OLD.owner_id
                OR NEW.model_id IS DISTINCT FROM OLD.model_id OR NEW.created_at IS DISTINCT FROM OLD.created_at
                OR (OLD.archived_at IS NOT NULL AND NEW.archived_at IS DISTINCT FROM OLD.archived_at) THEN
                RAISE EXCEPTION 'Owned vehicle identity/archive is immutable' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute(
        "CREATE TRIGGER protect_owned_identity BEFORE UPDATE ON owned_vehicles FOR EACH ROW EXECUTE FUNCTION protect_owned_identity()"
    )


def downgrade():
    _require_empty()
    op.execute("DROP TRIGGER protect_owned_identity ON owned_vehicles")
    op.execute("DROP FUNCTION protect_owned_identity()")
    op.drop_constraint(op.f("ck_bookings_owned_vehicle_pin"), "bookings", type_="check")
    op.drop_constraint("fk_bookings_owned_vehicle", "bookings", type_="foreignkey")
    op.drop_column("bookings", "owned_vehicle_id")
    op.drop_table("owned_vehicles")
    op.drop_constraint(op.f("ck_users_account_kind"), "users", type_="check")
    op.drop_constraint("fk_users_origin_run_id_runs", "users", type_="foreignkey")
    op.drop_column("users", "origin_run_id")
    op.drop_column("users", "account_kind")
