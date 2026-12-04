"""Các bảng của ChargePilot — cột khoá + `payload` (docs/plan/40-database.md §3).

Quy ước:
  - Cột khoá phục vụ lọc / sắp xếp / ràng buộc. `payload` = model_dump(mode="json") của model
    Pydantic tương ứng và là bản gốc khi đọc lại. Chỉ src/db/mappers.py ghi cả hai.
  - Mọi thời điểm dùng UtcDateTime. Mọi id là chuỗi do tầng ứng dụng sinh (uuid4().hex).
  - Đổi file này → viết revision trong migrations/versions/ (test_migrations.py kiểm).
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base
from src.db.types import JsonDoc, UtcDateTime

# Trạng thái booking "đang hiệu lực" — khớp BookingStatus trong src/models/charging.py.
ACTIVE_BOOKING_STATUSES = ("confirmed", "queued", "charging")
_ACTIVE_BOOKING_SQL = text("status IN ('confirmed', 'queued', 'charging')")

# Trạng thái đề xuất thương lượng đang hiệu lực (C10 / R03) — khoá cả PROPOSED lẫn APPROVED.
ACTIVE_PROPOSAL_STATUSES = ("proposed", "approved")
_ACTIVE_PROPOSAL_SQL = text("status IN ('proposed', 'approved')")
_HAS_IDEMPOTENCY_KEY_SQL = text("idempotency_key IS NOT NULL")


class RunOwned:
    """Operational rows belong to exactly one run (never a global query)."""

    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.run_id"), nullable=False)


class UserRow(Base):
    """FR1, F8 — tài khoản. Bảng DUY NHẤT chứa email; nơi khác chỉ dùng user_id giả danh."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "(account_kind = 'account' AND origin_run_id IS NULL) OR "
            "(account_kind = 'background' AND origin_run_id IS NOT NULL AND role = 'resident' AND password_hash IS NULL) OR "
            "(account_kind = 'local_operator' AND origin_run_id IS NULL AND role = 'operator' AND password_hash IS NULL)",
            name="account_kind",
        ),
    )

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))
    display_name: Mapped[str] = mapped_column(String(80))
    vehicle_model: Mapped[str | None] = mapped_column(String(64))
    default_soc_target: Mapped[float | None] = mapped_column(Float)
    consent: Mapped[dict] = mapped_column(JsonDoc)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    account_kind: Mapped[str] = mapped_column(String(16), default="account", server_default="account")
    origin_run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.run_id"))


class OwnedVehicleRow(Base):
    __tablename__ = "owned_vehicles"
    __table_args__ = (
        UniqueConstraint("owner_id", "vehicle_id", "model_id", name="uq_owned_vehicle_owner_model"),
        CheckConstraint("NOT is_default OR archived_at IS NULL", name="default_active"),
        Index("ix_owned_vehicles_owner", "owner_id"),
        Index(
            "uq_owned_vehicles_default",
            "owner_id",
            unique=True,
            postgresql_where=text("is_default AND archived_at IS NULL"),
        ),
    )

    vehicle_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    model_id: Mapped[str] = mapped_column(String(32), ForeignKey("vehicle_models.model_id"))
    nickname: Mapped[str] = mapped_column(String(80))
    is_default: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    archived_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class BookingRow(RunOwned, Base):
    """FR2, FR8, US2 — payload = Booking."""

    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("run_id", "booking_id", name="uq_bookings_run_booking"),
        UniqueConstraint("run_id", "booking_id", "resident_id", name="uq_bookings_run_booking_owner"),
        CheckConstraint("vehicle_run_id IS NULL OR vehicle_run_id = run_id", name="vehicle_run_scope"),
        CheckConstraint("owned_vehicle_id IS NULL OR vehicle_model_id IS NOT NULL", name="owned_vehicle_pin"),
        ForeignKeyConstraint(
            ["resident_id", "owned_vehicle_id", "vehicle_model_id"],
            ["owned_vehicles.owner_id", "owned_vehicles.vehicle_id", "owned_vehicles.model_id"],
            name="fk_bookings_owned_vehicle",
        ),
        Index("ix_bookings_resident_status", "run_id", "resident_id", "status"),
        Index("ix_bookings_status_deadline", "run_id", "status", "deadline"),
        ForeignKeyConstraint(
            ["vehicle_run_id", "vehicle_model_id", "model_revision_id"],
            [
                "run_vehicle_revisions.run_id",
                "run_vehicle_revisions.model_id",
                "run_vehicle_revisions.model_revision_id",
            ],
            name="fk_bookings_vehicle_pin",
            match="FULL",
        ),
        # Mặc định Q6: mỗi cư dân tối đa MỘT booking đang hiệu lực — ràng buộc ở tầng DB để hai
        # request đồng thời không lọt. Index duy nhất một phần: PostgreSQL.
        Index(
            "uq_bookings_one_active_per_resident",
            "run_id",
            "resident_id",
            unique=True,
            postgresql_where=_ACTIVE_BOOKING_SQL,
        ),
    )

    booking_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    resident_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    status: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(16))
    vehicle_model: Mapped[str] = mapped_column(String(64))
    owned_vehicle_id: Mapped[str | None] = mapped_column(String(32))
    vehicle_run_id: Mapped[str | None] = mapped_column(String(64))
    vehicle_model_id: Mapped[str | None] = mapped_column(String(32))
    model_revision_id: Mapped[str | None] = mapped_column(String(32))
    connector_id: Mapped[str | None] = mapped_column(String(8))
    arrival_time: Mapped[datetime | None] = mapped_column(UtcDateTime)
    deadline: Mapped[datetime] = mapped_column(UtcDateTime)
    planned_start: Mapped[datetime | None] = mapped_column(UtcDateTime)
    planned_end: Mapped[datetime | None] = mapped_column(UtcDateTime)
    schedule_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)
    payload: Mapped[dict] = mapped_column(JsonDoc)


