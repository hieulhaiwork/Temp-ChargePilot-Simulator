# Hợp đồng dữ liệu F03

## 1. Kiểu C-03

Các model là immutable (`frozen=True`, `extra="forbid"`) và dùng `PolicySnapshotRef`, `Verdict`,
`VerdictKind`, `ReasonCode`, `ClockDomain` từ `src.models.ardm_contracts`.

```python
class CertificateType(StrEnum):
    ON_TIME_RELAXATION = "ON_TIME_RELAXATION"
    VEHICLE_ALONE = "VEHICLE_ALONE"
    CONNECTOR_SCREEN = "CONNECTOR_SCREEN"
    POLICY_RULE = "POLICY_RULE"

class InfeasibilityCertificate(BaseModel):
    type: CertificateType
    payload: dict                 # canonical, versioned inputs/results
    verifier: str                 # independent implementation identity
    verified: bool                # must be True before PHYSICAL INFEASIBLE
    digest: str                   # sha256 canonical payload

class RobustWitness(BaseModel):
    witness_id: str
    state_version: int
    committed_watermark: int
    assignments: tuple[tuple[str, str], ...]
    schedule_digest: str
    port_ready_verified: bool
    all_commitments_verified: bool

class FeasibilityVerdict(BaseModel):
    schema_version: str
    verdict: Verdict
    kind: VerdictKind | None
    reason_codes: tuple[ReasonCode, ...]
    affected_commitments: tuple[str, ...]
    certificate: InfeasibilityCertificate | None
    robust_witness: RobustWitness | None
    evaluated_against_state_version: int
    committed_watermark: int
    budget_ms: int
    budget_ms_used: int
    latency_span_id: str

class AdmissionVerdict(FeasibilityVerdict):
    alternatives: tuple[Alternative, ...]
    policy_snapshot_ref: PolicySnapshotRef
```

Validator bắt buộc:

1. `reason_codes == ()` khi và chỉ khi `verdict == FEASIBLE`.
2. `kind` chỉ có và bắt buộc có khi INFEASIBLE.
3. FEASIBLE cần `robust_witness`, witness phải có cả hai cờ verified, và không có certificate.
4. INFEASIBLE cần certificate. Nếu `kind=PHYSICAL`, `certificate.verified` phải đúng và verifier
   không cùng implementation id với producer; nếu không hạ xuống INDETERMINATE(SOLVER_UNCERTAIN).
5. INDETERMINATE không có certificate/witness dùng để cam kết.
6. Mọi non-FEASIBLE có ít nhất một alternative. Alternative có request phải có canonical digest
   khác request gốc; alternative mô tả-only (`request=None`) chỉ dùng cho hành động an toàn và phải
   có `kind=OTHER_TIME`, mô tả không rỗng, không được hiểu là cam kết.
7. `budget_ms == 800`, `0 <= budget_ms_used <= budget_ms`; tổng các lần thử không vượt 2400 ms.
8. `affected_commitments` là `Comp(r)` đã sắp xếp, không lặp, và bao gồm candidate khi candidate
   đã có booking id.

`committed_watermark` ở đây là **sequence nguyên của LEDGER stream**, không phải event-time
`SiteVersion.watermark: datetime`. Tên khác nhau có chủ đích để không so sánh hai miền.

### Gộp kết quả

Thứ tự gộp là `INFEASIBLE(certified) > INDETERMINATE > FEASIBLE`. “INFEASIBLE certified” chỉ
được tạo khi optimistic relaxation cũng bất khả; robust fail nhưng relaxation pass luôn là
INDETERMINATE. Không gộp reason của một screen chưa chứng minh thành INFEASIBLE.

## 2. Snapshot đánh giá và CAS token

```python
class AdmissionFingerprint(BaseModel):
    state_version: int
    committed_watermark: int
    policy_ref: PolicySnapshotRef
    terms_hash: str
    runtime_epoch: str
    pending_approval_ids: tuple[str, ...]
    pending_safety_ids: tuple[str, ...]
    commitment_digest: str
    occupancy_digest: str
    fault_digest: str
    power_limit_digest: str

class EvaluationSnapshot(BaseModel):
    site_id: str
    fingerprint: AdmissionFingerprint
    ledger: LedgerSnapshot
    commitments: tuple[LedgerEntry, ...]
    runtime_applied_sequence: int
    captured_at: AwareDatetime
```

