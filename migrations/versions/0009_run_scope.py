"""Run-scoped operational storage, phase A of G7.4.

Only empty operational checkpoints are eligible; historical import requires an
explicit reviewed migration. Runtime reuse is deliberately NOT enabled here.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TABLES = (
    "bookings",
    "idempotency_keys",
    "schedule_plans",
    "approvals",
    "decision_log",
    "notifications",
    "station_events",
    "load_points",
    "decision_traces",
    "decision_trace_bookings",
    "negotiation_proposals",
    "negotiation_consents",
    "vehicle_revisions",
)
KEYS = {
    "idempotency_keys": ("resident_id", "key"),
    "schedule_plans": ("version",),
    "load_points": ("ts",),
}
OLD_FKS = (
    ("idempotency_keys", "fk_idempotency_keys_booking_id_bookings", "bookings", ["booking_id"], ["booking_id"], None),
    (
        "decision_trace_bookings",
        "fk_decision_trace_bookings_correlation_id_decision_traces",
        "decision_traces",
        ["correlation_id"],
        ["correlation_id"],
        "CASCADE",
    ),
    (
        "negotiation_proposals",
        "fk_negotiation_proposals_booking_id_bookings",
        "bookings",
        ["booking_id"],
        ["booking_id"],
        None,
    ),
    (
        "negotiation_consents",
        "fk_negotiation_consents_booking_id_bookings",
        "bookings",
        ["booking_id"],
        ["booking_id"],
        None,
    ),
    (
        "negotiation_consents",
        "fk_negotiation_consents_proposal_id_negotiation_proposals",
        "negotiation_proposals",
        ["proposal_id"],
        ["proposal_id"],
        None,
    ),
    ("vehicle_revisions", "fk_vehicle_revisions_booking_id_bookings", "bookings", ["booking_id"], ["booking_id"], None),
    (
        "vehicle_revisions",
        "fk_vehicle_revisions_proposal_id_negotiation_proposals",
        "negotiation_proposals",
        ["proposal_id"],
        ["proposal_id"],
        None,
    ),
    (
        "vehicle_revisions",
        "fk_vehicle_revisions_consent_id_negotiation_consents",
        "negotiation_consents",
        ["consent_id"],
        ["consent_id"],
        None,
    ),
)
UNIQUE = (
    ("bookings", "uq_bookings_run_booking", ["run_id", "booking_id"]),
    ("bookings", "uq_bookings_run_booking_owner", ["run_id", "booking_id", "resident_id"]),
    ("decision_traces", "uq_traces_run_correlation", ["run_id", "correlation_id"]),
    ("station_events", "uq_station_events_run_event", ["run_id", "event_id"]),
    ("negotiation_proposals", "uq_proposals_run_subject", ["run_id", "proposal_id", "booking_id", "owner_id"]),
    (
        "negotiation_consents",
        "uq_consents_run_subject",
        ["run_id", "consent_id", "proposal_id", "booking_id", "resident_id"],
    ),
)
NEW_FKS = (
    (
        "idempotency_keys",
        "fk_idempotency_booking_scope",
        "bookings",
        ["run_id", "booking_id", "resident_id"],
        ["run_id", "booking_id", "resident_id"],
        None,
    ),
    (
        "decision_trace_bookings",
        "fk_trace_link_scope",
        "decision_traces",
        ["run_id", "correlation_id"],
        ["run_id", "correlation_id"],
        "CASCADE",
    ),
    (
        "negotiation_proposals",
        "fk_proposal_booking_scope",
        "bookings",
        ["run_id", "booking_id", "owner_id"],
        ["run_id", "booking_id", "resident_id"],
        None,
    ),
    (
        "negotiation_consents",
        "fk_consent_booking_scope",
        "bookings",
        ["run_id", "booking_id", "resident_id"],
        ["run_id", "booking_id", "resident_id"],
        None,
    ),
    (
        "negotiation_consents",
        "fk_consent_proposal_scope",
        "negotiation_proposals",
        ["run_id", "proposal_id", "booking_id", "resident_id"],
        ["run_id", "proposal_id", "booking_id", "owner_id"],
        None,
    ),
    (
        "vehicle_revisions",
        "fk_revision_consent_scope",
        "negotiation_consents",
        ["run_id", "consent_id", "proposal_id", "booking_id", "resident_id"],
        ["run_id", "consent_id", "proposal_id", "booking_id", "resident_id"],
        None,
    ),
)
INDEXES = (
    ("bookings", "ix_bookings_resident_status", ["resident_id", "status"], None),
    ("bookings", "ix_bookings_status_deadline", ["status", "deadline"], None),
    (
        "bookings",
        "uq_bookings_one_active_per_resident",
        ["resident_id"],
        "status IN ('confirmed', 'queued', 'charging')",
    ),
    ("approvals", "ix_approvals_status_expires", ["status", "expires_at"], None),
    ("approvals", "ix_approvals_requested_status", ["requested_from", "status"], None),
    ("decision_log", "ix_decision_log_guard_seq", ["guard_passed", "seq"], None),
    ("decision_log", "ix_decision_log_booking_seq", ["booking_id", "seq"], None),
    ("notifications", "ix_notifications_resident_created", ["resident_id", "created_at"], None),
    ("station_events", "ix_station_events_occurred", ["occurred_at"], None),
    ("decision_traces", "ix_decision_traces_decided", ["decided_at"], None),
    ("decision_trace_bookings", "ix_decision_trace_bookings_window", ["booking_id", "decided_at"], None),
    ("negotiation_proposals", "ix_negotiation_proposals_owner_status", ["owner_id", "status"], None),
    ("negotiation_proposals", "ix_negotiation_proposals_booking_created", ["booking_id", "created_at"], None),
    ("negotiation_proposals", "ix_negotiation_proposals_status_expires", ["status", "expires_at"], None),
    (
        "negotiation_proposals",
        "uq_negotiation_proposals_one_active_per_booking",
        ["booking_id"],
        "status IN ('proposed', 'approved')",
    ),
    ("negotiation_consents", "ix_negotiation_consents_proposal", ["proposal_id", "recorded_at"], None),
    ("negotiation_consents", "ix_negotiation_consents_booking", ["booking_id", "recorded_at"], None),
    (
        "negotiation_consents",
        "uq_negotiation_consents_resident_idempotency",
        ["resident_id", "idempotency_key"],
        "idempotency_key IS NOT NULL",
    ),
    ("vehicle_revisions", "ix_vehicle_revisions_booking_applied", ["booking_id", "applied_at"], None),
    ("vehicle_revisions", "ix_vehicle_revisions_proposal", ["proposal_id"], None),
)


def _empty():
    # SQL mode intentionally unsupported: this safety check must inspect live data.
    conn = op.get_bind()
    if any(conn.scalar(sa.text(f'SELECT EXISTS (SELECT 1 FROM "{table}")')) for table in ("runs", *TABLES, "users")):
        raise ValueError(
            "G7.4A requires an unused operational checkpoint; retain historical data and provision another DB."
        )


def _indexes(scoped):
    for table, name, keys, predicate in INDEXES:
        op.drop_index(name, table_name=table)
        op.create_index(
            name,
            table,
            (["run_id"] if scoped else []) + keys,
            unique=predicate is not None,
            postgresql_where=sa.text(predicate) if predicate else None,
        )


def upgrade():
    _empty()
    for table in TABLES:
        op.add_column(table, sa.Column("run_id", sa.String(64), nullable=False))
        op.create_foreign_key(f"fk_{table}_run_id_runs", table, "runs", ["run_id"], ["run_id"])
    for table, name, *_ in OLD_FKS:
        op.drop_constraint(name, table, type_="foreignkey")
    for table, keys in KEYS.items():
        op.drop_constraint(f"pk_{table}", table, type_="primary")
        op.create_primary_key(f"pk_{table}", table, ["run_id", *keys])
    op.drop_constraint("uq_station_events_event_id", "station_events", type_="unique")
    for table, name, keys in UNIQUE:
        op.create_unique_constraint(name, table, keys)
    for table, name, target, keys, foreign, cascade in NEW_FKS:
        op.create_foreign_key(name, table, target, keys, foreign, ondelete=cascade)
    op.create_check_constraint(
        op.f("ck_bookings_vehicle_run_scope"), "bookings", "vehicle_run_id IS NULL OR vehicle_run_id = run_id"
    )
    # Stage A still refuses a second product run at startup. Database supports scoped keys.
    op.drop_constraint("uq_runs_single_use_slot", "runs", type_="unique")
    op.create_index(
        "uq_runs_current_owner",
        "runs",
        ["single_use_slot"],
        unique=True,
        postgresql_where=sa.text("status IN ('created','active')"),
    )
    op.create_check_constraint(
        op.f("ck_runs_status"), "runs", "status IN ('created','active','completed','stopped','failed')"
    )
    _indexes(True)
    op.execute("""
        CREATE FUNCTION protect_operational_run() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE target_run text;
        BEGIN
            IF TG_OP='UPDATE' AND NEW.run_id IS DISTINCT FROM OLD.run_id THEN
                RAISE EXCEPTION 'Operational run scope is immutable' USING ERRCODE='23514';
            END IF;
            target_run := CASE WHEN TG_OP='DELETE' THEN OLD.run_id ELSE NEW.run_id END;
            PERFORM 1 FROM runs WHERE run_id=target_run AND status IN ('created','active') FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Historical run is read-only' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE FUNCTION protect_run_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.run_id IS DISTINCT FROM OLD.run_id OR NEW.owner_fence IS DISTINCT FROM OLD.owner_fence
                OR NEW.created_at IS DISTINCT FROM OLD.created_at OR NEW.single_use_slot IS DISTINCT FROM OLD.single_use_slot THEN
                RAISE EXCEPTION 'Run identity is immutable' USING ERRCODE='23514';
            END IF;
            IF OLD.status IN ('completed','stopped','failed') AND NEW IS DISTINCT FROM OLD THEN
                RAISE EXCEPTION 'Terminal run is read-only' USING ERRCODE='23514';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
                (OLD.status='created' AND NEW.status IN ('active','stopped','failed'))
                OR (OLD.status='active' AND NEW.status IN ('completed','stopped','failed'))
            ) THEN
                RAISE EXCEPTION 'Invalid run lifecycle transition' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute(
        "CREATE TRIGGER protect_run_lifecycle BEFORE UPDATE ON runs "
        "FOR EACH ROW EXECUTE FUNCTION protect_run_lifecycle()"
    )
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER protect_operational_run BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION protect_operational_run()"
        )


