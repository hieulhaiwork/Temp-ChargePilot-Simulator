# AI-1 — Gate B (G2) Re-Acceptance / Remediation V1
**Ngày:** 30/11/2026  
**Snapshot:** [246fad42c9279b51590730af95885b39954095ac](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/246fad42c9279b51590730af95885b39954095ac), “Update G2 (fix version 1)”, so với `f664ab6` (G2 lần 1).  
**Spec:** `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md`, `AI1_G0_G1_ACCEPTANCE_REVIEW.md`, `AI1_G2_ACCEPTANCE_REVIEW.md`, v3 C01–C10 / SC-16.  
**Môi trường:** mirror public checkout biệt lập; không assume SHA mirror là HEAD P-019 private, không sửa/push/merge source, không truy cập production DB.

## 1. Quyết định
**CHANGES_REQUIRED có phạm vi rất hẹp — B02, B03, B04 PASS; B01 PASS ACK-loss và reconnect thông thường, chưa PASS recovery khi deadline cũ đã qua.** Giữ toàn bộ implementation hiện tại, không rewrite hoặc mở thêm scope. Gate B chỉ ký PASS khi B01a bên dưới được đóng. NO-GO bật auto-trigger, apply thật, tích hợp G3 end-to-end cho tới khi fix; nếu cần tiết kiệm tiến độ, có thể chuẩn bị parser/intent schema và test đọc-only G3 độc lập, không gắn quyền mutate hay thay đổi code G2. Không cần làm G4/G5 ở vòng này.

## 2. Các finding cũ được xử lý thế nào?
| Finding | Kết quả độc lập | Đánh giá |
|---|---|---|
| B01 / R04 (P0) | Probe Tx2 commit thật rồi raise ConnectionError: API APPLIED, DB proposal APPLIED, revision applied, simulator deadline=215, DB deadline=215, recovery flag false; next snapshot OK. Case reconnect chưa qua deadline có test. | PASS cho case gốc; B01a bên dưới còn mở. |
| B02 / R03 | Thêm DC peer 21%, deadline 2h: shortfall subject 0.144666667 kWh giữ nguyên; DEFERRED_COOLDOWN, cùng proposal ID, 1 notification. | PASS; subject-only fingerprint, không dùng global booking_version để supersede. |
| B03 / R03 | Inject clock advance giữa scan và persist: live version 12→13; DEFERRED_STALE, persisted=0. | PASS; lock booking→decision; recheck as_of/version/subject/safety ngay trước persist; CAS expiry/supersede. |
| B04 / C05 | Pydantic từ chối thiếu hash (missing); ResidentOption trả đúng hash. Under-lock check và historical replay được test. | PASS; OpenAPI/TS đồng bộ, exact server-stored patch. |

**Kiến trúc:** 14 tệp thay đổi (1.768 dòng thêm, 168 bỏ, gồm report/tests), không sửa Optimizer/Global Guard/Unified Core kernel hoặc search/verifier AI-4. Tăng thêm 12 ca regression G2 B01–B04, không sửa/nới assertion AI-4 R01. Giữ single-worker, bounded job, fresh paired T2 verification, consent và original SLA. AI Value không giảm.

## 3. B01a — P0 Gate B • delayed recovery khi deadline ban đầu đi qua
### Bằng chứng kiểm thử độc lập
Dùng real HybridStation + SQLite tạm (sau đó lặp lại trên PostgreSQL 16.2, cùng kết quả), B0, AC subject target 80%, deadline 200 phút, shortfall 0.144666667 kWh. Scanner sinh verified option +15 phút (deadline 215). Inject lỗi Tx2 **trước commit**, sau đó khiến repository.get_negotiation_proposal không truy cập được khi kiểm durable state (DB outage có kiểm soát). Approval trả DATABASE_UNAVAILABLE, không tuyên bố APPLIED hoặc rolled back, negotiation bị block — đây là đúng.

Trong khi DB unavailable, simulator clock vẫn tiến (core không bị block). Tiến tới phút 201 (1 phút qua deadline cũ; vẫn trước deadline 215 đang ghi trong simulator). Khôi phục DB, gọi `reconcile_pending_negotiations(rt)` hai lần:

