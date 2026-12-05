"""Hợp đồng mô phỏng & đánh giá: kịch bản, sự cố, trace, KPI, benchmark B0 / M2b / M3a / M3b có nguồn + version.

Vì sao tồn tại: màn S8 (F7) và báo cáo eval (AC7) phải dùng CÙNG định nghĩa KPI và
cùng định dạng kịch bản, nếu không số trên web và số trong báo cáo sẽ lệch nhau.
"""

from datetime import time
from enum import StrEnum
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from src.models.charging import StrategyName, resolve_policy_fields
from src.models.station import LoadPoint


class IncidentType(StrEnum):
    CONNECTOR_FAULT = "connector_fault"
    CONNECTOR_RESTORED = "connector_restored"
    POWER_LIMIT_CHANGE = "power_limit_change"


class Incident(BaseModel):
    """Sự cố bơm vào mô phỏng (US6, FR18, AC5) — dùng cả trong kịch bản lẫn API."""

    type: IncidentType
    connector_id: str | None = None
    new_power_limit_kw: float | None = Field(default=None, gt=0, le=5000.0)

    @model_validator(mode="after")
    def _check_payload(self) -> "Incident":
        if self.type == IncidentType.POWER_LIMIT_CHANGE and self.new_power_limit_kw is None:
            raise ValueError("power_limit_change cần new_power_limit_kw")
        if self.type != IncidentType.POWER_LIMIT_CHANGE and not self.connector_id:
            raise ValueError(f"{self.type} cần connector_id")
        return self


class ScheduledIncident(Incident):
    at_minute: int = Field(ge=0, description="Số phút kể từ đầu kịch bản")


class SessionSource(StrEnum):
    """Nguồn phiên sạc cho mô phỏng (PRD §8)."""

    SYNTHETIC = "synthetic"
    NORWAY_2024 = "norway_2024"  # khu dân cư, 35.377 phiên, 267 người dùng
    NORWAY_2021 = "norway_2021"  # chung cư, 6.878 phiên, 97 người dùng
    ACN = "acn"  # ACN-Data (Caltech), khớp ACN-Sim


class ScenarioPurpose(StrEnum):
    INTERACTIVE = "interactive"
    BATTLE = "battle"


class Scenario(BaseModel):
    """Một kịch bản mô phỏng, độc lập với cấu hình phần cứng."""

    scenario_id: str = Field(min_length=1)
    name: str
    description: str = ""
    start_time: time
    duration_hours: int = Field(gt=0, le=24 * 14)
    n_vehicles: int = Field(gt=0)
    power_limit_kw: float = Field(gt=0)
    session_source: SessionSource
    seed: int = 0
    incidents: list[ScheduledIncident] = Field(default_factory=list)

    @model_validator(mode="after")
    def _incidents_inside_horizon(self) -> "Scenario":
        limit = self.duration_hours * 60
        late = [i.at_minute for i in self.incidents if i.at_minute >= limit]
        if late:
            raise ValueError(f"Sự cố ngoài thời lượng kịch bản ({limit} phút): {late}")
        return self


class SessionOutcome(BaseModel):
    """Kết cục của một yêu cầu trong một lần mô phỏng — đầu vào tính KPI."""

    booking_id: str
    accepted: bool
    feasible: bool = Field(description="Có khả thi về vật lý không (loại khỏi mẫu số MT1 nếu không)")
    arrival_time: AwareDatetime
    plug_in_time: AwareDatetime | None = None
    deadline: AwareDatetime
    requested_kwh: float = Field(ge=0)
    delivered_kwh_by_deadline: float = Field(ge=0)


class SimulationTrace(BaseModel):
    """Toàn bộ dữ kiện một lần chạy cần để tính KPI (src/simulator/kpi.py)."""

    step_minutes: int = Field(gt=0)
    outcomes: list[SessionOutcome] = Field(default_factory=list)
    load_trace: list[LoadPoint] = Field(default_factory=list)
    replan_durations_s: list[float] = Field(default_factory=list)
    blocked_commands: int = Field(default=0, ge=0)


class KpiReport(BaseModel):
    """KPI theo PRD §2 (MT1–MT6) và AC7 — định nghĩa chi tiết ở src/simulator/kpi.py."""

    on_time_rate: float = Field(ge=0, le=1, description="MT1 — mục tiêu ≥ 0.95")
    wait_mean_minutes: float = Field(ge=0, description="MT2 — thấp hơn FCFS")
    wait_p90_minutes: float = Field(ge=0, description="MT2 — phân vị 90%")
    unmet_energy_kwh: float = Field(ge=0)
    delivered_energy_kwh: float = Field(
        ge=0, description="Tổng điện đã nạp — so chi phí/kWh ở mức phục vụ tương đương (MT3)"
    )
    service_rate: float = Field(ge=0, le=1)
    energy_cost_vnd: float = Field(ge=0, description="MT3")
    peak_load_kw: float = Field(ge=0)
    power_limit_violations: int = Field(
        ge=0,
        description="MT4 — mục tiêu 0. Số phút tổng công suất LẤY MẪU vượt giới hạn nguồn; vi phạm cứng vật lý của "
        "kernel đếm riêng ở SimulationRunResult.violations.applied_constraint_violation_count",
    )
    replan_p95_seconds: float | None = Field(default=None, ge=0, description="MT5 — mục tiêu ≤ 2 s")
    blocked_commands: int = Field(ge=0, description="MT6 — số lệnh bị Guard chặn")