class IdempotencyKeyRow(RunOwned, Base):
    """ADR-008 — chống tạo hai booking khi bấm "Xác nhận" hai lần. Giữ khoá của yêu cầu đã xử lý."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "booking_id", "resident_id"],
            ["bookings.run_id", "bookings.booking_id", "bookings.resident_id"],
            name="fk_idempotency_booking_scope",
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.run_id"), primary_key=True)

    resident_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class SchedulePlanRow(RunOwned, Base):
    """NFR "giữ lịch gần nhất" — payload = SchedulePlan. Giữ 200 phiên bản gần nhất."""

    __tablename__ = "schedule_plans"

    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.run_id"), primary_key=True)

    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    strategy: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    horizon_start: Mapped[datetime] = mapped_column(UtcDateTime)
    step_minutes: Mapped[int] = mapped_column(Integer)
    solve_time_s: Mapped[float | None] = mapped_column(Float)
    payload: Mapped[dict] = mapped_column(JsonDoc)


class ApprovalRow(RunOwned, Base):
    """FR13, AC4 — payload = Approval. Trạng thái phê duyệt phải được LƯU, không chỉ gửi thông báo."""

    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_status_expires", "run_id", "status", "expires_at"),
        Index("ix_approvals_requested_status", "run_id", "requested_from", "status"),
    )

    approval_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16))
    requested_from: Mapped[str] = mapped_column(String(32))
    command_id: Mapped[str] = mapped_column(String(32))
    booking_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    decided_by: Mapped[str | None] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JsonDoc)


class DecisionLogRow(RunOwned, Base):
    """FR14 — CHỈ THÊM. payload = DecisionLogEntry. `seq` là thứ tự ghi và con trỏ phân trang."""

    __tablename__ = "decision_log"
    __table_args__ = (
        Index("ix_decision_log_guard_seq", "run_id", "guard_passed", "seq"),
        Index("ix_decision_log_booking_seq", "run_id", "booking_id", "seq"),
    )

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_id: Mapped[str] = mapped_column(String(32), unique=True)
    timestamp: Mapped[datetime] = mapped_column(UtcDateTime)
    command_id: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(16))
    command_type: Mapped[str] = mapped_column(String(24))
    connector_id: Mapped[str] = mapped_column(String(8))
    booking_id: Mapped[str | None] = mapped_column(String(32))
    guard_passed: Mapped[bool | None] = mapped_column(Boolean)  # None = không có verdict
    executed: Mapped[bool] = mapped_column(Boolean)
    approval_id: Mapped[str | None] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JsonDoc)


class NotificationRow(RunOwned, Base):
    """FR15 — chuông của cư dân."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_resident_created", "run_id", "resident_id", "created_at"),)

    notification_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    resident_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    approval_id: Mapped[str | None] = mapped_column(String(32))
    proposal_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class StationEventRow(RunOwned, Base):
    """S5 "Sự kiện gần nhất" — payload = StationEvent. Giữ 7 ngày."""

    __tablename__ = "station_events"
    __table_args__ = (
        UniqueConstraint("run_id", "event_id", name="uq_station_events_run_event"),
        Index("ix_station_events_occurred", "run_id", "occurred_at"),
    )

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime)
    connector_id: Mapped[str | None] = mapped_column(String(8))
    booking_id: Mapped[str | None] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JsonDoc)