```
ACTION_ERROR database_unavailable ... trạng thái chưa xác định ...
BEFORE_TIME 0 215
AFTER_TIME 201 215 FINISHED
RECONCILE_ERROR ValueError Revised departure must follow current time and arrival
RECONCILE_ERROR ValueError Revised departure must follow current time and arrival
DURABLE approved recovery_pending ... LIVE 200 215 BLOCKED True PENDING 1
SNAPSHOT_FAIL SnapshotNotReadyError inconsistent_cohort: Booking commitments and physical sessions disagree
```

Tức là dù DB đã trở lại, runtime giữ deadline 215, booking durable deadline 200, proposal APPROVED, revision recovery_pending, barrier chặn cả trạm, AI-4 không capture snapshot được. Retrying không tự chữa lỗi. Đây là controlled fault injection + clock advance, không khẳng định sự cố production đã xảy ra. Với SIM_TIME_SCALE tăng tốc (60 = 1 phút thật/1 giờ mô phỏng) hoặc approve sát deadline, outage ngắn cũng có thể chạm boundary này.

### Root cause
`src/services/copilot/negotiation_lifecycle.py:206–246` — `_sync_runtime_to_durable_booking` chỉ restore exact seed nếu state_version chưa đổi; nếu thời gian tiến, dùng `revise_vehicle_commitment` để đồng bộ commitment durable. Nhưng `src/simulator/hybrid_station.py:574–596` có guard hợp lệ: không cho revise về deadline <= now hoặc session đã DEPARTED (không sửa guard!). Khi deadline durable đã qua, sync raise ValueError **trước** khi CAS compensation/pending clear, nên `reconcile_pending_negotiations` (743–925) lặp lỗi vô hạn. Test `test_b01_precommit_tx2_outage_then_reconnect_reconciles_to_apply_failed_and_reverts_runtime` reconnect ngay, chưa tiến đồng hồ.

### Hướng sửa hẹp, giữ safety/semantics
1. Branch reconciliation theo trạng thái *thực* tại thời điểm reconnect: durable state, booking status, session status, now, deadline cũ/mới. Rollback seed chỉ khi state_version còn đúng. Không rewind thời gian, SOC, lịch sử vật lý hoặc toàn trạm đã tiến; không resurrect DEPARTED. Không nới guard `revise_vehicle_commitment`.
2. Nếu xác nhận Tx2 chưa commit và deadline durable còn tương lai, đồng bộ bằng shared revision primitive như hiện nay. Nếu deadline đã qua, settle booking/physical session theo đường hết hạn/rời bãi/official control loop hiện hữu, không gọi revise với deadline quá khứ. Cùng attempt CAS -> APPLY_FAILED + rolled_back (nghĩa là revision không commit, không giả vờ hoàn tác kWh đã cấp). Audit/traces ghi reason và thời điểm recovery thật. Không tự kéo dài original hoặc ghi APPLIED để thoát barrier. Không set kW trực tiếp.
3. Nếu Tx2 thực sự committed nhưng đã qua deadline tại reconnect, giữ APPLIED & revision applied, settle terminal đúng theo durable booking/observed physical state. Khi DB quay lại và sau settle, booking/runtime consistency phải được khẳng định trước clear barrier; nếu không thể đối chiếu, typed unresolved và đường xử lý rõ (không retry vô hạn ValueError). Nếu có FR8/cancel tương tác cùng affected booking trong recovery, chọn cách không ghi đè quyết định mới; test tối thiểu trên single-worker.
4. Tests RED→GREEN: (a) precommit outage + clock advance trước deadline, chính deadline, qua deadline; (b) precommit outage + session đã departed, DC đạt target/nhả cổng nếu phù hợp; (c) committed ACK-loss + clock advance qua deadline; (d) same idem key after recovery, đúng outcome và không double revision/events. Assert other bookings/physics time monotonic, next snapshot OK (cohort consistent), no permanent negotiation block, original SLA immutable, replan/Guard official. REUSE tests G2 hiện có, giữ code thay đổi nhỏ.

### Ví dụ regression fixture (adapt từ test hiện tại)
```python
# Sau setup giống test_b01_precommit_tx2_outage_then_reconnect...
# Inject precommit before Tx2 + get_negotiation_proposal failure.
with pytest.raises(DomainError):
    await approve_proposal(..., idempotency_key="delay-recovery")
assert rt.negotiation_recovery_blocked
# Advance clock until now > original deadline but now < revised deadline.
for _ in range(201):
    rt.advance_clock(minutes=1)
# Restore actual DB functions.
monkeypatch.undo()
await reconcile_pending_negotiations(rt)
# Durable result must be APPLY_FAILED and rolled_back, no block;
# verify terminal booking/physical state, no fake rewind, and capture_atomic_snapshot succeeds.
```

