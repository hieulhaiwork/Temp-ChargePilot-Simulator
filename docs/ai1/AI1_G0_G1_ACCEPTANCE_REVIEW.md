# ChargePilot — AI-1 G0/G1 Independent Acceptance Review
**Ngày:** 30/11/2026 (Asia/Ho_Chi_Minh)  
**Mirror đã pin:** [f067d7965341f3cf18fb2808b6efa786ca460230](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/f067d7965341f3cf18fb2808b6efa786ca460230) — Upload code G0A, G0/G1 AI-1  
**Mirror đối chứng:** `7d099f7b1c305a6cad27aa80d98524a5c04791db`. Không phải private clean baseline.  
**Checkpoint implementation:** `docs/handoff/HANDOFF.md` báo P-019 `feature/ai-1-integration` từ `8e62f8e`, G0A/A PASS. Review không có quyền kiểm private working tree, chỉ kiểm mirror.  
**Spec:** plan v3 G0-C01..C10 và `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` (bản cập nhật P-019 sạch).

## 1. Quyết định

**CONDITIONAL PASS — G0/G1 advisory-only; GO để bắt đầu G2; NO-GO cho auto-trigger đại trà, endpoint apply thật hoặc nghiệm thu G2 cho tới khi đóng các điều kiện R01–R04.** Không rewrite G0/G1. Không đòi triển khai G2–G4 để nghiệm thu riêng G1; kiểm soát rõ các phần deferred.

Core direction đúng: dùng cùng AI-4 snapshot + counterfactual + control loop/optimizer/guard, không có parallel runtime. Các lỗi chức năng đã thấy ở review code thành viên F01–F05 được xử lý, với tests thật. C06 schema và counter-offer verifier sơ bộ có sẵn; G3 trích xuất NL chưa hoàn thành. C10 chống duplicate chỉ mới có config; chưa có enforcement, phụ thuộc G2.

## 2. Test độc lập

Clone local tách biệt, detached HEAD chính xác f067d79, Python 3.12, venv riêng và requirements+EV2Gym 2.0.0, Node 24.22.3. Không sửa hoặc push source.

| Check | Kết quả độc lập |
|---|---|
| AI-1 22 tests + selected WHAT-IF, G3 runtime, OpenAPI, migration, architecture | **133 passed**, 14.90s, 1 warning dependency |
| Ruff check src tests; Ruff format --check src tests | PASS; 260 files formatted |
| npm ci / npm test | **66/66**, 18 files |
| npm run typecheck | PASS |
| Full Python retry (`tests src/simulator/tests`) | 1059 passed, 7 failed, 8 forecast skipped (106.47s) |
| 6 LLM cascade failures rerun without SOCKS proxy env | All passed; targeted rerun 9 passed (toàn file), 1 pre-existing AI-4 failure |
| AI-4 known-at-T oracle | Fail giống hệt trên mirror trước `7d099f7` |
| Docs script | FAIL vì root `.env.example` không được mirror upload; cũng không có ở mirror trước. Không xác nhận được check ở private P-019 |
| Source scope | git diff 7d099f7..f067d79 không thay optimizer, guard, llm_chat, control_loop, runtime, repository; 3 shared AI-4 files mở rộng nhỏ, simulator/Booking/FR8 sửa contract |