class LoadPointRow(RunOwned, Base):
    """S5 biểu đồ tải (FR16) — một điểm mỗi bước. Giữ 7 ngày (API cho xem tối đa 168 giờ)."""

    __tablename__ = "load_points"

    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.run_id"), primary_key=True)

    ts: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    total_power_kw: Mapped[float] = mapped_column(Float)
    power_limit_kw: Mapped[float] = mapped_column(Float)


class DecisionTraceRow(RunOwned, Base):
    """Backend trace summary and optional versioned evidence; legacy summary rows have no full payload."""

    __tablename__ = "decision_traces"
    __table_args__ = (
        UniqueConstraint("run_id", "correlation_id", name="uq_traces_run_correlation"),
        Index("ix_decision_traces_decided", "run_id", "decided_at"),
    )

    correlation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    decided_at: Mapped[datetime] = mapped_column(UtcDateTime)
    policy_id: Mapped[str] = mapped_column(String(16))
    schedule_version: Mapped[int] = mapped_column(Integer)
    budget_deviation_kw_max: Mapped[float] = mapped_column(Float)
    hard_violations: Mapped[int] = mapped_column(Integer)
    closed: Mapped[bool] = mapped_column(Boolean)
    payload: Mapped[dict] = mapped_column(JsonDoc)
    full_payload: Mapped[dict | None] = mapped_column(JsonDoc, nullable=True)


class DecisionTraceBookingRow(RunOwned, Base):
    """Lookup by booking ID and time without indexing the full JSON document."""

    __tablename__ = "decision_trace_bookings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "correlation_id"],
            ["decision_traces.run_id", "decision_traces.correlation_id"],
            name="fk_trace_link_scope",
            ondelete="CASCADE",
        ),
        Index("ix_decision_trace_bookings_window", "run_id", "booking_id", "decided_at"),
    )

    booking_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    correlation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    decided_at: Mapped[datetime] = mapped_column(UtcDateTime)


class NegotiationProposalRow(RunOwned, Base):
    """AI-1 Gate G2 — durable negotiation proposal lifecycle & C10 active uniqueness."""

    __tablename__ = "negotiation_proposals"
    __table_args__ = (
        UniqueConstraint("run_id", "proposal_id", "booking_id", "owner_id", name="uq_proposals_run_subject"),
        ForeignKeyConstraint(
            ["run_id", "booking_id", "owner_id"],
            ["bookings.run_id", "bookings.booking_id", "bookings.resident_id"],
            name="fk_proposal_booking_scope",
        ),
        Index("ix_negotiation_proposals_owner_status", "run_id", "owner_id", "status"),
        Index("ix_negotiation_proposals_booking_created", "run_id", "booking_id", "created_at"),
        Index("ix_negotiation_proposals_status_expires", "run_id", "status", "expires_at"),
        Index(
            "uq_negotiation_proposals_one_active_per_booking",
            "run_id",
            "booking_id",
            unique=True,
            postgresql_where=_ACTIVE_PROPOSAL_SQL,
        ),
    )

    proposal_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    station_id: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[str] = mapped_column(String(32))
    owner_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24))
    applied: Mapped[bool] = mapped_column(Boolean)
    recovery_required: Mapped[bool] = mapped_column(Boolean)
    snapshot_id: Mapped[str] = mapped_column(String(48))
    snapshot_digest: Mapped[str] = mapped_column(String(64))
    state_version: Mapped[int] = mapped_column(Integer)
    booking_version: Mapped[int] = mapped_column(Integer)
    chosen_option_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    chosen_patch_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shortfall_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    supersedes_proposal_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    payload: Mapped[dict] = mapped_column(JsonDoc)