## 4. Các giới hạn / follow-up không mở rộng scope
- **PostgreSQL:** Gemini chưa chạy được trên máy P-019. Reviewer dựng PostgreSQL 16.2 thực, loopback và DB test riêng. Alembic upgrade head→downgrade 0004→upgrade head PASS; G2 lifecycle + repository 51/51 PASS. Đây là engine compatibility/correctness tại môi trường local, không chứng minh Neon production availability hay CI/staging load; vẫn giữ CI PostgreSQL trước production. Không đưa package pgserver hoặc test DB vào dependency của project.
- **Single-worker:** đúng ADR và Dockerfile --workers 1, phù hợp MVP. Không yêu cầu Redis/distributed lock. Nếu đổi số worker thì phải review riêng.
- **R01:** chạy SciPy 1.18.1 (không sửa optimizer/AI-4 test); pin/ghi version ở CI để tránh khác biệt LP tie-breaking. 1.17.0 vẫn có failure đã biết.
- **Auto-trigger:** false là đúng. Có một follow-up trước khi thực sự bật: nếu startup recovery fail và hook bị set None, khi recovery thành công trong run_forever chưa thấy hook được cài lại (src/main.py:41–61, control_loop.py:209+). Đây là review tĩnh, chưa phải lỗi auto-trigger đang chạy (feature disabled); kiểm thử recovery→hook reattachment khi bật, không cần mở flag trong remediation.
- G3 NL/chat/UI pending, G4 ablation/holdout pending, G5 deferred; không coi là khuyết điểm Gate B.

## 5. Kết quả kiểm thử độc lập
| Kiểm tra | Kết quả |
|---|---|
| Full `pytest tests src/simulator/tests -q -rs` (SciPy 1.18.1, ev2gym 2.0.0; bỏ proxy cho test offline) | **1.102 passed, 8 skipped, 0 failed trong 221.60s**. R01 PASS; xác minh độc lập claim Gemini, một lần chạy duy nhất. |
| PostgreSQL 16.2 thực: `TEST_DATABASE_URL=... pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_repository.py -q` | **51 passed**, 50.47s. Tập test lặp trên engine khác, không cộng vào full count. |
| PostgreSQL Alembic upgrade→downgrade 0004→upgrade head | PASS, head 0005. |
| Independent B01 ACK-loss / B02 / B03 / B04 | 4/4 case gốc đã khắc phục; probe B01a delayed recovery FAIL trên cả SQLite và PostgreSQL. |
| FE Vitest | **66/66 PASS** (18 test files). |
| FE typecheck | PASS. |
| Ruff check / format | PASS, 262 file. |
| OpenAPI snapshot | PASS. |
| Docs | 50 md / 131 internal links; thiếu .env.example trong mirror do export exclusion, ghi limitation thay vì quy regression. |

Không chạy FE build/lint hoặc LLM live; không truy cập private P-019, staging Neon hoặc production. B01a được tái hiện trên hai engine bằng fault injection có kiểm soát; không tuyên bố đã xảy ra ngoài môi trường thử nghiệm.

## 6. Prompt giao Gemini
Đọc file này và review G2 lần 1 tại docs/ai1. Chỉ đóng B01a (delayed recovery qua deadline), không rewrite B02–B04 đã PASS, không đổi Optimizer/Guard/AI-4/core hoặc nới validation. Tạo test RED theo real simulator/DB với clock advance, fix các trạng thái thời gian/terminal bằng đường chính thức hiện hữu. Test trên P-019, branch feature/ai-1-integration; không assume SHA mirror là HEAD. Nếu cần mở rộng shared primitive, chứng minh phạm vi nhỏ và backward compatibility; không xử lý bằng cách reset cả station, fake APPLIED hoặc skip snapshot validator. Giữ auto_trigger_enabled=false; chưa nối G3 vào apply. Chạy full Python tests + simulator, PostgreSQL CI/staging nếu sẵn có, Ruff/OpenAPI/FE/docs; handoff evidence và limitations. Không push/merge tự động. Chỉ xin nghiệm thu Gate B sau khi test delayed recovery PASS.