def downgrade():
    _empty()
    for table in TABLES:
        op.execute(f"DROP TRIGGER protect_operational_run ON {table}")
    op.execute("DROP FUNCTION protect_operational_run()")
    op.execute("DROP TRIGGER protect_run_lifecycle ON runs")
    op.execute("DROP FUNCTION protect_run_lifecycle()")
    _indexes(False)
    op.drop_constraint(op.f("ck_runs_status"), "runs", type_="check")
    op.drop_index("uq_runs_current_owner", table_name="runs")
    op.create_unique_constraint("uq_runs_single_use_slot", "runs", ["single_use_slot"])
    op.drop_constraint(op.f("ck_bookings_vehicle_run_scope"), "bookings", type_="check")
    for table, name, *_ in reversed(NEW_FKS):
        op.drop_constraint(name, table, type_="foreignkey")
    for table, name, _ in reversed(UNIQUE):
        op.drop_constraint(name, table, type_="unique")
    op.create_unique_constraint("uq_station_events_event_id", "station_events", ["event_id"])
    for table, keys in KEYS.items():
        op.drop_constraint(f"pk_{table}", table, type_="primary")
        op.create_primary_key(f"pk_{table}", table, [k for k in keys if k != "resident_id"])
    for table, name, target, keys, foreign, cascade in OLD_FKS:
        op.create_foreign_key(name, table, target, keys, foreign, ondelete=cascade)
    for table in TABLES:
        op.drop_constraint(f"fk_{table}_run_id_runs", table, type_="foreignkey")
        op.drop_column(table, "run_id")