class NegotiationConsentRow(RunOwned, Base):
    """AI-1 Gate G2 — explicit resident consent decision & idempotency enforcement."""

    __tablename__ = "negotiation_consents"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "consent_id", "proposal_id", "booking_id", "resident_id", name="uq_consents_run_subject"
        ),
        ForeignKeyConstraint(
            ["run_id", "proposal_id", "booking_id", "resident_id"],
            [
                "negotiation_proposals.run_id",
                "negotiation_proposals.proposal_id",
                "negotiation_proposals.booking_id",
                "negotiation_proposals.owner_id",
            ],
            name="fk_consent_proposal_scope",
        ),
        ForeignKeyConstraint(
            ["run_id", "booking_id", "resident_id"],
            ["bookings.run_id", "bookings.booking_id", "bookings.resident_id"],
            name="fk_consent_booking_scope",
        ),
        Index("ix_negotiation_consents_proposal", "run_id", "proposal_id", "recorded_at"),
        Index("ix_negotiation_consents_booking", "run_id", "booking_id", "recorded_at"),
        Index(
            "uq_negotiation_consents_resident_idempotency",
            "run_id",
            "resident_id",
            "idempotency_key",
            unique=True,
            postgresql_where=_HAS_IDEMPOTENCY_KEY_SQL,
        ),
    )

    consent_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(String(48))
    proposal_version: Mapped[int] = mapped_column(Integer)
    option_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    patch_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    station_id: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[str] = mapped_column(String(32))
    resident_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    decision: Mapped[str] = mapped_column(String(16))
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    payload: Mapped[dict] = mapped_column(JsonDoc)


class VehicleRevisionRow(RunOwned, Base):
    """AI-1 Gate G2 — durable audit log of commitment revisions applied to bookings."""

    __tablename__ = "vehicle_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "consent_id", "proposal_id", "booking_id", "resident_id"],
            [
                "negotiation_consents.run_id",
                "negotiation_consents.consent_id",
                "negotiation_consents.proposal_id",
                "negotiation_consents.booking_id",
                "negotiation_consents.resident_id",
            ],
            name="fk_revision_consent_scope",
        ),
        Index("ix_vehicle_revisions_booking_applied", "run_id", "booking_id", "applied_at"),
        Index("ix_vehicle_revisions_proposal", "run_id", "proposal_id"),
    )

    revision_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(String(48))
    consent_id: Mapped[str] = mapped_column(String(48))
    station_id: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[str] = mapped_column(String(32))
    resident_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    option_id: Mapped[str] = mapped_column(String(48))
    patch_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    applied_at: Mapped[datetime] = mapped_column(UtcDateTime)
    payload: Mapped[dict] = mapped_column(JsonDoc)


class RunRow(Base):
    """Durable run identity and owner fence."""

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("status IN ('created','active','completed','stopped','failed')", name="status"),
        CheckConstraint("single_use_slot = 1", name="single_use_slot"),
        Index(
            "uq_runs_current_owner",
            "single_use_slot",
            unique=True,
            postgresql_where=text("status IN ('created','active')"),
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    single_use_slot: Mapped[int] = mapped_column(Integer)
    owner_fence: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    finish_reason: Mapped[str | None] = mapped_column(String(64))
    run_inputs: Mapped[dict | None] = mapped_column(JsonDoc)
    catalog_digest: Mapped[str | None] = mapped_column(String(64))
    vehicle_catalog_manifest: Mapped[list | None] = mapped_column(JsonDoc)
    tariff_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("tariff_versions.version_id", name="fk_runs_tariff_version")
    )
    tariff_digest: Mapped[str | None] = mapped_column(String(64))
    tariff_manifest: Mapped[dict | None] = mapped_column(JsonDoc)