class IncidentCounts(BaseModel):
    """Số sự cố của một lần chạy (Final Review 4.7): dự kiến = trong kịch bản, đã thực thi, bị bỏ qua."""

    planned: int = Field(ge=0, description="Số sự cố khai trong kịch bản")
    applied: int = Field(ge=0, description="Số sự cố đã bơm vào trạm")
    skipped: int = Field(ge=0, description="Số sự cố bị bỏ qua (không khớp topology) — strict thì phải 0")
    skipped_details: list[str] = Field(default_factory=list, description="`loại@phút' (đầu nối)` của sự cố bị bỏ qua")
    strict: bool = Field(default=False, description="True = chế độ nghiên cứu: sự cố không hợp lệ là lỗi")


class ResolvedComponent(BaseModel):
    """Một thành phần đã resolve của policy (registry): tên, version, implementation, tham số ĐẦY ĐỦ sau mặc định."""

    name: str
    version: str
    implementation: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class CatalogProvenance(BaseModel):
    """Detached vehicle catalog identity; independent of random run IDs."""

    source: Literal["postgresql-pinned", "canonical-seed", "historical"]
    manifest_sha256: str
    content_sha256: str
    revisions: list[dict[str, Any]]


class ResolvedExperiment(BaseModel):
    """Cấu hình thí nghiệm ĐÃ RESOLVE của một run (Final Acceptance §3.2) — đủ để tái lập và để so hai run.

    `fingerprint` = sha256 của JSON chuẩn hoá (khoá sắp xếp) mọi trường còn lại: cùng fingerprint ⇒ cùng policy, cùng
    thành phần + tham số, cùng DC model, cùng TimeConfig, cùng cấu hình trạm / biểu giá. Sinh bằng code
    (`src/services/experiment.py`), không chép tay.
    """

    schema_version: str = Field(default="1", description="Version của chính định dạng này (đổi cách băm ⇒ tăng)")
    policy_id: str
    policy_version: str
    components: dict[str, ResolvedComponent] = Field(
        description="dispatch.AC / dispatch.DC / optimizers.AC / optimizers.DC / coordinator / physical_guard"
    )
    dc_charging_model: ResolvedComponent
    parameters: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Tham số đã cung cấp (`planning.parameters` / tường minh); rỗng = mặc định"
    )
    time_config: dict[str, int | None] = Field(default_factory=dict, description="TimeConfig của trạm (P1)")
    station_config_sha256: str = Field(description="sha256 của StationConfig đã nạp (topology, giới hạn, optimizer)")
    tariff_sha256: str | None = Field(default=None, description="sha256 của biểu giá đã nạp")
    vehicle_catalog: CatalogProvenance | None = Field(default=None, exclude_if=lambda value: value is None)
    tariff_version: dict[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)
    fingerprint: str = Field(description="sha256 ổn định của toàn bộ cấu hình đã resolve ở trên")


class ViolationCounts(BaseModel):
    """Hai loại "vượt giới hạn" tách riêng (Final Acceptance §3.5) — tên rõ, không cộng lẫn.

    - `sampled_power_over_limit_minutes`: số phút mà tổng công suất LẤY MẪU cuối phút (đầu ra / η) > giới hạn nguồn
      của phút đó (= KPI `power_limit_violations`, MT4, giữ nguyên định nghĩa). Chỉ nhìn tổng lưới;
    - `applied_constraint_violation_count`: số bước vật lý mà Physical Guard của KERNEL phát hiện vi phạm trần cứng
      (cổng / tủ / vùng / lưới / acceptance) SAU khi áp — vi phạm vật lý thực tế
      (`StationKernel.applied_constraint_violation_count`);
    - `rejected_allocation_count`: đề xuất bị Physical Guard từ chối TRƯỚC khi áp (không phải vi phạm).
    """

    sampled_power_over_limit_minutes: int = Field(ge=0, description="= kpis.power_limit_violations (MT4)")
    applied_constraint_violation_count: int = Field(ge=0, description="Vi phạm trần cứng sau khi áp (kernel)")
    rejected_allocation_count: int = Field(default=0, ge=0, description="Đề xuất bị Physical Guard từ chối trước áp")