Lần đầu full suite sparse checkout còn thiếu prompts/*; đã bỏ kết quả đó và chạy lại sau khi checkout đúng thư mục. 6 failures trong lần retry do constructor LLM liên quan môi trường SOCKS (thiếu socksio); rerun gỡ proxy **chỉ để test local**, không gọi LLM thật. Không tuyên bố 1066/1066 PASS độc lập: còn một failure AI-4 cũ, xem R01. Codex báo 1066 + 8 skip trên private export; cần chạy đúng P-019 hiện tại để reconcile. Không suy số liệu này bằng cách cộng các test overlap thành một full run.

```bash
python -m pytest tests/test_services/test_ai1_dual_sla.py \
  tests/test_services/test_ai1_negotiation.py tests/test_services/test_what_if.py \
  tests/test_services/test_g3_runtime_readiness.py tests/test_api/test_openapi_snapshot.py \
  tests/test_db/test_migrations.py tests/test_architecture.py -q -rs
python -m pytest tests src/simulator/tests -q -rs
# Nếu SOCKS proxy của môi trường review gây lỗi constructor và chỉ test offline:
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
  python -m pytest tests/test_services/test_llm_cascade.py -q
```

### Probe thêm ngoài suite Codex

Dùng `tests/test_services/test_what_if.py` fixtures, `tests/test_services/test_ai1_negotiation.py:_set_target`, trạm thật simulator, subject AC target 80%, deadline +200 min; peer DC target 21%, deadline +120 min; snapshot horizon=260 min. Trên từng policy B0/M3a/M3b:

| Policy | Result | Verified | Baseline / candidate | Wall ms (single sample, không benchmark) |
|---|---|---|---|---:|
| B0 | CONFIRMED | 80% +15 min, 1 peer checked | 1 / 3 | 439 |
| M3a | CONFIRMED | 80% +15 min, 1 peer checked | 1 / 3 | 798 |
| M3b | CONFIRMED | 80% +15 min, 1 peer checked | 1 / 3 | 866 |

Hai phương án khác bị loại SUBJECT_MISS; snapshot digest live không đổi trên cả ba policy. Timing chỉ để sanity check, không claim p95. Bộ test Codex có negative real scenario queue peer từ met→miss và verifier reject PEER_REGRESSION.

## 3. Contract đánh giá

| Contract | Verdict phạm vi hiện tại | Evidence / ghi chú |
|---|---|---|
| C01 | PASS | `Booking.with_revised_commitment` deep copy, lần sửa tiếp theo giữ original; effective cho detect/action và no collateral; giữ semantics ledger cũ. |
| C02 | PASS (simulation) | `DualSlaObserver` sample riêng mỗi deadline, real capacity, missing/historical unknown. Không lấy final SOC làm deadline. Actual live historical persistence chưa thuộc G1. |
| C03 | CONDITIONAL | `revise_vehicle_commitment()` live/sandbox chung; tests mã hoá/mapper và physics seed AC/DC/prospective/queued. FR8 upsert cũ có khác behavior khi đạt target; G2 phải thực sự gọi đường đúng (R02), test DB restart và replan. |
| C04 | PREPARED | `_branch_rejection` / evaluator kiểm identity, digest, manifest, policy, horizon, cohort, patch application; fresh approval T2 thuộc G2. |
| C05 | G2 PENDING | Không có approve/apply/persistent consent. |
| C06 | PARTIAL (G3) | Tri-state, desired/minimum, explicit intent, 1 counter-offer candidate; parser/invalidation/chat/confirmation chưa có. |
| C07 | PASS | Unknown, horizon cap, peer unknown fail closed, optimistic bound không dùng xác nhận feasible; explanations caveat. |
| C08 | PASS single bounded subject job | 1 baseline + <=3 candidate rollouts; counteroffer <=1; capacity/dedup thuộc R03. |
| C09 | G4 PENDING | Chưa có B0/B1/B1+/B2 benchmark/real NL accuracy. |
| C10 | G2 REQUIRED | Cooldown 5 min, deterioration 2 kWh chỉ config; no active proposal dedup. G1 không tự persist/emit. |

Prior F01 schema classifier real cabinets + scoped event evidence; F02 Dual-SLA exact deadline; F03 same snapshot baseline/patch + incomplete cohort; F04 explicit insufficient horizon; F05 target <50 deadline-only legal, no blanket floor. Actual tests cover all. F06 explicit revision/persistence partial; F07 resident allowlist and authorization good; F08 signed station deltas separated original/effective. New module remains advisory-only, no booking update during scan.

## 4. Điều kiện phải khóa trước G2 apply hoặc automatic trigger

### R01 — Regression baseline reconciliation (P0 gate integrity, không quy lỗi AI-1)

`tests/test_services/test_counterfactual_foundation.py::test_known_at_t_manifest_excludes_hidden_future_arrivals_and_unannounced_limit_events`, line 624, `dc-res-known.horizon_output_kwh > 0` fails: actual **0.0 kWh**, xe arrived và assigned connector. Đã chạy đúng test trên f067d79 và 7d099f7, fail cùng assertion. Probe reuse fixture chạy `run_sandbox_branch(snap)` và `run_negotiation_baseline(snap)` đều completed với dc-now=21.115 kWh, dc-res-known=0.0, không command block; chưa xác định root cause của policy/allocation. Không tự đổi assertion để pass. Codex hãy chạy đúng test trên private baseline `8e62f8e` và working HEAD, cùng env; nếu cả hai fail, ghi documented pre-existing baseline + nguyên nhân/owner; kiểm AI-1 không tạo regression. Nếu chỉ HEAD fail, sửa nguồn nguyên nhân nhỏ nhất có test. Không rewrite optimizer. `.env.example` và docs check phải xác minh ở P-019 thật, không dựa mirror thiếu.

### R02 — Live revision parity khi giảm target đã đạt (P0 G2 apply)

Các đường dẫn:
- `src/simulator/hybrid_station.py:565–595`: sandbox delegate tới `revise_vehicle_commitment`, finish_if_attained=True.
- `src/simulator/hybrid_station.py:1343–1383`: legacy `_update_present` gọi helper với mặc định finish_if_attained=False.

Probe DC target 80%, sau 10 phút SOC 36.298021%, target mới 36.198021%:
- `upsert_vehicle(visit_of(revised, rt.clock()))`: CHARGING, completed_at=None.
- `revise_sandbox_vehicle`: FINISHED, completed_at=12:10; cùng capacity 21.826 kWh.
Đây không làm verifier read-only sai khi hai nhánh dùng đúng primitive, nhưng G2 dùng nhầm upsert/FR8 sẽ lệch release timer DC và dự báo. Không cần phá legacy FR8 toàn bộ: dùng **`revise_vehicle_commitment`** trong apply G2 và kiểm mọi subsequent event/replan không overwrite trạng thái đã sửa. Nếu refactor upsert, giữ regression FR8 và AI-4.

Probe bổ sung fault: cả hai cổng DC fault, xe đã tích lũy SOC 36.298021% quay lại QUEUED. Candidate giảm target dưới actual SOC được chấp nhận; explicit revision chuyển FINISHED, raw queues_by_zone còn chứa id, public station.state().queue lọc ra, replan hiện tại chạy được. Đây là **điểm cần chứng minh invariant/semantics**, chưa có chứng cứ gây peer regression/crash; không xóa queue entry bừa vì QueueController.advance dùng nó khi rời bãi. Test after fault, restored connector, wait/dispatch, release đúng deadline, restart/snapshot cohorted; nếu raw queue là physical present list, document semantics, đảm bảo output queue/KPI không đếm FINISHED. Test real path G2 và transactional rollback, immutable original persisted/restart, next snapshot not INCONSISTENT_COHORT.

### R03 — Admission/capacity & anti-spam (P0 trước automatic G2 trigger)

Probe `asyncio.gather` 9 calls `negotiate_on_snapshot(snap, same_booking_id)`, cùng snapshot:
- 8 CONFIRMED với 8 proposal_id khác nhau.
- 1 RuntimeError: Counterfactual sandbox branch capacity exhausted (AI-4 cap=8).
- live digest không đổi.
Không phải bug lén ghi DB; G1 là primitive, chưa có coordinator. G2 cần:
- reuse bounded app-owned job infrastructure/AI-4 minute-gate; coalesce in-flight by booking+station+state version, queue/backpressure, typed busy/deferred, cancellation/timeout, no raw exception to UI; ưu tiên live safety/replan.
- durable partial unique active proposal (PROPOSED + APPROVED), idempotent persistence, cooldown=5m, deterioration>=2 kWh, explicit supersede; race tests. Never perform simulation in DB/live locks. Version check at persistence and fresh pair before approval; stale result cannot apply.
- Test >=9 competing jobs and same booking concurrent requests; assert no duplicated active proposal or unhandled error. Budget 1 baseline+<=3 simulations per initial subject job; counteroffer <=1. Do not raise global AI-4 cap to hide issue.

### R04 — Lifecycle and trust boundary (P0 G2)

Keep models frozen/typed, validate status/transition/version and chosen option ownership/membership/patch hash, expired/invalidated checks, no client/LLM provided rollout evidence. G2 persist trusted server-generated proposal/option and select exact patch from storage; enforce explicit resident consent, fresh baseline+patched T2, full peer safety, recheck under booking_lock→decision_lock, durable DB/runtime consistency, failure recovery and no APPLIED on partial failure. See full Gate B in existing plan. Clarify registry/handoff advisory implemented vs apply/NL pending; do not change scope to claim full AI-1. Real PostgreSQL/LLM remains future test where needed.

## 5. Prompt giao tiếp Codex

> Đọc AI1_G0_G1_ACCEPTANCE_REVIEW.md và docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md trong P-019. Tech Lead CONDITIONAL PASS G0/G1 advisory-only, cho phép bắt đầu Gate B (G2). Không rewrite G0/G1 hoặc đổi optimizer/guard/AI-4. Làm việc trên nhánh feature/ai-1-integration thực của P-019, không dùng SHA mirror làm HEAD. Trước hết kiểm R01 trên private baseline 8e62f8e và HEAD, phân loại regression đúng; không đổi test để ép pass. Khi triển khai G2 đóng R02/R03/R04; thêm tests fail-before/green đúng live apply path (already-attained DC & queued after fault), bounded concurrency/dedup, explicit consent, fresh reverify, atomic lifecycle and DB/runtime recovery. Không bật auto-trigger hoặc expose apply khi các điều kiện đó chưa đạt. Chạy full Python regression, OpenAPI, migrations, FE tests/typecheck, docs; ghi actual logs và pending. G2 chỉ PASS khi end-to-end structured approve + live update + durable restart đã được chứng minh. G3/G4 giữ theo plan, G5 defer. Handoff checkpoint; không push/merge tự động.