class VehicleModelRow(Base):
    __tablename__ = "vehicle_models"
    __table_args__ = (
        CheckConstraint("model_code ~ '^[A-Z][A-Z0-9]*_[A-Z0-9]+_P[0-9]{3}$'", name="canonical_code"),
        CheckConstraint("visual_asset_key IN ('VF3','VF8','VF9')", name="visual_asset"),
        CheckConstraint("status IN ('active','retired')", name="lifecycle"),
    )

    model_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    model_code: Mapped[str] = mapped_column(String(64), unique=True)
    manufacturer: Mapped[str] = mapped_column(String(32))
    commercial_model: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(128))
    model_year: Mapped[int | None] = mapped_column(Integer)
    variant: Mapped[str | None] = mapped_column(String(128))
    visual_asset_key: Mapped[str] = mapped_column(String(16))
    legacy_code: Mapped[str | None] = mapped_column(String(64), unique=True)
    legacy_label: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class VehicleModelRevisionRow(Base):
    __tablename__ = "vehicle_model_revisions"
    __table_args__ = (
        UniqueConstraint("model_id", "revision_no", name="uq_vehicle_model_revision_number"),
        UniqueConstraint("model_id", "model_revision_id", name="uq_vehicle_model_revision_identity"),
        Index(
            "uq_vehicle_model_published_revision",
            "model_id",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
        CheckConstraint("revision_no > 0", name="positive_revision"),
        CheckConstraint(
            "usable_capacity_kwh > 0 AND usable_capacity_kwh < 'Infinity'::float8 AND "
            "max_ac_power_kw > 0 AND max_ac_power_kw < 'Infinity'::float8 AND "
            "(max_dc_kw IS NULL OR (max_dc_kw > 0 AND max_dc_kw < 'Infinity'::float8)) AND "
            "(charging_efficiency IS NULL OR (charging_efficiency > 0 AND charging_efficiency <= 1))",
            name="finite_specs",
        ),
        CheckConstraint(
            "(max_dc_kw IS NULL AND curve_id IS NULL AND curve_version IS NULL) OR "
            "(max_dc_kw IS NOT NULL AND curve_id IS NOT NULL AND curve_version IS NOT NULL)",
            name="dc_curve",
        ),
        CheckConstraint(
            "(status = 'draft' AND published_at IS NULL) OR "
            "(status IN ('published','retired') AND published_at IS NOT NULL)",
            name="lifecycle",
        ),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash"),
    )
    model_revision_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(32), ForeignKey("vehicle_models.model_id"))
    revision_no: Mapped[int] = mapped_column(Integer)
    usable_capacity_kwh: Mapped[float] = mapped_column(Float)
    max_ac_power_kw: Mapped[float] = mapped_column(Float)
    max_dc_kw: Mapped[float | None] = mapped_column(Float)
    charging_efficiency: Mapped[float | None] = mapped_column(Float)
    curve_id: Mapped[str | None] = mapped_column(String(64))
    curve_version: Mapped[str | None] = mapped_column(String(32))
    field_provenance: Mapped[dict] = mapped_column(JsonDoc)
    source: Mapped[str] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class RunVehicleRevisionRow(Base):
    __tablename__ = "run_vehicle_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["model_id", "model_revision_id"],
            ["vehicle_model_revisions.model_id", "vehicle_model_revisions.model_revision_id"],
            name="fk_run_vehicle_model_revision",
        ),
        UniqueConstraint("run_id", "model_id", "model_revision_id", name="uq_run_vehicle_revision_pin"),
        Index("ix_run_vehicle_revision_model_revision", "model_id", "model_revision_id"),
    )
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.run_id"), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    model_revision_id: Mapped[str] = mapped_column(String(32))
    selected_at: Mapped[datetime] = mapped_column(UtcDateTime)


class TariffVersionRow(Base):
    __tablename__ = "tariff_versions"
    __table_args__ = (
        UniqueConstraint("tariff_key", "version", name="uq_tariff_version"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="effective_interval"),
        CheckConstraint("status IN ('draft','published')", name="lifecycle"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash"),
        Index("ix_tariff_versions_selection", "tariff_key", "timezone", "voltage_category", "effective_from"),
    )
    version_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tariff_key: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    timezone: Mapped[str] = mapped_column(String(64))
    voltage_category: Mapped[str] = mapped_column(String(32))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    definition: Mapped[dict] = mapped_column(JsonDoc)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))


class TariffPeriodRow(Base):
    __tablename__ = "tariff_periods"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 1 AND 7", name="weekday"),
        CheckConstraint("start_minute >= 0 AND end_minute <= 1440 AND start_minute < end_minute", name="minutes"),
        CheckConstraint("name IN ('off_peak','normal','peak')", name="band"),
        CheckConstraint("price_per_kwh > 0 AND price_per_kwh < 'Infinity'::numeric", name="price"),
        Index("ix_tariff_periods_end", "version_id", "weekday", "end_minute"),
    )
    version_id: Mapped[str] = mapped_column(ForeignKey("tariff_versions.version_id"), primary_key=True)
    weekday: Mapped[int] = mapped_column(Integer, primary_key=True)
    start_minute: Mapped[int] = mapped_column(Integer, primary_key=True)
    end_minute: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(16))
    price_per_kwh: Mapped[Decimal] = mapped_column(Numeric)
