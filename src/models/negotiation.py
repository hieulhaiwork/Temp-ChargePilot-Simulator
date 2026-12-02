"""Typed contracts for advisory negotiation in the station simulator."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from src.models.copilot import MAX_COUNTERFACTUAL_HORIZON_MINUTES
from src.models.what_if import PatchDatetime, ReviseVehicle

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Soc = Annotated[float, Field(gt=0, le=100)]
PreferenceSoc = Annotated[float, Field(strict=True, ge=10, le=100)]


class NegotiationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class NegotiationConfig(NegotiationModel):
    horizon_limit_minutes: int = Field(strict=True, ge=1, le=MAX_COUNTERFACTUAL_HORIZON_MINUTES)
    deadline_steps_minutes: tuple[Annotated[int, Field(strict=True, gt=0, le=1440)], ...] = Field(
        min_length=1, max_length=8
    )
    target_steps_pp: tuple[Annotated[float, Field(strict=True, gt=0, lt=100)], ...] = Field(min_length=1, max_length=8)
    timeout_s: float = Field(gt=0, le=600)
    proposal_ttl_minutes: int = Field(strict=True, gt=0)
    cooldown_minutes: int = Field(strict=True, gt=0)
    deterioration_kwh: float = Field(gt=0)
    max_queued_jobs: int = Field(default=8, strict=True, ge=1, le=64)
    max_retained_jobs: int = Field(default=64, strict=True, ge=2, le=512)
    apply_lock_retry_attempts: int = Field(default=2, strict=True, ge=1, le=5)
    auto_trigger_enabled: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _ordered_steps(self) -> "NegotiationConfig":
        for steps in (self.deadline_steps_minutes, self.target_steps_pp):
            if tuple(sorted(set(steps))) != steps:
                raise ValueError("Concession steps must be distinct and increasing")
        if self.max_queued_jobs >= self.max_retained_jobs:
            raise ValueError("max_queued_jobs must be strictly less than max_retained_jobs")
        return self


class ScanOutcome(StrEnum):
    NO_CONFLICT = "no_conflict"
    CONFIRMED = "confirmed"
    INSUFFICIENT_HORIZON_EVIDENCE = "insufficient_horizon_evidence"
    DEFERRED_SAFETY = "deferred_safety"
    DEFERRED_BUSY = "deferred_busy"
    DEFERRED_COOLDOWN = "deferred_cooldown"
    DEFERRED_STALE = "deferred_stale"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class SlaStatus(StrEnum):
    MET = "met"
    MISSED = "missed"
    NO_SHOW = "no_show"
    UNOBSERVED = "unobserved"


class SlaEvidence(StrEnum):
    DEADLINE_SAMPLE = "deadline_sample"
    TERMINAL_SESSION = "terminal_session"
    UNCHANGED_ACROSS_DEADLINE = "unchanged_across_deadline"
    HISTORICAL_UNAVAILABLE = "historical_unavailable"
    OUTSIDE_HORIZON = "outside_horizon"
    SAMPLE_UNAVAILABLE = "sample_unavailable"


class Commitment(NegotiationModel):
    target_soc_pct: Soc
    deadline: AwareDatetime


class DeadlineOutcome(Commitment):
    status: SlaStatus
    evidence: SlaEvidence
    soc_at_deadline_pct: float | None = Field(default=None, ge=0, le=100)
    shortfall_kwh: float | None = Field(default=None, ge=0)
    crossing_at: AwareDatetime | None = None


class VehicleDualSla(NegotiationModel):
    booking_id: str
    original: DeadlineOutcome
    effective: DeadlineOutcome


class SlaTotals(NegotiationModel):
    denominator: int = Field(ge=0)
    met: int = Field(ge=0)
    unknown: int = Field(ge=0)
    no_show: int = Field(ge=0)
    observed_shortfall_kwh: float = Field(ge=0)


class CohortDualSla(NegotiationModel):
    original: SlaTotals
    effective: SlaTotals


class PairedProvenance(NegotiationModel):
    snapshot_id: str
    snapshot_digest: Sha256
    state_version: int = Field(ge=0)
    booking_version: int = Field(ge=0)
    experiment_fingerprint: Sha256
    policy_id: str
    policy_version: str
    manifest_sha256: Sha256
    as_of: AwareDatetime
    horizon_end: AwareDatetime
    horizon_minutes: int = Field(gt=0, le=MAX_COUNTERFACTUAL_HORIZON_MINUTES)
    cohort_size: int = Field(ge=0)


class ConflictEvidence(StrEnum):
    GRID_LIMIT = "possible_grid_limit"
    CABINET_LIMIT = "possible_cabinet_limit"
    COMPATIBLE_CONNECTOR_FAULT = "compatible_connector_fault"
    WAIT_FOR_CONNECTOR = "wait_for_connector"
    UNKNOWN_CAUSE = "cause_unconfirmed"


class DetectedConflict(NegotiationModel):
    station_id: str
    booking_id: str
    owner_id: str
    zone: Literal["AC", "DC"]
    original: DeadlineOutcome
    effective: DeadlineOutcome
    stage: Literal["baseline_forecast"] = "baseline_forecast"
    evidence: tuple[ConflictEvidence, ...]
    compatible_connector_count: int = Field(ge=0)
    compatible_cabinet_count: int = Field(ge=0)
    provenance: PairedProvenance


class CandidateRejection(StrEnum):
    PROVENANCE_MISMATCH = "provenance_mismatch"
    INSUFFICIENT_EVIDENCE = "insufficient_horizon_evidence"
    INVALID_PATCH = "invalid_patch"
    OPTIMISTIC_ENERGY_BOUND = "rejected_by_optimistic_energy_bound"
    HARD_SAFETY = "hard_safety"
    CONDITIONAL_DISPATCH = "conditional_dispatch"
    SUBJECT_ALREADY_MET = "subject_already_met"
    SUBJECT_MISS = "subject_miss"
    PEER_REGRESSION = "peer_regression"


class CandidateSearchOutcome(StrEnum):
    FEASIBLE_FOUND = "feasible_found"
    NO_FEASIBLE_CANDIDATE_FOUND_WITHIN_BUDGET = "no_feasible_candidate_found_within_budget"
    INSUFFICIENT_HORIZON_EVIDENCE = "insufficient_horizon_evidence"
    REJECTED_BY_OPTIMISTIC_ENERGY_BOUND = "rejected_by_optimistic_energy_bound"


class ConcessionKind(StrEnum):
    DEADLINE = "deadline"
    SOC = "soc"
    COMBINED = "combined"


class OptionSource(StrEnum):
    INITIAL = "initial_stratified"
    COUNTER_OFFER = "resident_counter_offer"


class OptionAssumption(StrEnum):
    KNOWN_STATION_EVENTS = "known_station_events"
    NO_HARMFUL_SLA_REGRESSION_IN_SCENARIO = "no_harmful_sla_regression_in_scenario"


class StationDelta(NegotiationModel):
    horizon_battery_kwh: float
    horizon_output_kwh: float
    horizon_grid_input_kwh: float
    original_deadline_shortfall_kwh: float | None
    effective_deadline_shortfall_kwh: float | None
    cost_vnd: float | None


class ConcessionOption(NegotiationModel):
    option_id: str
    source: OptionSource
    kind: ConcessionKind
    patch: ReviseVehicle
    patch_sha256: Sha256
    original: Commitment
    current: Commitment
    revised: DeadlineOutcome
    deadline_extension_minutes: float = Field(ge=0)
    target_reduction_pp: float = Field(ge=0)
    projected_battery_kwh: float = Field(ge=0)
    peer_count_verified: int = Field(ge=0)
    peer_regression_count: Literal[0] = 0
    max_peer_shortfall_increase_kwh: float = Field(ge=0)
    station_delta: StationDelta
    provenance: PairedProvenance
    invalidated: bool = False
    assumptions: tuple[OptionAssumption, ...] = tuple(OptionAssumption)


class CandidateEvaluation(NegotiationModel):
    option: ConcessionOption | None = None
    rejection: CandidateRejection | None = None
    simulated: bool = False

    @model_validator(mode="after")
    def _has_exactly_one_result(self) -> "CandidateEvaluation":
        if (self.option is None) == (self.rejection is None) or (self.option is not None and not self.simulated):
            raise ValueError("A candidate must be rejected or have a verified option")
        return self


class CandidateDiagnostic(NegotiationModel):
    kind: ConcessionKind
    patch: ReviseVehicle
    rejection: CandidateRejection
    simulated: bool


class ProposalStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    APPLIED = "applied"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"
    APPLY_FAILED = "apply_failed"


class ProposalRecord(NegotiationModel):
    proposal_id: str
    version: int = Field(default=1, ge=1)
    created_at: AwareDatetime
    expires_at: AwareDatetime
    status: ProposalStatus = ProposalStatus.PROPOSED
    conflict: DetectedConflict
    options: tuple[ConcessionOption, ...] = ()
    chosen_option_id: str | None = None
    search_outcome: CandidateSearchOutcome
    diagnostics: tuple[CandidateDiagnostic, ...] = ()
    latency_ms: float = Field(ge=0)
    supersedes_proposal_id: str | None = None
    updated_at: AwareDatetime | None = None
    decided_at: AwareDatetime | None = None
    decided_by: str | None = None
    applied_at: AwareDatetime | None = None
    chosen_patch_sha256: Sha256 | None = None
    approval_idempotency_key: str | None = None
    reverification_provenance: PairedProvenance | None = None
    apply_failure_reason: str | None = None
    recovery_required: bool = False
    superseded_by_proposal_id: str | None = None
    status_reason: str | None = None
    subject_fingerprint: Sha256 | None = None

    @model_validator(mode="after")
    def _validate_lifecycle_invariants(self) -> "ProposalRecord":
        if self.expires_at <= self.created_at:
            raise ValueError("Proposal expires_at must follow created_at")
        by_id: dict[str, ConcessionOption] = {}
        for option in self.options:
            if option.option_id in by_id:
                raise ValueError("Proposal options must have distinct option_id values")
            if option.patch.booking_id != self.conflict.booking_id:
                raise ValueError("Concession option patch must target the conflict booking")
            by_id[option.option_id] = option
        if self.chosen_option_id is not None:
            chosen = by_id.get(self.chosen_option_id)
            if chosen is None:
                raise ValueError("chosen_option_id must belong to proposal.options")
            if self.chosen_patch_sha256 is not None and self.chosen_patch_sha256 != chosen.patch_sha256:
                raise ValueError("chosen_patch_sha256 must match chosen option patch_sha256")
        if self.status in (ProposalStatus.APPROVED, ProposalStatus.APPLIED):
            if self.chosen_option_id is None:
                raise ValueError("APPROVED and APPLIED proposals require chosen_option_id")
            chosen = by_id[self.chosen_option_id]
            if chosen.invalidated or chosen.revised.status != SlaStatus.MET:
                raise ValueError("Chosen option must be valid and satisfy revised SLA")
        if self.status == ProposalStatus.APPLIED:
            if self.applied_at is None or self.recovery_required:
                raise ValueError("APPLIED proposals require applied_at and recovery_required=False")
        if self.status == ProposalStatus.PROPOSED and (
            self.chosen_option_id is not None or self.applied_at is not None
        ):
            raise ValueError("PROPOSED proposals cannot have chosen_option_id or applied_at")
        return self

    @property
    def applied(self) -> bool:
        return self.status == ProposalStatus.APPLIED and not self.recovery_required


class ResidentOption(NegotiationModel):
    option_id: str
    patch_sha256: Sha256
    kind: ConcessionKind
    target_soc_pct: Soc
    deadline: AwareDatetime
    deadline_extension_minutes: float = Field(ge=0)
    target_reduction_pp: float = Field(ge=0)
    predicted_soc_pct: float = Field(ge=0, le=100)
    predicted_crossing_at: AwareDatetime | None


class ResidentProposal(NegotiationModel):
    proposal_id: str
    version: int
    status: ProposalStatus
    expires_at: AwareDatetime
    original: Commitment
    current: Commitment
    current_predicted_shortfall_kwh: float = Field(ge=0)
    options: tuple[ResidentOption, ...]
    explanation: str
    booking_id: str | None = None
    chosen_option_id: str | None = None
    applied: bool = False
    server_now: AwareDatetime | None = None


class OperatorProposal(NegotiationModel):
    proposal_id: str
    version: int
    status: ProposalStatus
    station_id: str
    booking_id: str
    expires_at: AwareDatetime
    original: DeadlineOutcome
    effective: DeadlineOutcome
    evidence: tuple[ConflictEvidence, ...]
    search_outcome: CandidateSearchOutcome
    available_option_count: int = Field(ge=0)


class CounterOfferIntent(StrEnum):
    COUNTER_OFFER = "counter_offer"
    ASK_CLARIFICATION = "ask_clarification"
    APPROVE_EXISTING_OPTION = "approve_existing_option"
    REJECT_ALL = "reject_all"
    AMBIGUOUS = "ambiguous"


class ResidentCounterOffer(NegotiationModel):
    intent: CounterOfferIntent
    referenced_option_id: str | None = None
    latest_deadline: PatchDatetime | None = None
    desired_target_soc_pct: PreferenceSoc | None = None
    minimum_target_soc_pct: PreferenceSoc | None = None
    allow_deadline_extension: bool | None = Field(default=None, strict=True)
    allow_target_soc_reduction: bool | None = Field(default=None, strict=True)
    requires_clarification: bool = False
    question: str | None = None


class ConflictScanResult(NegotiationModel):
    outcome: ScanOutcome
    conflict: DetectedConflict | None = None
    proposal: ProposalRecord | None = None
    baseline_sla: CohortDualSla | None = None
    required_horizon_minutes: int | None = Field(default=None, ge=1)
    observed_horizon_minutes: int | None = Field(default=None, ge=1)
    baseline_rollouts: int = Field(default=0, ge=0, le=1)
    candidate_rollouts: int = Field(default=0, ge=0, le=3)
    skip_reason: str | None = None
    latency_ms: float = Field(ge=0)


class NegotiationConsentRecord(NegotiationModel):
    consent_id: str
    proposal_id: str
    proposal_version: int = Field(ge=1)
    option_id: str | None = None
    patch_sha256: Sha256 | None = None
    station_id: str
    booking_id: str
    resident_id: str
    decision: Literal["approve", "reject"]
    idempotency_key: str | None = None
    request_fingerprint: Sha256
    recorded_at: AwareDatetime
    note: str | None = None

    @model_validator(mode="after")
    def _validate_decision_fields(self) -> "NegotiationConsentRecord":
        if self.decision == "approve" and (self.option_id is None or self.patch_sha256 is None):
            raise ValueError("Approval consent requires option_id and patch_sha256")
        return self


class VehicleRevisionRecord(NegotiationModel):
    revision_id: str
    proposal_id: str
    proposal_version: int = Field(ge=1)
    option_id: str
    patch_sha256: Sha256
    consent_id: str
    station_id: str
    booking_id: str
    resident_id: str
    original: Commitment
    previous: Commitment
    revised: Commitment
    pre_booking_version: int = Field(ge=0)
    post_booking_version: int = Field(ge=0)
    reverification_provenance: PairedProvenance
    applied_at: AwareDatetime
    status: Literal["applied", "rolled_back", "recovery_pending"] = "applied"


class NegotiationApprovalRequest(NegotiationModel):
    proposal_version: int = Field(strict=True, ge=1)
    option_id: str = Field(min_length=1, max_length=64)
    patch_sha256: Sha256
    confirm: Literal[True]
    note: str | None = Field(default=None, max_length=500)


class NegotiationRejectRequest(NegotiationModel):
    proposal_version: int = Field(strict=True, ge=1)
    note: str | None = Field(default=None, max_length=500)


class NegotiationDecisionOutcome(StrEnum):
    APPLIED = "applied"
    REJECTED = "rejected"
    IDEMPOTENT_REPLAY = "idempotent_replay"


class ResidentProposalActionResult(NegotiationModel):
    outcome: NegotiationDecisionOutcome
    proposal: ResidentProposal
    applied: bool
    booking_id: str
    effective_commitment: Commitment
    original_commitment: Commitment
    current_booking_commitment: Commitment | None = None
    superseded_by_later_revision: bool = False
    replayed: bool = False
    detail: str


class CounterOfferStatus(StrEnum):
    OPTION_VERIFIED = "option_verified"
    OPTION_SELECTED = "option_selected"
    CLARIFICATION_NEEDED = "clarification_needed"
    REJECT_REQUESTED = "reject_requested"
    INFEASIBLE = "infeasible"
    LLM_FALLBACK = "llm_fallback"
    REFUSED = "refused"


class NegotiationCounterOfferRequest(NegotiationModel):
    proposal_version: int = Field(strict=True, ge=1)
    message: str | None = Field(default=None, min_length=1, max_length=1000)
    structured: ResidentCounterOffer | None = None

    @model_validator(mode="after")
    def _exactly_one_input(self) -> "NegotiationCounterOfferRequest":
        has_message = self.message is not None and bool(self.message.strip())
        has_structured = self.structured is not None
        if has_message == has_structured:
            raise ValueError("Provide exactly one of non-empty message or structured counter-offer")
        return self


class ResidentCounterOfferResult(NegotiationModel):
    status: CounterOfferStatus
    proposal: ResidentProposal
    parsed: ResidentCounterOffer
    recommended_option: ResidentOption | None = None
    invalidated_option_ids: tuple[str, ...] = ()
    rejection_reason: CandidateRejection | None = None
    explanation: str
    clarification_question: str | None = None
    applied: Literal[False] = False
    candidate_rollouts: int = Field(default=0, ge=0, le=1)


class NegotiationIntent(NegotiationModel):
    """Tool argument schema for resident advisory negotiation in LangGraph (never mutates/approves)."""

    kind: Literal["negotiation"] = "negotiation"
    action: Literal["inspect", "counter_offer"] = "inspect"
    proposal_id: str | None = Field(default=None, min_length=1, max_length=64)


class NegotiationReply(NegotiationModel):
    """Structured chat advisory payload for Gate C resident negotiation cards (never auto-applied)."""

    kind: Literal["negotiation"] = "negotiation"
    action: Literal["inspect", "counter_offer"]
    status: CounterOfferStatus | Literal["listed", "none_active", "not_found"]
    proposal: ResidentProposal | None = None
    proposals: tuple[ResidentProposal, ...] = ()
    counter_offer: ResidentCounterOfferResult | None = None
    summary: str
    applied: Literal[False] = False