Fingerprint tối thiểu chứa tập cam kết, approval pending liên quan `Comp(r)`, xe overstay hoặc
`PRESENCE_UNKNOWN`, policy snapshot, power/fault/safety và mọi thành phần fingerprint baseline.
Digest dùng canonical JSON với thứ tự ổn định.

Thay đổi thắt chặt (thêm commitment/occupancy/fault/pending, giảm power, đổi policy/terms) bắt buộc
đánh giá lại từ bước 0. Thay đổi nới lỏng có thể giữ robust witness nhưng vẫn phải chạy lại bước 5
port-ready và cập nhật fingerprint trước CAS. Cách phân loại không rõ ràng được coi là thắt chặt.

## 3. Quote và command C-04

```python
class MaterialTerms(BaseModel):
    zone: Literal["AC", "DC"]
    target_soc: float
    soc_deadline: AwareDatetime
    planned_departure: AwareDatetime
    requested_arrival: AwareDatetime
    arrival_grace: timedelta
    consent_ref: str

class Quote(BaseModel):
    quote_id: str
    request_hash: str
    material_terms: MaterialTerms
    material_terms_hash: str
    secondary_terms: dict
    verdict: AdmissionVerdict
    state_version: int
    committed_watermark: int
    policy_snapshot_ref: PolicySnapshotRef
    expires_at: AwareDatetime
    consumed_by_attempt: UUID | None

class CommandResult(BaseModel):
    outcome: Outcome
    booking_id: str | None
    revision: int | None
    verdict: AdmissionVerdict | None
    reason_codes: tuple[ReasonCode, ...]
```

- Quote không tạo claim và không thay đổi state version. TTL = 300 giây từ `decided_at`.
- Quote FEASIBLE và non-FEASIBLE đều lưu được để audit; chỉ quote FEASIBLE chưa hết hạn mới có thể
  confirm. Confirm luôn đánh giá lại, không tin verdict cũ.
- Consume single-use nằm trong transaction confirm bằng conditional update
  `consumed_by_attempt IS NULL`; 0 row → REJECTED(QUOTE_CONSUMED). Rollback transaction không consume.
- Material terms hash gồm toàn bộ `MaterialTerms` và policy ref. Khác ack hoặc policy làm thay đổi
  điều khoản trọng yếu → REJECTED(TERMS_CHANGED), yêu cầu quote/ack mới.
- `modify` đánh giá `C - {old} + {new}`. Chỉ khi FEASIBLE và CAS pass mới tăng revision, đổi terms và
  claim; thất bại giữ nguyên revision/claim cũ.
- `walk_in` dùng cùng command path, bỏ P-HZ/P-LEAD, không mặc nhiên tạo cam kết cho hàng đợi vật lý.
  QUEUED chưa có robust witness không chặn reservation; occupancy vật lý luôn chặn.

## 4. Idempotency và attempt lease

Khóa attempt là `(actor_ref, operation, idempotency_key)` trong C-10, không dùng bảng legacy.
Cùng key và payload khác tạo attempt xung đột với RESULT REJECTED(IDEMPOTENCY_CONFLICT), RESULT gốc
bất biến. Attempt chưa có RESULT và lease còn hạn trả trạng thái vận chuyển `IN_PROGRESS`; sau
`processing_deadline` recovery chỉ finalize INDETERMINATE(PROCESS_INTERRUPTED), không mutation.
INDETERMINATE là kết quả cuối, retry nghiệp vụ cần idempotency key mới.

## 5. Mapping API

`ScheduleProposal.feasible` được gán duy nhất bằng `verdict == FEASIBLE`. `certainty` được giữ để mô
tả điều kiện/giả định nhưng không thể đổi giá trị `feasible`. API trả nguyên `reason_codes`,
alternatives và message backend; không chuyển INDETERMINATE thành HTTP success có nghĩa cam kết.

`TERMS_CHANGED` là reason của outcome REJECTED. Outcome wire hợp lệ lấy từ
`src.models.demand_event.Outcome`; không tạo outcome `TERMS_CHANGED` riêng.

## 6. Latency C-12

Thêm additive các segment `admission_precheck`, `admission_rollout`, `quote_persist` cho scope
ADMISSION_E2E. Mỗi segment có cùng `trace_id`, `parent_span_id` trỏ root ADMISSION_E2E, start/end
rõ ràng. KERNEL là span con riêng scope KERNEL; gate max 1000 ms chỉ áp KERNEL, không áp admission.
ADMISSION_E2E ghi p50/p95/p99/max nhưng pilot không có SLA.