class RunInputs(BaseModel):
    """Danh tính kịch bản và workload của lần chạy, bổ sung cho ResolvedExperiment."""

    station_id: str
    station_profile_id: str | None = None
    scenario_purpose: ScenarioPurpose | None = None
    scenario_sha256: str
    workload_sha256: str
    physical_workload_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    catalog_run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    seed: int


class SimulationRunResult(BaseModel):
    run_id: str
    scenario_id: str
    strategy: StrategyName | None = Field(
        default=None, description="Policy enum cũ; None khi chạy policy đăng ký mới — xem policy_id"
    )
    policy_id: str | None = Field(default=None, description="Id policy trong registry; luôn có sau khi validate")
    policy_version: str | None = Field(default=None, description="Version policy trong registry")
    kpis: KpiReport
    started_at: AwareDatetime
    finished_at: AwareDatetime
    notes: str = ""
    inputs: RunInputs | None = Field(default=None, description="Inputs used for this run, when recorded")
    incidents: IncidentCounts | None = Field(default=None, description="Số sự cố dự kiến / thực thi / bỏ qua")
    experiment: ResolvedExperiment | None = Field(
        default=None, description="Cấu hình thí nghiệm đã resolve + fingerprint (Final Acceptance §3.2)"
    )
    violations: ViolationCounts | None = Field(
        default=None, description="Vượt giới hạn lấy mẫu (MT4) tách khỏi vi phạm cứng vật lý của kernel (§3.5)"
    )

    @model_validator(mode="after")
    def _policy_identity(self) -> "SimulationRunResult":
        self.strategy, self.policy_id = resolve_policy_fields(self.strategy, self.policy_id)
        if self.policy_id is None:
            raise ValueError("SimulationRunResult cần strategy hoặc policy_id")
        return self


class PolicyInfo(BaseModel):
    """Một policy hợp lệ của Planning Core — đọc từ registry (`src/optimizer/registry.py`), không chép tay."""

    policy_id: str
    version: str
    dispatch_ac: str | None = Field(default=None, description="AC dispatch của registry (PolicySpec.dispatch_ac)")
    dispatch_dc: str
    optimizer_ac: str
    optimizer_dc: str
    coordinator: str
    description: str = ""
    frozen: bool = Field(description="B0 / M2b / M3a / M3b đóng băng để tái lập số MVP-2/3")
    primary: bool = Field(default=False, description="Policy đã chọn cho Primary Runtime")
    legacy_strategy: StrategyName | None = Field(
        default=None, description="Giá trị enum StrategyName tương ứng (nếu có) — client cũ gửi giá trị này"
    )
    display_name: str | None = Field(
        default=None, description="Product Polish: tên hiển thị cho người dùng; policy_id vẫn là định danh nội bộ"
    )


class BenchmarkSourceKind(StrEnum):
    VERSIONED_BASELINE = "versioned_baseline"  # số đã đo, lưu có version ở eval/evidence/*-baseline/ (manifest.json)
    GENERATED = "generated"  # vừa sinh bằng eval/run_benchmark.py — chưa phải baseline chính thức


class BenchmarkSource(BaseModel):
    """Nguồn + điều kiện đo của bảng benchmark (Phase 4 quyết định 8): không so hai bảng khác điều kiện."""

    kind: BenchmarkSourceKind
    baseline_id: str | None = None
    version: str | None = None
    status: str | None = Field(default=None, description="provisional = baseline tạm; final = baseline nghiệm thu")
    code_commit: str | None = None
    path: str | None = Field(default=None, description="Đường dẫn trong repo của dữ liệu")
    station_id: str | None = None
    station_profile_id: str | None = None
    station_config_sha256: str | None = None
    scenario_purpose: ScenarioPurpose | None = None
    scenarios: list[str] = Field(default_factory=list)
    policies: list[str] = Field(default_factory=list)
    seeds: list[int] = Field(default_factory=list)
    time_config: dict[str, int | None] = Field(default_factory=dict, description="TimeConfig của trạm khi đo (P1)")
    libraries: dict[str, str] = Field(default_factory=dict)
    note: str = ""
    experiments: dict[str, ResolvedExperiment] = Field(
        default_factory=dict,
        description="policy_id → cấu hình thí nghiệm đã resolve (Final Acceptance §3.3); rỗng ở baseline cũ",
    )


class BenchmarkReport(BaseModel):
    """Bảng B0 / M2b / M3a / M3b cùng tập phiên, cùng biểu giá (PRD §8, AC7). `source` ghi nguồn + version."""

    generated_at: AwareDatetime
    runs: list[SimulationRunResult]
    notes: list[str] = Field(default_factory=list)
    source: BenchmarkSource | None = Field(default=None, description="Nguồn và version của bảng (Phase 4)")
