"""Immutable weekly tariff catalog and isolated checkpoint pin (no historical backfill)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tariff_versions",
        sa.Column("version_id", sa.String(32), primary_key=True),
        sa.Column("tariff_key", sa.String(64), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("voltage_category", sa.String(32), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.Column("definition", JSONB(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.UniqueConstraint("tariff_key", "version", name="uq_tariff_version"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="effective_interval"),
        sa.CheckConstraint("status IN ('draft','published')", name="lifecycle"),
        sa.CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash"),
    )
    op.create_index(
        "ix_tariff_versions_selection",
        "tariff_versions",
        ["tariff_key", "timezone", "voltage_category", "effective_from"],
    )
    op.create_table(
        "tariff_periods",
        sa.Column("version_id", sa.String(32), sa.ForeignKey("tariff_versions.version_id"), primary_key=True),
        sa.Column("weekday", sa.Integer(), primary_key=True),
        sa.Column("start_minute", sa.Integer(), primary_key=True),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(16), nullable=False),
        sa.Column("price_per_kwh", sa.Numeric(), nullable=False),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="weekday"),
        sa.CheckConstraint("start_minute >= 0 AND end_minute <= 1440 AND start_minute < end_minute", name="minutes"),
        sa.CheckConstraint("name IN ('off_peak','normal','peak')", name="band"),
        sa.CheckConstraint("price_per_kwh > 0 AND price_per_kwh < 'Infinity'::numeric", name="price"),
    )
    op.create_index("ix_tariff_periods_end", "tariff_periods", ["version_id", "weekday", "end_minute"])
    op.add_column("runs", sa.Column("tariff_version_id", sa.String(32)))
    op.add_column("runs", sa.Column("tariff_digest", sa.String(64)))
    op.add_column("runs", sa.Column("tariff_manifest", JSONB()))
    op.create_foreign_key("fk_runs_tariff_version", "runs", "tariff_versions", ["tariff_version_id"], ["version_id"])
    op.execute("""
        CREATE FUNCTION protect_tariff_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft' THEN RAISE EXCEPTION 'Tariff must start draft' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END IF;
            IF OLD.status = 'published' THEN
                RAISE EXCEPTION 'Published tariff is immutable' USING ERRCODE='23514';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            IF NEW.status = 'published' THEN
                IF (SELECT count(DISTINCT weekday) FROM tariff_periods WHERE version_id=NEW.version_id) <> 7
                OR EXISTS (
                    SELECT 1 FROM (
                        SELECT start_minute, end_minute,
                               lag(end_minute,1,0) OVER (PARTITION BY weekday ORDER BY start_minute) AS previous_end,
                               max(end_minute) OVER (PARTITION BY weekday) AS final_end
                        FROM tariff_periods WHERE version_id=NEW.version_id
                    ) p WHERE start_minute <> previous_end OR final_end <> 1440
                ) THEN RAISE EXCEPTION 'Tariff coverage invalid' USING ERRCODE='23514'; END IF;
                IF EXISTS (SELECT 1 FROM tariff_versions v
                    WHERE v.tariff_key=NEW.tariff_key AND v.status='published'
                    AND v.version_id<>NEW.version_id
                    AND daterange(v.effective_from,v.effective_to,'[)') && daterange(NEW.effective_from,NEW.effective_to,'[)'))
                THEN RAISE EXCEPTION 'Tariff versions overlap' USING ERRCODE='23514'; END IF;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_tariff_version BEFORE INSERT OR UPDATE OR DELETE ON tariff_versions
            FOR EACH ROW EXECUTE FUNCTION protect_tariff_version()
    """)
    op.execute("""
        CREATE FUNCTION protect_tariff_period() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE vid text;
        BEGIN
            IF TG_OP = 'UPDATE' AND NEW.version_id <> OLD.version_id THEN
                RAISE EXCEPTION 'Tariff period parent is immutable' USING ERRCODE='23514';
            END IF;
            vid := CASE WHEN TG_OP='INSERT' THEN NEW.version_id ELSE OLD.version_id END;
            IF NOT EXISTS (SELECT 1 FROM tariff_versions WHERE version_id=vid AND status='draft' FOR UPDATE)
            THEN RAISE EXCEPTION 'Published tariff periods are immutable' USING ERRCODE='23514'; END IF;
            IF TG_OP='DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_tariff_period BEFORE INSERT OR UPDATE OR DELETE ON tariff_periods
            FOR EACH ROW EXECUTE FUNCTION protect_tariff_period()
    """)
    op.execute("""
        CREATE FUNCTION protect_run_tariff() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='UPDATE' THEN
                IF (NEW.tariff_version_id, NEW.tariff_digest, NEW.tariff_manifest)
                   IS DISTINCT FROM (OLD.tariff_version_id, OLD.tariff_digest, OLD.tariff_manifest)
                THEN RAISE EXCEPTION 'Run tariff pin is immutable' USING ERRCODE='23514'; END IF;
            ELSIF NEW.catalog_digest IS NOT NULL AND (
                NEW.tariff_version_id IS NULL OR NEW.tariff_digest IS NULL OR NEW.tariff_manifest IS NULL OR
                NOT EXISTS (SELECT 1 FROM tariff_versions v WHERE v.version_id=NEW.tariff_version_id
                    AND v.content_hash=NEW.tariff_digest AND v.status='published')
            ) THEN RAISE EXCEPTION 'Run requires a published tariff pin' USING ERRCODE='23514'; END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_run_tariff BEFORE INSERT OR UPDATE ON runs FOR EACH ROW EXECUTE FUNCTION protect_run_tariff()
    """)


def downgrade():
    for trigger, table in (
        ("protect_run_tariff", "runs"),
        ("protect_tariff_period", "tariff_periods"),
        ("protect_tariff_version", "tariff_versions"),
    ):
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"DROP FUNCTION {trigger}()")
    op.drop_constraint("fk_runs_tariff_version", "runs", type_="foreignkey")
    for name in ("tariff_manifest", "tariff_digest", "tariff_version_id"):
        op.drop_column("runs", name)
    op.drop_table("tariff_periods")
    op.drop_table("tariff_versions")
