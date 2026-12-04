"""Versioned vehicle identities, technical revisions and checkpoint pins."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_models",
        sa.Column("model_id", sa.String(32), primary_key=True),
        sa.Column("model_code", sa.String(64), nullable=False, unique=True),
        sa.Column("manufacturer", sa.String(32), nullable=False),
        sa.Column("commercial_model", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("model_year", sa.Integer()),
        sa.Column("variant", sa.String(128)),
        sa.Column("visual_asset_key", sa.String(16), nullable=False),
        sa.Column("legacy_code", sa.String(64), unique=True),
        sa.Column("legacy_label", sa.String(128)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("model_code ~ '^[A-Z][A-Z0-9]*_[A-Z0-9]+_P[0-9]{3}$'", name="canonical_code"),
        sa.CheckConstraint("visual_asset_key IN ('VF3','VF8','VF9')", name="visual_asset"),
        sa.CheckConstraint("status IN ('active','retired')", name="lifecycle"),
    )
    op.create_table(
        "vehicle_model_revisions",
        sa.Column("model_revision_id", sa.String(32), primary_key=True),
        sa.Column("model_id", sa.String(32), sa.ForeignKey("vehicle_models.model_id"), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("usable_capacity_kwh", sa.Float(), nullable=False),
        sa.Column("max_ac_power_kw", sa.Float(), nullable=False),
        sa.Column("max_dc_kw", sa.Float()),
        sa.Column("charging_efficiency", sa.Float()),
        sa.Column("curve_id", sa.String(64)),
        sa.Column("curve_version", sa.String(32)),
        sa.Column("field_provenance", JSONB(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("model_id", "revision_no", name="uq_vehicle_model_revision_number"),
        sa.UniqueConstraint("model_id", "model_revision_id", name="uq_vehicle_model_revision_identity"),
        sa.CheckConstraint("revision_no > 0", name="positive_revision"),
        sa.CheckConstraint(
            "usable_capacity_kwh > 0 AND usable_capacity_kwh < 'Infinity'::float8 AND "
            "max_ac_power_kw > 0 AND max_ac_power_kw < 'Infinity'::float8 AND "
            "(max_dc_kw IS NULL OR (max_dc_kw > 0 AND max_dc_kw < 'Infinity'::float8)) AND "
            "(charging_efficiency IS NULL OR (charging_efficiency > 0 AND charging_efficiency <= 1))",
            name="finite_specs",
        ),
        sa.CheckConstraint(
            "(max_dc_kw IS NULL AND curve_id IS NULL AND curve_version IS NULL) OR "
            "(max_dc_kw IS NOT NULL AND curve_id IS NOT NULL AND curve_version IS NOT NULL)",
            name="dc_curve",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND published_at IS NULL) OR "
            "(status IN ('published','retired') AND published_at IS NOT NULL)",
            name="lifecycle",
        ),
        sa.CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash"),
    )
    op.create_index(
        "uq_vehicle_model_published_revision",
        "vehicle_model_revisions",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.add_column("runs", sa.Column("catalog_digest", sa.String(64)))
    op.add_column("runs", sa.Column("vehicle_catalog_manifest", JSONB()))
    op.create_table(
        "run_vehicle_revisions",
        sa.Column("run_id", sa.String(64), sa.ForeignKey("runs.run_id"), primary_key=True),
        sa.Column("model_id", sa.String(32), primary_key=True),
        sa.Column("model_revision_id", sa.String(32), nullable=False),
        sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id", "model_revision_id"],
            ["vehicle_model_revisions.model_id", "vehicle_model_revisions.model_revision_id"],
            name="fk_run_vehicle_model_revision",
        ),
        sa.UniqueConstraint("run_id", "model_id", "model_revision_id", name="uq_run_vehicle_revision_pin"),
    )
    op.create_index(
        "ix_run_vehicle_revision_model_revision", "run_vehicle_revisions", ["model_id", "model_revision_id"]
    )
    for name, length in (("vehicle_run_id", 64), ("vehicle_model_id", 32), ("model_revision_id", 32)):
        op.add_column("bookings", sa.Column(name, sa.String(length)))
    op.create_foreign_key(
        "fk_bookings_vehicle_pin",
        "bookings",
        "run_vehicle_revisions",
        ["vehicle_run_id", "vehicle_model_id", "model_revision_id"],
        ["run_id", "model_id", "model_revision_id"],
        match="FULL",
    )
    _install_triggers()


def _install_triggers() -> None:
    op.execute("""
        CREATE FUNCTION protect_vehicle_model() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status')
               OR (OLD.status = 'retired' AND NEW.status <> 'retired') THEN
                RAISE EXCEPTION 'Vehicle identity is immutable' USING ERRCODE = '23514',
                    CONSTRAINT = 'ck_vehicle_models_immutable_identity';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_vehicle_model BEFORE UPDATE OR DELETE ON vehicle_models
            FOR EACH ROW EXECUTE FUNCTION protect_vehicle_model()
    """)
    op.execute("""
        CREATE FUNCTION protect_vehicle_revision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status IN ('published','retired') AND (
               TG_OP = 'DELETE' OR (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status')
               OR (OLD.status = 'retired' AND NEW.status <> 'retired')
               OR (OLD.status = 'published' AND NEW.status = 'draft')) THEN
                RAISE EXCEPTION 'Published vehicle revision is immutable' USING ERRCODE = '23514',
                    CONSTRAINT = 'ck_vehicle_model_revisions_immutable_published';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_vehicle_revision BEFORE UPDATE OR DELETE ON vehicle_model_revisions
            FOR EACH ROW EXECUTE FUNCTION protect_vehicle_revision()
    """)
    op.execute("""
        CREATE FUNCTION protect_vehicle_pin() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' OR NOT EXISTS (
                SELECT 1 FROM runs r
                WHERE r.run_id = NEW.run_id AND r.status = 'created'
                AND r.vehicle_catalog_manifest @> jsonb_build_array(jsonb_build_object(
                    'model_id', NEW.model_id, 'model_revision_id', NEW.model_revision_id
                ))
            ) THEN
                RAISE EXCEPTION 'Run vehicle pins are immutable' USING ERRCODE = '23514',
                    CONSTRAINT = 'ck_run_vehicle_revisions_immutable_pin';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_vehicle_pin BEFORE INSERT OR UPDATE OR DELETE ON run_vehicle_revisions
            FOR EACH ROW EXECUTE FUNCTION protect_vehicle_pin()
    """)
    op.execute("""
        CREATE FUNCTION protect_run_catalog() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (NEW.catalog_digest, NEW.vehicle_catalog_manifest)
                IS DISTINCT FROM (OLD.catalog_digest, OLD.vehicle_catalog_manifest) THEN
                RAISE EXCEPTION 'Run vehicle catalog is immutable' USING ERRCODE = '23514',
                    CONSTRAINT = 'ck_runs_immutable_vehicle_manifest';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_run_catalog BEFORE UPDATE ON runs
            FOR EACH ROW EXECUTE FUNCTION protect_run_catalog()
    """)
    op.execute("""
        CREATE FUNCTION enforce_booking_vehicle_pin() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE pin jsonb := NEW.payload -> 'vehicle_pin';
        BEGIN
            IF NEW.model_revision_id IS NULL THEN
                IF pin IS NULL AND NOT EXISTS (SELECT 1 FROM runs WHERE catalog_digest IS NOT NULL) THEN RETURN NEW; END IF;
            ELSIF EXISTS (
                SELECT 1 FROM runs r, jsonb_array_elements(r.vehicle_catalog_manifest) entry
                WHERE r.run_id = NEW.vehicle_run_id AND r.status IN ('created','active')
                AND entry @> jsonb_build_object(
                    'model_id', NEW.vehicle_model_id, 'model_revision_id', NEW.model_revision_id,
                    'vehicle_model', NEW.vehicle_model
                )
                AND pin = jsonb_build_object(
                    'run_id', r.run_id, 'model_id', entry->'model_id', 'model_revision_id', entry->'model_revision_id',
                    'vehicle_model', entry->'vehicle_model', 'display_name', entry->'display_name',
                    'visual_asset_key', entry->'visual_asset_key', 'usable_capacity_kwh', entry->'usable_capacity_kwh',
                    'max_dc_kw', entry->'max_dc_kw', 'curve_id', entry->'dc_curve', 'curve_version', entry->'curve_version',
                    'effective_efficiency', entry->'effective_efficiency', 'content_hash', entry->'content_hash'
                )
            ) AND NEW.payload -> 'request' ->> 'vehicle_model' = NEW.vehicle_model
              AND NEW.payload -> 'energy' ->> 'vehicle_model' = NEW.vehicle_model
              AND NEW.payload -> 'energy' -> 'efficiency' = pin -> 'effective_efficiency'
              AND (TG_OP = 'INSERT' OR OLD.model_revision_id = NEW.model_revision_id) THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Booking requires its pinned vehicle revision' USING ERRCODE = '23514',
                CONSTRAINT = 'ck_bookings_vehicle_pin_payload';
        END $$;
        CREATE TRIGGER enforce_booking_vehicle_pin BEFORE INSERT OR UPDATE ON bookings
            FOR EACH ROW EXECUTE FUNCTION enforce_booking_vehicle_pin()
    """)


def downgrade() -> None:
    for trigger, table in (
        ("enforce_booking_vehicle_pin", "bookings"),
        ("protect_run_catalog", "runs"),
        ("protect_vehicle_pin", "run_vehicle_revisions"),
        ("protect_vehicle_revision", "vehicle_model_revisions"),
        ("protect_vehicle_model", "vehicle_models"),
    ):
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"DROP FUNCTION {trigger}()")
    op.drop_constraint("fk_bookings_vehicle_pin", "bookings", type_="foreignkey")
    for name in ("model_revision_id", "vehicle_model_id", "vehicle_run_id"):
        op.drop_column("bookings", name)
    op.drop_table("run_vehicle_revisions")
    op.drop_column("runs", "vehicle_catalog_manifest")
    op.drop_column("runs", "catalog_digest")
    op.drop_table("vehicle_model_revisions")
    op.drop_table("vehicle_models")
