"""AI-1 Gate G2 negotiation proposals, resident consents, and vehicle revisions.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_JSON_DOC = sa.JSON().with_variant(JSONB(astext_type=sa.Text()), "postgresql")
_ACTIVE_PROPOSAL_SQL = sa.text("status IN ('proposed', 'approved')")
_HAS_IDEMPOTENCY_KEY_SQL = sa.text("idempotency_key IS NOT NULL")


def upgrade() -> None:
    op.add_column("notifications", sa.Column("proposal_id", sa.String(length=48), nullable=True))

    op.create_table(
        "negotiation_proposals",
        sa.Column("proposal_id", sa.String(length=48), nullable=False),
        sa.Column("station_id", sa.String(length=64), nullable=False),
        sa.Column("booking_id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("recovery_required", sa.Boolean(), nullable=False),
        sa.Column("snapshot_id", sa.String(length=48), nullable=False),
        sa.Column("snapshot_digest", sa.String(length=64), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("booking_version", sa.Integer(), nullable=False),
        sa.Column("chosen_option_id", sa.String(length=48), nullable=True),
        sa.Column("chosen_patch_sha256", sa.String(length=64), nullable=True),
        sa.Column("shortfall_kwh", sa.Float(), nullable=True),
        sa.Column("supersedes_proposal_id", sa.String(length=48), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", _JSON_DOC, nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["bookings.booking_id"], name=op.f("fk_negotiation_proposals_booking_id_bookings")
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.user_id"], name=op.f("fk_negotiation_proposals_owner_id_users")),
        sa.PrimaryKeyConstraint("proposal_id", name=op.f("pk_negotiation_proposals")),
    )
    with op.batch_alter_table("negotiation_proposals", schema=None) as batch_op:
        batch_op.create_index("ix_negotiation_proposals_owner_status", ["owner_id", "status"], unique=False)
        batch_op.create_index("ix_negotiation_proposals_booking_created", ["booking_id", "created_at"], unique=False)
        batch_op.create_index("ix_negotiation_proposals_status_expires", ["status", "expires_at"], unique=False)
        batch_op.create_index(
            "uq_negotiation_proposals_one_active_per_booking",
            ["booking_id"],
            unique=True,
            postgresql_where=_ACTIVE_PROPOSAL_SQL,
            sqlite_where=_ACTIVE_PROPOSAL_SQL,
        )

    op.create_table(
        "negotiation_consents",
        sa.Column("consent_id", sa.String(length=48), nullable=False),
        sa.Column("proposal_id", sa.String(length=48), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("option_id", sa.String(length=48), nullable=True),
        sa.Column("patch_sha256", sa.String(length=64), nullable=True),
        sa.Column("station_id", sa.String(length=64), nullable=False),
        sa.Column("booking_id", sa.String(length=32), nullable=False),
        sa.Column("resident_id", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=80), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", _JSON_DOC, nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["bookings.booking_id"], name=op.f("fk_negotiation_consents_booking_id_bookings")
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["negotiation_proposals.proposal_id"],
            name=op.f("fk_negotiation_consents_proposal_id_negotiation_proposals"),
        ),
        sa.ForeignKeyConstraint(
            ["resident_id"], ["users.user_id"], name=op.f("fk_negotiation_consents_resident_id_users")
        ),
        sa.PrimaryKeyConstraint("consent_id", name=op.f("pk_negotiation_consents")),
    )
    with op.batch_alter_table("negotiation_consents", schema=None) as batch_op:
        batch_op.create_index("ix_negotiation_consents_proposal", ["proposal_id", "recorded_at"], unique=False)
        batch_op.create_index("ix_negotiation_consents_booking", ["booking_id", "recorded_at"], unique=False)
        batch_op.create_index(
            "uq_negotiation_consents_resident_idempotency",
            ["resident_id", "idempotency_key"],
            unique=True,
            postgresql_where=_HAS_IDEMPOTENCY_KEY_SQL,
            sqlite_where=_HAS_IDEMPOTENCY_KEY_SQL,
        )

    op.create_table(
        "vehicle_revisions",
        sa.Column("revision_id", sa.String(length=48), nullable=False),
        sa.Column("proposal_id", sa.String(length=48), nullable=False),
        sa.Column("consent_id", sa.String(length=48), nullable=False),
        sa.Column("station_id", sa.String(length=64), nullable=False),
        sa.Column("booking_id", sa.String(length=32), nullable=False),
        sa.Column("resident_id", sa.String(length=32), nullable=False),
        sa.Column("option_id", sa.String(length=48), nullable=False),
        sa.Column("patch_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", _JSON_DOC, nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["bookings.booking_id"], name=op.f("fk_vehicle_revisions_booking_id_bookings")
        ),
        sa.ForeignKeyConstraint(
            ["consent_id"],
            ["negotiation_consents.consent_id"],
            name=op.f("fk_vehicle_revisions_consent_id_negotiation_consents"),
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["negotiation_proposals.proposal_id"],
            name=op.f("fk_vehicle_revisions_proposal_id_negotiation_proposals"),
        ),
        sa.ForeignKeyConstraint(
            ["resident_id"], ["users.user_id"], name=op.f("fk_vehicle_revisions_resident_id_users")
        ),
        sa.PrimaryKeyConstraint("revision_id", name=op.f("pk_vehicle_revisions")),
    )
    with op.batch_alter_table("vehicle_revisions", schema=None) as batch_op:
        batch_op.create_index("ix_vehicle_revisions_booking_applied", ["booking_id", "applied_at"], unique=False)
        batch_op.create_index("ix_vehicle_revisions_proposal", ["proposal_id"], unique=False)


def downgrade() -> None:
    op.drop_table("vehicle_revisions")
    op.drop_table("negotiation_consents")
    op.drop_table("negotiation_proposals")
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.drop_column("proposal_id")
