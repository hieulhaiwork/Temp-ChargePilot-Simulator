# AI-1 — Conflict Negotiation Agent
## TechLead code review & Codex implementation handoff — revision 2 (P-019 clean integration)

**Ngày:** 29/11/2026  
**Repo làm việc:** `~/Projects/P-019` (private project P-019, branch tích hợp cập nhật có Unified Core + AI-4).
**Mirror review (chỉ tham khảo):** https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator  
**Snapshot review, KHÔNG phải HEAD triển khai:** `7d099f7b1c305a6cad27aa80d98524a5c04791db` (`Upload AI-1`, main)  
**Baseline đối chiếu AI-4:** `1a9c1c4d17cc7d29803455dc7d08c456f36f15d9`  
**Spec:** [ai1_development_plan_3.md](https://chatgpt.com/library?file_id=libfile_3c3f55d9c878819197631dbcb8a976b0&account_id=personal) (G0–G5, C01–C10, đã đọc lại nguyên văn) + `docs/research/RESEARCH-SC-16.pdf`, Hướng 1. Không phải đề xuất v4.

**Quyết định:** GO triển khai AI-1 mới trong P-019 theo kiến trúc v3; NO-GO cho merge toàn bộ nhánh AI-1 của thành viên hoặc dùng bản review để apply booking thật. P-019 không chứa các file AI-1 của worktree review. Vì vậy phải **tạo implementation AI-1 cần thiết từ nền Unified Core/AI-4 thật của P-019**, không giả định đã có hàm AI-1 nào. Kế thừa ý tưởng/thiết kế tốt từ review, không sao chép mù quáng source. G0/G1 trước, G2/G3/G4 sau; G5 tùy thời gian. Không thay optimizer, coordinator hoặc guard đã đóng băng; không đổi contract AI-4 để làm test AI-1 pass.

---

## 0. Bắt buộc đọc trước khi Codex thực thi: phạm vi workspace và bootstrap

### 0.1. Ba thư mục có vai trò khác nhau

| Thư mục | Vai trò | Quy tắc |
|---|---|---|
| `~/Projects/P-019` | **Repo chính duy nhất để triển khai AI-1**. Có Unified Core, AI-4 đã tích hợp; không mặc định có code AI-1 mới của thành viên. | Chỉ tạo/sửa source, test, migration, frontend và eval tại đây, trên branch triển khai riêng. |
| `~/Projects/P-019-ai1-review` | Worktree riêng, được checkout từ `origin/feature/ai-1` (có thể detached HEAD) để đọc code thành viên. | Read-only reference nếu Codex có quyền đọc; không chỉnh, không merge/cherry-pick/checkout nhánh này vào P-019. |
| `~/Projects/P-019-chatgpt` | Mirror công khai dùng để review; SHA 7d099f7 là SHA của mirror, không phải private repo. | Không dùng làm repo triển khai, không ghi đè P-019 bằng rsync, không fetch/merge mirror vào private repo. |

Chỗ nào trong các phần review bên dưới ghi "giữ", "sửa" hoặc tên hàm AI-1 của thành viên: hiểu là **giữ thiết kế tốt / xây dựng hành vi tương đương đã sửa lỗi trong P-019**. Nếu file/hàm chưa có, tạo mới theo contract dưới đây. Nếu P-019 đã có một phần tương đương thì tận dụng phần thật đó và tránh duplicate. Không cần truy cập worktree review để hoàn thành kế hoạch; nếu có quyền đọc, chỉ tham khảo implementation/test ideas. Không sao chép nguyên file hoặc nguyên branch, không làm Codex cần source từ worktree khác mới chạy được. Phạm vi này là yêu cầu của owner, ưu tiên hơn các giả định trong audit mirror.

### 0.2. Gate 0A — Preflight chỉ đọc, trước thay đổi source

Chạy từ repo P-019 (nếu user mở Codex tại đúng repo thì dùng `pwd` và đường dẫn hiện tại; không giả định đường dẫn tuyệt đối trên mọi máy):

```bash
cd ~/Projects/P-019
pwd
git rev-parse --show-toplevel
git status --short --branch
git branch --show-current
git rev-parse HEAD
git log -5 --oneline
git remote -v
git ls-files src/models/negotiation.py src/services/copilot/negotiation.py src/services/copilot/sla_tracker.py
git ls-files migrations/versions
git ls-files src/services/copilot src/models src/services/runtime.py src/services/repository.py src/simulator/hybrid_station.py
git worktree list
```

- Xác nhận root đúng P-019, HEAD thực sự chứa Unified Core + các capability AI-4 WHY/WHAT-IF/HOW-TO đã integrate; đọc AGENTS.md/ADR, README, requirements và scripts test chính thức. **Không so HEAD private repo với SHA mirror để quyết định checkout/reset.** SHA review chỉ là evidence.
- Xác nhận nhánh tích hợp thật (dev/develop hoặc tên thực tế của repo), trạng thái dirty, migration head và OpenAPI. Không tự reset/stash/xóa thay đổi của user. Nếu đang trên nhánh triển khai hợp lệ, dùng nó; nếu đang trên nhánh tích hợp sạch đã cập nhật thì tạo nhánh AI-1 riêng từ chính HEAD (ví dụ `feature/ai-1-integration` nếu tên chưa tồn tại). Không switch sang nhánh AI-1 của thành viên. Nếu chưa có nền tảng AI-4 trên HEAD hoặc working tree có thay đổi xung đột, báo rõ để tránh tích hợp nhầm nhánh; không tự overwrite.
- Inventory thật các boundary: Booking/ChargeRequest, simulator live/sandbox revision, snapshot+manifest, outcome tracker, counterfactual branch runner, guard, control loop, booking/decision locks, repository/DB schema, existing consent/approval, LangGraph/chat tools. Kiểm tra tương đương với tên hàm review, không thêm compatibility alias chỉ để khớp tên. 
- Chạy baseline test của repo thực trước khi sửa; command tương ứng mục 1.2 là bộ smoke gợi ý, nếu test đổi tên thì chọn equivalent. Chạy suite AI-4 và architecture hiện có; ghi số test thực chạy, failures, skips và lý do. Không claim 121 là test của P-019.
- Bắt đầu Gate G0/G1 khi preflight đủ; không dừng chỉ để báo plan. Mỗi gate chạy và chứng minh test. Nếu thiếu bản v3 trên ổ đĩa, dùng chính các contract chi tiết ở tài liệu này; không yêu cầu user copy source AI-1; đối chiếu kèm file v3 khi được cung cấp. Không thay đổi ngoại suy product constraints.

### 0.3. Work breakdown khi bắt đầu từ P-019 chưa có AI-1

| Action | Đường dẫn thích hợp (đối chiếu conventions thực) | Mục đích |
|---|---|---|
| CREATE | `src/models/negotiation.py` | Hợp đồng typed: detection, candidate search, proposal, preference, audit và projections; xem mục 0.4. |
| CREATE | `src/services/copilot/sla_tracker.py` | Adapter/observer dual SLA, evidence tại deadline; không clone ledger AI-4. |
| CREATE | `src/services/copilot/negotiation.py` | Read-only scan, deterministic search, safe paired verification; dùng primitive AI-4 thật. |
| EXTEND | `src/models/charging.py`, `src/simulator/hybrid_station.py` | Original commitment + shared revision live/sandbox; giữ API và physics hiện hữu; chỉ thêm nếu chưa có. |
| EXTEND (tối thiểu) | `src/services/copilot/{snapshot,counterfactual,outcome_ledger,what_if}.py` hoặc observer gần nhất | Chỉ khi cần missing deadline evidence / internal shared interface; không phá semantics AI-4. Nếu primitive sẵn có đủ, không sửa. |
| CREATE | Unit/regression tests AI-1 và parity tests | Test đúng số liệu, behavior, integrity; không lệ thuộc implementation của teammate. |
| EXTEND sau G1 | DB/repository, consent, booking/control-loop, API + migration, existing jobs | Dùng các service thật; không tạo parallel runtime/stores. |
| EXTEND sau G2 | LangGraph/tool, UI/notification hiện có, eval | Thêm NL/structured card/ablation; no duplicate chat agent. |

Các tên file/hàm ở đây là đề xuất boundary, không phải yêu cầu trùng 100% source review. Không đưa dữ liệu, log hoặc evidence từ mirror vào production source. Tạo file mới do P-019 chưa có, không chỉ viết wrapper gọi code bên ngoài.

### 0.4. Spec triển khai độc lập (G0/G1) — dùng khi chưa tồn tại module AI-1

**Domain model tối thiểu** (Pydantic typed, timezone-aware, finite; model tên tùy conventions, semantics bắt buộc):

- `Booking.request/energy` = cam kết hiệu lực; `original_request/original_energy` nullable additive chỉ lưu một lần bằng deep copy trong durable revision. Legacy booking không revision đọc original = effective. Không lấy SOC đo tức thời thay declared initial SOC chỉ để sửa target; không reset lịch sử vật lý.
- `DetectedConflict`: subject booking+station+owner (internal), current effective target/deadline, original target/deadline, predicted outcome/shortfall tại deadline, stage/reason, snapshot_id/digest/state_version/experiment fingerprint, aggregate evidence; không expose peer identity cho resident.
- `ConcessionOption`: immutable option ID + source (initial_stratified/resident_counter_offer), kind (deadline/SoC/combined), validated `ReviseVehicle` patch & canonical SHA256, original/current/revised target/deadline, signed concessions so với current effective, projected crossing & SOC/energy, met revised SLA, peer regression/shortfall checks, station deltas (signed, cost nullable), paired provenance, invalidation flag, assumptions. Chỉ tạo resident-visible option khi verifier PASS. Tên field theo v3 hoặc quy ước nhất quán; không tạo hai nguồn dữ liệu cùng nghĩa.
- `ProposalRecord`: station, booking, owner, id/version, created/expires_at, state (PROPOSED/APPROVED/APPLIED/REJECTED/EXPIRED/SUPERSEDED/APPLY_FAILED), applied, snapshot & horizon/manifest/fingerprint, immutable options & chosen option ID, search outcome/diagnostic traces, latency, supersede link. Internal vs resident/operator DTO tách rõ. `applied` chỉ true ở APPLIED; không có option cũng có thể thông báo xung đột và mời phản hồi, không được approve.
- `ResidentCounterOffer` theo v3: `intent` một trong counter_offer, ask_clarification, approve_existing_option, reject_all, ambiguous; `referenced_option_id`, `latest_deadline`, desired/minimum_target_soc_pct (v3 giới hạn [10,100] cho extracted preference, không biến thành floor global Booking), allow_deadline_extension/allow_target_soc_reduction nullable, requires_clarification + question. Server context giữ owner/proposal ID/raw message. Min/desired/latest semantics rõ; input không có ý định rõ thì hỏi lại; không biến lựa chọn NL thành consent tự động.
- `ConflictScanResult`: outcome NO_CONFLICT/CONFIRMED/INSUFFICIENT_HORIZON_EVIDENCE/DEFERRED_SAFETY/TIMEOUT/CANCELLED (hoặc codes tương đương) cùng conflict/proposal list, coverage/skips/rejection trace, latency; phân biệt không đủ dữ liệu với không có xung đột. `CandidateSearchOutcome` giữ FEASIBLE_FOUND / NO_FEASIBLE_CANDIDATE_FOUND_WITHIN_BUDGET / INSUFFICIENT_HORIZON_EVIDENCE / REJECTED_BY_OPTIMISTIC_ENERGY_BOUND của v3.

**Read-only detection/search contract:**

```text
after authorized Tier-1 replan finishes (not a safety event):
    capture immutable snapshot T via AI-4, relevant cohort + known event manifest
    fast prefilter unfinished/active effective commitments
    horizon >= max(revised deadline, all relevant effective deadlines) - T
    if bounded horizon cannot cover required evidence: explicit insufficient coverage
    run baseline once per bounded initial job; verify scope/provenance/evidence/safety
    for subject whose effective SLA miss is actually confirmed:
        check active proposal/cooldown (persistent check added G2)
        generate deadline ladder, SoC ladder, adaptive combination
        prune only if mathematical optimistic bound proves impossibility
        for max 3 simulated candidates in initial job (one subject):
            candidate = validated revise_vehicle(subject, changed fields only)
            patched = AI-4 isolated run from identical snapshot T + candidate
            verify same snapshot/policy/manifest/horizon/cohort and hard safety
            subject revised SLA == true by revised deadline
            for each relevant peer:
                no pass -> fail; no increase in deadline shortfall beyond tolerance
                no unproven relevant censored/missing evidence
            add immutable option only if all checks pass
        return advisory proposal or explicit reason no verified option
    no live mutation, no database write during evaluation, no LLM numeric decisions
```

If scanning multiple subjects, use a shared baseline only for identical immutable context, split/queue bounded subject jobs; do not interpret v3 as permission to launch 3×N rollouts in the same initial job without a cap. Static optimistic bound is ideal available hours × min applicable physical cap × efficiency; passing bound is NOT feasible. Candidate defaults from review (deadline 15/30/60 mins, SoC -5/-10 percentage points, adaptive combo) are reasonable initial **config**, not blanket authorization or guarantees; select smallest passing bound, document and benchmark policy. Deadline extension never exceeds hard max from resident; unchanged target stays unchanged. Deep test negative inputs before dispatch. C10 cooldown 5 minutes / deterioration ≥2.0 kWh, unique active proposal; TTL 15 min default from reviewed config, align with existing approval config and explicit station clock. Safety pending => defer.

**Suggested internal interfaces** (actual signatures adapt to P-019): `scan_and_propose_negotiations(runtime, target_booking_ids?, config?)` orchestrator; `negotiate_on_snapshot(snapshot, ...)` pure read-only; `evaluate_candidate_patch(snapshot, subject, verified_baseline, patch, ...)` -> verified option OR rejection; `evaluate_vehicle_dual_sla(booking, observed_deadline_evidence, ...)` and cohort aggregator; `project_proposal_for_actor(proposal, actor)`. G2 adds proposal persistence + `apply_approved_revision`; G3 `evaluate_counter_offer`. Tests must be independent of names chosen so long as behavior correct. Create no second sandbox, scheduling algorithm, source of booking state, or approval path.

**Test-first meaning on clean P-019:** regression probes of §1.2 originated in teammate code; running them verbatim before implementing AI-1 in P-019 would only get missing imports. Instead write contract tests as new executable RED tests while creating the minimum typed interface, then implement until GREEN. Do not import from sibling or use monkeypatch aliases to conceal defects. Use actual existing P-019 test fixtures and AI-4 branch results (fault, horizon, peer, revision, no-op), not fabricated passing results. Preserve source/test baseline for preexisting behavior.

---

## 1. Kết quả kiểm tra

Nghiên cứu SC-16 mô tả agent xử lý tình huống SLA xung đột bằng hai lựa chọn ví dụ: đổi giờ hoàn thành hoặc giảm mức pin. Lựa chọn phải được optimizer tính, không được LLM tự sinh số liệu. Nghiên cứu cũng chủ trương workflow xác định điều phối optimizer/coordinator/guard để giảm độ trễ. Code đã đi đúng hướng deterministic + sandbox + HITL; AI Value cuối cùng nằm ở phát hiện rủi ro, tìm nhượng bộ khả thi và thương lượng ngôn ngữ tự nhiên dưới ràng buộc, không ở việc để LLM phân phối kW.

### 1.1. Phạm vi thay đổi

- Thêm `src/models/negotiation.py`, `src/services/copilot/negotiation.py`, `src/services/copilot/sla_tracker.py`.
- Mở rộng Booking (`original_request`, `original_energy`, `initial_request()`, `initial_energy()`) trong `src/models/charging.py`.
- Tách helper cập nhật cùng một EV/session trong `src/simulator/hybrid_station.py` để chia sẻ giữa live và sandbox.
- Đồng bộ schema Booking ở `frontend/openapi.json`, `frontend/src/lib/api/schema.d.ts`.
- Chưa thấy migration AI-1 (head vẫn là 0004), proposal repository/apply service, endpoint, graph/tool cho negotiation, UI negotiation, test chuyên biệt hoặc evaluation AI-1 mới. Các hàm scan/tracker mới không được gọi từ luồng sản phẩm khác. Có nhiều evidence cũ của AI-4 bị bỏ khỏi mirror so với SHA đối chiếu; không khôi phục/xóa tài liệu hàng loạt trong PR AI-1, xác nhận scope khi hợp nhất vào repo chính.

### 1.2. Bằng chứng chạy được ở SHA trên

Chạy trên clone **mirror review**, không phải P-019, trong virtualenv riêng với dependency repo và EV2Gym 2.0.0. Không thay đổi source hoặc push commit.

```bash
python -m pytest tests/test_services/test_what_if.py \
  tests/test_services/test_g3_runtime_readiness.py \
  tests/test_simulator/test_hybrid_station.py \
  tests/test_architecture.py tests/test_db/test_migrations.py \
  tests/test_api/test_openapi_snapshot.py -q
# 121 passed, 1 warning (7.18s)
```

Đây là regression chọn lọc, không phải toàn bộ suite và không phải nghiệm thu AI-1. Probe ngoài repo, dùng `_rt`, `_add`, `_replan` từ test_what_if:

| Probe | Quan sát | Kỳ vọng phải có test |
|---|---|---|
| AC booking target 80%, deadline +2h; horizon 240 phút, SIM_B0 | Baseline miss, final SoC 55.855646%, thiếu 14.518 kWh; gọi scan **crash** tại `_classify_conflict_reason()`: `StationConfig` không có `power_cabinets` | Scan trả conflict có căn cứ, sinh proposal hoặc lý do không có option; không exception. Model thật dùng `cabinets`, `CabinetSpec.output_limit_kw` (còn lỗi gọi `cab.max_power_kw` tiềm ẩn). |
| Cùng booking, horizon 5 phút | Row `met_original_sla=None`, `sla_evaluable=False`; scan trả 0 conflict/proposal, không deferred reason | Censored/insufficient evidence phải tách khỏi no-conflict. |
| Baseline từ horizon 5 phút truyền vào evaluator của snapshot horizon 140 phút, candidate giảm target còn 50% | Hai snapshot digest khác nhau; evaluator vẫn trả option feasible, không rejection | Reject context mismatch **trước** khi rollout. |
| Record mô phỏng tổng hợp: effective deadline muộn hơn original 30 phút, crossing 80% sau original 15 phút | Original fail, effective pass, original shortfall 0.0 | Shortfall tính tại original deadline; không lấy final SoC. Nếu thiếu số liệu deadline phải unknown. Đây là probe đơn vị tổng hợp, không phải quan sát một phiên sạc thật. |
| Target đang hiệu lực 40%, chỉ lùi deadline +60 phút | `INVALID_PATCH`, floor 50%, không sandbox | Không áp floor nhượng bộ target cho một deadline-only patch giữ nguyên mục tiêu hợp lệ. |

Test hiện hữu không bắt được 5 trường hợp trên. Những vấn đề còn lại trong mục 2 là findings đọc code/contract cần Codex xác nhận bằng regression, không giả định đã tái hiện toàn bộ.

### 1.3. Gate hiện tại của **worktree review**, không phải P-019

| Gate | Trạng thái | Nhận xét |
|---|---|---|
| G0 — foundation/contracts | Partial | Original fields, helper revision, Dual-SLA sơ khởi; audit persistence, deadline evidence và parity chưa đạt. |
| G1 — conflict detection & candidate search | Implemented skeleton / FAIL | Baseline chung, optimistic prune, paired sandbox và budget đúng hướng. Crash, thiếu pair provenance, censor và boundary correctness. |
| G2 — proposal lifecycle & safe apply | Not wired | Có model/status/TTL nhưng chưa có durable workflow, approval, concurrency, reverify/apply. |
| G3 — conversational negotiation | Not wired | Có schema counteroffer/tri-state; parse/tool/confirmation/reverify/notification chưa có. |
| G4 — evaluation & demo | Not implemented | Chưa có B0/B1/B1+/B2, KPI Dual-SLA và evidence NL. |
| G5 — mở rộng | Defer | Chỉ làm khi G0–G4 đạt. |

## 2. Thiết kế nào kế thừa / lỗi nào phải tránh khi xây mới trong P-019

### Giữ nguyên kiến trúc / triển khai lại những hành vi tốt nếu P-019 chưa có
- Typed models Pydantic, extra forbid, frozen ở proposal/candidate, timezone awareness, số hữu hạn, hash patch, tri-state preferences, status PROPOSED/APPROVED, signed KPI deltas, role checks và latency counters. Chỉ chỉnh contract cụ thể cần thiết.
- `capture_atomic_snapshot`, `run_sandbox_branch`, `_prepare_patch`, `_WhatIfIntervention`, `_revised_outcome`, event manifest, physics, job gate của AI-4. Không tái tạo simulator/optimizer hoặc một counterfactual runtime khác. Nếu cần dùng nhiều private helper, tách một internal façade nhỏ có test tương thích để AI-1/AI-4 cùng dùng, không đổi public AI-4 behavior.
- Một baseline cho scan, ladder deadline / target / adaptive, optimistic physical bound (công suất tối đa lý tưởng chỉ là điều kiện cần), No-Collateral idea, rejection traces.
- `HybridStation._sync_revised_vehicle_session` (được `_update_present` và `revise_sandbox_vehicle` gọi) và Booking initial fields: đúng hướng chia sẻ revision, không reset EV/kWh; cần chứng minh bằng test.

### Các lỗi review — bắt buộc phòng ngừa bằng contract test trước G2

| ID | File / hàm tại SHA review | Sửa / điều kiện |
|---|---|---|
| F01 | `negotiation.py:_classify_conflict_reason` (~208–247), `_zone_aggregate` | Dùng **contract thật** `StationConfig.cabinets`, `CabinetSpec.output_limit_kw`; tránh sửa model BE bằng alias vô nghĩa. Scope event theo zone/cabinet và trước deadline; evidence chỉ chỉ ra khả năng, không khẳng định nguyên nhân nghẽn chắc chắn nếu không có bằng chứng. Dùng lý do tổng quát khi không đủ. Tạo booking conflict AC/DC, grid drop, fault, wait, cabinet 2 cổng, không có cabinet config. |
| F02 | `sla_tracker.py:_usable_capacity_kwh`, `evaluate_vehicle_dual_sla`, `evaluate_dual_sla`; outcome observation của AI-4 | Lấy capacity từ snapshot/session/catalog tin cậy, không suy ngược từ kWh/SOC rounded rồi fallback 0. Tách crossing và shortfall tại **từng deadline** original/effective; không dùng final SoC nếu horizon tiếp tục sau deadline. Bổ sung evidence observer/history nhỏ dùng chung nếu cần, không đổi ý nghĩa legacy ledger. Unknown/censored/historical rõ ràng; shortfall nullable nếu chưa có chứng cứ. Không dùng target_reached_at của target khác. Counterfactual original deadline nằm trước T chỉ đánh giá nếu có lịch sử, không bịa. |
| F03 | `negotiation.py:evaluate_candidate_patch` (~341–665) | Thêm một verifier paired (private/internal) được gọi cả initial/counteroffer/fresh approval. Verify baseline và patched cùng snapshot_id/digest, fingerprint, policy/version, event manifest, as_of/horizon, baseline đúng identity/no patch, applied=False, status và full observation. So cohort IDs với expected cohort, không bỏ xe thiếu hoặc crash KeyError. Subject phải revised SLA pass; với peer, không biến pass→fail, không tăng shortfall tại effective deadline quá tolerance. Unknown relevant do horizon/thiếu evidence => không chứng minh No-Collateral, reject/defer. Xử lý historical không liên quan/no-show có lý do, không đánh đồng với censored xe cạnh tranh. Kiểm tra hard safety cả hai; Guard block đúng chính sách không phải bằng chứng đã có hard violation, nhưng option chưa đủ admissible thì không offer. |
| F04 | `compute_required_horizon_minutes`, `negotiate_on_snapshot`, `scan_and_propose_negotiations` | Horizon bao phủ all relevant effective deadlines và candidate deadline; original evidence riêng cho audit. Không silently clamp thành PASS ở limit 1440; explicit insufficient horizon. Tính/validate lại theo cohort đã capture atomically, không chỉ theo danh sách trước lock. Scan outcome phân biệt NO_CONFLICT, CONFIRMED, INSUFFICIENT_EVIDENCE, DEFERRED_SAFETY, TIMEOUT/CANCEL; tên enum tùy conventions. Thiếu row/None không được coi là safe. Tier-1 recovery/replan trước trigger. |
| F05 | `evaluate_candidate_patch`, `_align_to_sim_minute`, `_search_stratified_options_for_booking`, `NegotiationConfig` | Validate explicit target/time, finite and current subject from snapshot, no-op reject. Không bắt target giữ nguyên phải >= 50%; không tự áp 50%/+1pp là universal policy nếu không có quyết định sản phẩm. Tách policy concession khỏi domain ChargeRequest. Không ceil một deadline vượt giới hạn mà cư dân đưa; dùng minute contract AI-4 hoặc yêu cầu làm rõ. Không silently relax. Runtime actual SOC khác declared SoC; nếu target <= declared initial khiến schema lỗi thì reject minh bạch hoặc cần chủ nhiệm duyệt đổi domain (không sửa schema global tùy tiện). Giới hạn hard <=3 initial simulations/mỗi bounded subject job, <=1 counteroffer, cùng 1 baseline/job; deterministic ladder từ nhượng bộ nhỏ nhất qua optimistic bound. Nếu dùng heuristic lớn hơn phải minh bạch/benchmark, không tuyên bố optimal. |
| F06 | `Booking.initial_request/energy`, `HybridStation._sync_revised_vehicle_session` | Lưu deep copy original một lần lúc revision đầu; mọi revision sau giữ nguyên; Booking mutable nên invariant do domain service + DB đảm bảo. Sync target/deadline, preserve physical SOC, battery delivered, queue/connector, arrival, history và state; AC/DC, queued, not arrived, already reached, repeat revision, restore parity. Energy commitment tính theo semantics hiện hành, remaining dựa actual SOC không reset request.soc_now. |
| F07 | `project_proposal_for_resident`, `verify_proposal_privacy_projection`, `_build_resident_explanation` | Allowlist DTO resident riêng (option_id, target, deadline, concession, predicted result, caveat phù hợp), không trả audit hash/runtime/internal diagnostics hoặc peer identifiers. Whitelist assumptions, render có căn cứ; regex chỉ defense in depth. Authorization station/owner, lỗi không enumerate. Không tuyên bố "không ảnh hưởng xe khác" tuyệt đối; chỉ đã kiểm chứng no harmful SLA regression trong snapshot/scenario. |
| F08 | `ConcessionOption` delta/summary & tracker | KPI effective vs initial original riêng, station unmet delta phân biệt thay target với tăng cung điện thực. Signed delta đúng chiều, cost unavailable=null; denominators và unknown. Không report original được cải thiện chỉ vì hạ target hiệu lực. |

**Legacy boundary:** `VehicleOutcomeRecord.met_original_sla` do AI-4 tạo đánh giá `Booking.request` tại snapshot (commitment hiệu lực tại T). Giữ field/semantics cũ để AI-4 không regression. AI-1 adapter tạo projection tên rõ: effective SLA ở T và original SLA lần đặt đầu. Không lấy tên legacy làm bằng chứng original lần đầu. Không clone toàn bộ ledger chỉ để đổi tên. Nếu sửa code chung, patch nhỏ + compatibility tests.

## 3. Lộ trình thực thi cho Codex

Thực hiện **chỉ trong P-019**, từ branch tích hợp thực đã có AI-4 theo Gate 0A. Tạo file/module còn thiếu; nếu module tương đương đã tồn tại, sửa có chọn lọc. Không merge/cherry-pick nhánh review, không checkout SHA mirror. Đọc AGENTS.md, ADR và conventions hiện tại trước khi sửa; tách commit theo gate, không push/merge tự động, không xóa/thay unrelated evidence. Các đường dẫn test/file mới dưới đây là gợi ý; tái sử dụng module thật nếu đã có.

### Pha A — G0/G1, ngày 1–2 (ưu tiên tối đa; implementation mới trên P-019)

1. Tạo typed domain models và interface tối thiểu ở các module chưa có theo §0.3–0.4. Viết regression RED cho F01–F05 theo behavior từ probes. Cấm sửa test để che lỗi: dùng fixture topology thật, assert behavior/domain chứ không nhét mock attribute `power_cabinets`. 
2. Xây classifier theo schema thật và tránh lỗi crash F01; tìm các sai lệch contract tương tự. Viết tests cho event scope/unknown cause. 
3. Làm typed SLA adapter/observer: exact evidence tại 2 deadline, capacity chính thức, cohort, unknown. Dùng chung low-level helper live/sandbox, chỉ thay đổi AI-4 nếu additive và tests xanh.
4. Xây pair verifier + horizon + scan outcomes. Kiểm tra digest live không đổi sau scan, deterministic result trừ timestamp ID/latency; negative provenance, missing peer, censored => reject; deadline boundary; no collateral, safety; baseline reusable đúng context.
5. Xây candidate generation/validation/budget & privacy projection. Giữ `check_optimistic_energy_bound` là phần prune, không feasibility claim. Chốt constraints, không mở thêm nhánh search. Dùng config có test, logging/metrics hiện có. 
6. Bổ sung `tests/test_services/test_ai1_negotiation.py`, `test_ai1_dual_sla.py`, tests revision parity vào suite simulator/counterfactual. Test AC/DC, new/revised/repeated booking, physical state, before/at/after deadline, horizon cap, 1+3 budget, 1 counteroffer, 0 conflict khác insufficient, deterministic, privacy, timeout/cancel, safety. Tránh phụ thuộc LLM/network trong unit tests.

**Gate A:** 5 probe lỗi từ mirror đã có test tái hiện behavior tương đương và PASS trên P-019; full test AI-1 G0/G1 và bộ regression thực của P-019 đều pass. Ít nhất một fixture thực conflict sinh option verified; ít nhất một conflict no feasible nhưng có reason truthful. No mutation live trong scan; không vi phạm hard constraints; peer regression=0 trong accepted branches. G0/G1 PASS mới làm safe apply; nếu chưa pass không gắn API approve để demo.

### Pha B — G2, ngày 2–4: durable lifecycle + safe apply

Các boundary cần đọc trước: `src/services/repository.py`, `src/db/{tables,mappers,session}.py`, `src/services/{charging_service,runtime,control_loop,admission}.py`, `src/services/copilot/jobs.py`, `src/api/{resident,copilot,deps}.py`, existing auth/approval/consent/notification flow.

1. Schema additive Alembic từ head hiện hành: proposals/options/provenance, version, approvals/audit, consents, vehicle_revisions, expiry/status, idempotency key và payload fingerprint; reuse existing consent/audit storage nếu tương đương; persist original/effective commitment (BookingRow.payload và mapper). DB constraint một active proposal/booking (PROPOSED/APPROVED; PROPOSED là tối thiểu v3, APPROVED cũng phải khóa để tránh race) và atomic lifecycle transitions; phù hợp SQLite test + production DB. Migrations forward/back, legacy booking không revision vẫn đúng.
2. Orchestrator sau Tier-1 replan/control event thành công; defer khi safety pending. Snapshot atomically rồi dispatch bounded background job, không giữ live lock khi rollout. Reuse queue/capacity/timeout/cancel/live_busy của AI-4; coalesce station/event, per-job cohort/candidate budget, cooldown giảm spam. Không sinh proposal khi job canceled/stale hoặc scope không đủ. Input từ authoritative store, not client supplied status. 
3. Proposal read/list/expire/reject/supersede, state machine theo v3. Chỉ emit notification sau persist; support structured action card bằng flow hiện hữu. Owner/station auth & unenumerable errors, TTL dùng station clock cho simulator và nguồn clock rõ ràng cho live. Stable option ID + version/hash gắn immutable proposal; unique active race safety. Severity tăng có thể supersede theo rule v3, không thay option đã duyệt âm thầm.
4. Approval service (một đường duy nhất): authenticate actual resident; confirm exact proposal/version/option/hash, status/TTL, idempotency; fetch latest state; **fresh paired baseline + chosen patch** trên cùng snapshot hiện tại; reverify subject/no collateral/safety/provenance. Không tin kết quả cached lúc propose. Không hold lock suốt rollout. Khi lock lại theo đúng thứ tự v3 `rt.booking_lock -> rt.decision_lock()` re-check state_version, booking/consent version, safety/TTL và option hash; nếu state đổi trả stale/superseded/retry bounded, không tự áp khác.
5. Atomic/durable revision + consent audit + transition, đồng bộ runtime/DB theo pattern repo. Chỉ APPLIED khi DB & runtime nhất quán, dispatch qua control loop/guard chính thức, không set kW trực tiếp. V3 yêu cầu rollback cả hai nếu bước nào lỗi; dùng transaction/compensation khôi phục pre-state theo repo. Trường hợp crash giữa các hệ thống khiến rollback tức thì bất khả thi, ghi trạng thái recoverable và reconcile từ durable authority trước khi cho hoạt động trở lại, không trả APPLIED sai; test failure injection và restart. Không invent distributed transaction; thiết kế theo stack hiện có. Explicit acceptance không làm rộng consent ngoài sửa đổi đã chọn. Duplicate request same fingerprint trả kết quả trước, payload khác reject. Reject/expire/supersede không modify booking.
6. Add minimal API routes theo conventions existing, response typed projection, regenerate OpenAPI/TS type bằng script repo; integration test with DB restart/hydrate. Không thiết kế API nằm ngoài hợp đồng sản phẩm khi chưa cần.

**Gate B:** end-to-end via structured action: conflict → persisted proposal → resident approval → fresh verification → effective commitment mới, unchanged original, replan via Guard. Tests double-click/concurrent approve, approve sai owner/station, expired/rejected/stale/wrong version/hash, safety event between verify/apply, others regress, idempotency conflict, DB rollback/crash-runtime recovery + restart, active unique/cooldown, no unauthorized effect. Recording consent đúng (server-side ConsentRow hoặc cơ chế durable tương đương), Idempotency-Key từ UI/chat cùng contract. PASS chỉ khi actual persisted & runtime values match; next capture_atomic_snapshot() succeeds without INCONSISTENT_COHORT, Optimizer follows revised Effective SLA and historical Original SLA still correct after restart.

### Pha C — G3, ngày 4–5: natural-language negotiation

1. Reuse `src/llm_chat/{graph,schemas,guardrails}.py`, `src/llm_chat/tools/copilot.py` và tool auth/approval route; không tạo agent tool điều phối optimizer. Structured output intent: select existing option / counteroffer / reject / clarification. Parse desired vs minimum target, latest departure vs preferred, timezone/date, target units, tri-state None/True/False; explicit intent/confirmation. proposal_id, actor, raw text lấy server context, không giao LLM trust. 
2. Validate constraints, ambiguous/missing → hỏi lại; preference changes invalidate prior options/version đúng rule. One counteroffer candidate với cùng verifier G1; nếu snapshot stale/không đủ horizon capture lại và fresh pair theo budget. LLM chỉ trích xuất/giải thích từ dữ liệu typed, không tự chế giờ/%/outcome, không có quyền approve/dispatch. Resident thấy rõ original/effective, predicted estimate and assumptions; chọn exact option rồi xác nhận explicit bằng service B. Reject invalid/out-of-budget with explanation; structured fallback nếu LLM timeout/unavailable.
3. Reuse resident chat + notification screens (`frontend/src/app/resident/notifications/`), không làm UI framework mới. Minimal demo: list card/choose, counteroffer text, confirmation, terminal state, live booking reflects revision. Operator nhận aggregate/trace theo quyền.

**Gate C:** integration mock LLM + holdout thật (không dùng tập phát triển để tính final). Test "07:00 không đổi", "muộn nhất 07:30", "75% là tối thiểu", mixed, reject, mơ hồ, cross midnight & timezone, input prompt injection, model tự bịa option, unknown không biến thành yes, invalidation; NL/structured cùng apply service; không dữ liệu peer. LLM real smoke chạy nếu có cấu hình hợp lệ; nếu không, ghi Not run, không claim accuracy thực.

### Pha D — G4, ngày 5–6: evaluation và demo evidence

- B0 = không negotiation; B1 = fixed-grid UI; B1+ = structured form counter-offer; B2 = cùng structured counter-offer semantics, candidate budget/verification với NL parsing. B1+ vs B1 tách lợi ích mở không gian đề xuất, B2 vs B1+ tách giá trị NL. Gắn đúng định nghĩa chi tiết v3 khi tạo harness; không đổi optimizer/policy, seed, manifest/horizon, physical scenario giữa đối chứng. Không lấy B0 baseline optimizer label nhầm với B0 negotiation ablation.
- Report original/effective SLA (numerator, denominator, unknown, shortfall), conflict detected/resolved, accepted/reject/expired/inconclusive, concessions per target pp/deadline minutes, throughput/wait/energy/cost nếu có, safety and peer regression, privacy leaks=0; coverage và rate false-positive/false-negative detection theo oracle. Lưu trace và reproduction command; no hidden dropped rows. Cư dân giả lập policy cân bằng/đồng nhất, không claim tỷ lệ chấp nhận thực tế.
- Benchmark p50/p95 của scan/job queue/candidate/approval/chat; so baseline impact live loop; number rollout/pruned/timeouts. Cho biết machine, cohort, horizon, seed. Không suy SLA performance từ một probe. NL holdout accuracy theo v3 ≥90% (định nghĩa đúng extraction/intent/constraints, size & per-case results; fail thì ghi FAIL). B1+ vs B1 và B2 vs B1+ tách ích lợi search vs LLM UX; không claim LLM tăng kW/feasibility.
- Demo 1: power drop AC/DC conflict, explain, chọn một verified concession, approval, safe replan, original vs effective KPI. Demo 2: counteroffer khả thi/không khả thi hoặc state đổi trước approval; fail closed.
- Run toàn suite Python + frontend typecheck/build/tests liên quan, migrations, OpenAPI, reproducible eval, report actual logs/sha/diff. Chốt final gate GO/NO-GO, không che failure.

**Ngày 7:** buffer bugfix, rehearsal/demo và handoff; G5 optional defer. Ước lượng theo giả định một dev/Codex + repo core ổn định, không cam kết thời điểm nếu gate fail. Nếu trễ, cắt polish, advanced adaptive search hoặc phần mở rộng, **không cắt fresh reverify, consent, dual SLA, safety/privacy, persistence hoặc NL core/evaluation**. Nếu G3/G4 không xong, gọi là partial deterministic prototype; không claim full AI-1.

## 4. Contract & checklist tổng nghiệm thu (giữ v3)

- C01: effective SLA cho scheduling/conflict/no-collateral, original audit bất biến.
- C02: evaluate original/effective đúng deadline, unknown rõ, denominator trung thực; exact-time evidence.
- C03: live/sandbox shared revision, no physical/history reset, persistence + restore parity.
- C04: fresh paired verification trước apply; same snapshot, state version guard.
- C05: auth/consent/TTL/version/hash/idempotency/locks; durable consistency và APPLIED truthful.
- C06: tri-state preference, desired vs min/max, ambiguity/invalidation, no consent hallucination.
- C07: relevant cohort horizon đầy đủ; optimistic bound chỉ pruning; unknown không feasible.
- C08: 1 baseline + ≤3 initial candidate simulations mỗi bounded subject job, counteroffer ≤1 (baseline mới nếu snapshot đổi), reverify fresh pair, bounded job/latency.
- C09: B0/B1/B1+/B2, original & effective + station metrics, NL holdout ≥90%, p50/p95 và evidence.
- C10: unique active PROPOSED/APPROVED per booking, cooldown, escalation/version.

## 5. Prompt giao Codex (copy nguyên phần này; bản cập nhật cho P-019)

> Bạn là senior implementation engineer cho ChargePilot (P-019). Hãy thực sự triển khai AI-1 trong workspace **P-019**, không phải chỉ lập plan. Mở và đọc toàn bộ AI1_CODEX_IMPLEMENTATION_PLAN.md này, nếu sẵn có đọc ai1_development_plan_3.md (v3 — baseline contract-locked G0-C01..C10) và docs/research/RESEARCH-SC-16.pdf. Tài liệu này đủ contract để bắt đầu G0/G1 và triển khai tiếp khi v3 không nằm trên ổ đĩa; không yêu cầu source của thành viên.
>
> **Ràng buộc workspace quan trọng:** P-019 là repo chính có Unified Core + AI-4 đã tích hợp, không có các file AI-1 của teammate. P-019-ai1-review là worktree read-only phục vụ audit từ origin/feature/ai-1; P-019-chatgpt là mirror public. SHA 7d099f7b1c305a6cad27aa80d98524a5c04791db chỉ là commit MIRROR REVIEW, không phải HEAD để checkout/rebase/reset. Không merge/cherry-pick/sync/copy nguyên code từ review folder hoặc mirror. Không edit ngoài P-019. Có thể đọc review nếu sẵn và được phép nhưng tuyệt đối không phụ thuộc vào nó. Bắt đầu bằng Gate 0A: xác nhận root/branch/HEAD, hiện trạng tích hợp/migration, inventory module thật, baseline tests. Tạo branch AI-1 riêng từ commit tích hợp thực của P-019 nếu cần và an toàn; không reset/stash/xóa thay đổi của chủ repo.
>
> **Cách thực hiện:** Tạo mới các AI-1 module còn thiếu theo mục 0.3/0.4 và contract G0-C01..C10. Nếu module đã tồn tại trong P-019 thì tận dụng phần đúng, sửa có chọn lọc. Các tên AI-1 functions trong bảng F01-F08 là hành vi/thiết kế cần hiện thực, không phải source chắc chắn có sẵn. Đọc AI-4 thực để tái sử dụng atomic snapshot, event manifest, counterfactual branch, outcome ledger, validated patch, bounded jobs, auth/consent, simulator/control loop. Không viết lại optimizer/coordinator/guard hoặc duplicate runtime/LLM workflow. Chỉ mở rộng shared primitive nhỏ, additive, có test tương thích. 
>
> Hãy bắt đầu Gate A ngay: test contract RED phù hợp với repo sạch (tạo interface tối thiểu trước khi test), hiện thực đến GREEN, phòng các lỗi mirror F01–F08; đặc biệt schema BE, same-snapshot paired verification, insufficient horizon, exact dual SLA, live/sandbox revision parity, bounded search và privacy. Không import code từ worktree review để chạy. Gate A PASS mới tiếp B→C→D. Implement proposal persistence, consent/revision & safe apply (G2), structured và NL counter-offer dùng một verification/approval flow (G3), UI minimal + ablation benchmark (G4). G5 defer. Không chỉ báo kế hoạch hoặc kết quả tĩnh; chạy tests thật. Nếu gặp blocker/contract xung đột, ghi file/command/log và không tự nới safety/product constraints.
>
> Mỗi gate báo: (1) P-019 branch/HEAD và scope diff; (2) file CREATE/EXTEND và lý do; (3) RED→GREEN, negative tests và output thực; (4) AI-4 regression; (5) KPI/latency nếu có; (6) PASS/FAIL và việc tiếp theo. 121 pass từ mirror là bằng chứng lịch sử, không phải kết quả test trên P-019. Ưu tiên pipeline hoàn chỉnh trong một tuần nhưng không cắt fresh reverify, explicit consent, original/effective SLA, safety, privacy, persistence/recovery, NL và evaluation. Không push/merge nếu chủ repo chưa yêu cầu; không xóa evidence/dữ liệu ngoài scope. 

### Links kiểm tra tại SHA review
- [Research SC-16](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/docs/research/RESEARCH-SC-16.pdf)
- [Negotiation models](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/src/models/negotiation.py)
- [Negotiation engine](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/src/services/copilot/negotiation.py)
- [SLA tracker](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/src/services/copilot/sla_tracker.py)
- [HybridStation](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/src/simulator/hybrid_station.py)
- [Station schema](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/7d099f7b1c305a6cad27aa80d98524a5c04791db/src/models/station.py)
