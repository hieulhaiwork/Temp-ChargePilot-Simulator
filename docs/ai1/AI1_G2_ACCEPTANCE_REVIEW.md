# AI-1 Gate B (G2) — Independent Tech Lead Acceptance Review
**Ngày:** 30/11/2026  
**Snapshot được nghiệm thu:** `hieulhaiwork/Temp-ChargePilot-Simulator@f664ab6eebb832baffc04cb8bf7c35a7227c701e` (Upload G2 AI-1); so với G0/G1 mirror `f067d7965341f3cf18fb2808b6efa786ca460230`.  
**Contract:** `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` (plan v3 C01–C10 / SC-16 Hướng 1), `docs/ai1/AI1_G0_G1_ACCEPTANCE_REVIEW.md` (R01–R04), `docs/handoff/HANDOFF.md`. Không giả định SHA mirror là HEAD của P-019 private. Review đọc và chạy trên bản checkout biệt lập với DB SQLite tạm; không sửa source hoặc push/merge.

## 1. Quyết định
**CHANGES_REQUIRED — G2 gần hoàn thành, nhưng NO-GO Gate C (G3 tích hợp apply/chat) và NO-GO mở auto-trigger/merge để sử dụng thật.** GO sửa G2 có phạm vi hẹp; giữ toàn bộ kiến trúc và G0/G1 advisory đã nghiệm thu. Không cần code lại AI-1. Không yêu cầu G3/G4/G5 để pass G2. Điểm chặn là R04 durable consistency khi kết quả DB commit không xác định; R03 stale persist và anti-spam. C05 hash contract chưa đủ cho G3 structured action.

## 2. Những điểm đạt
- Migration additive 0005: proposal, consent và vehicle_revision, partial unique index một PROPOSED/APPROVED trên booking; index idempotency, migration forward/back. Repository lưu original/effective bất biến theo mapper cũ, không tạo bản sao booking state.
- Coordinator single worker, queue tối đa 8, retained 64; coalesce theo station/booking/version; deferred typed khi busy/safety, cancel job. Test 9 same booking và 10 competing bookings thực tế. Không tăng số rollout trên một subject; còn thiếu tính đúng ở persistence boundary/cooldown (B02/B03).
- Approval paths: role resident, owner/station 404, confirm True, TTL/version/option membership, server-selected patch/internal hash check, idempotency, status. Reverify baseline và patch trên cùng snapshot T2 mới, không giữ khóa khi rollout, đối chiếu versions/consent dưới booking_lock → decision_lock. G0/G1 verifier vẫn reject peer regression/unknown/còn conflict không thực.
- Live apply dùng `HybridStation.revise_vehicle_commitment`, không FR8 upsert nhầm. Queue raw giữ unplugged-present để rời bãi được; public/admission/planning lọc QUEUED. Tests attained DC, fault quay về QUEUED → FINISHED → dispatch/departure. Replan qua control_loop/Global Guard. E2E B0/M3a/M3b: original giữ nguyên, revised effective MET, peer không bị xấu; fresh snapshot/hydrate DB pass trong fixture. Restart simulator theo semantics hiện hữu (không khẳng định phục hồi toàn bộ lịch sử vật lý).
- 2-stage Tx1 (APPROVED + consent + pending revision), Tx2 (booking + APPLIED + applied revision). Các test ordinary pre-commit DB failure, simulator failure và pending recovery pass, nhưng chưa thử ambiguous commit.
- Resident/operator projection/API typed, OpenAPI và TS đồng bộ. Default `auto_trigger_enabled: false` là đúng khi chưa nghiệm thu. Khi false, API chỉ đọc/decide proposal có sẵn; chưa phải một demo tự phát hiện hoàn chỉnh. Không coi NL/structured UI chưa triển khai là lỗi G2.
- Không đổi optimizer/Guard/core kernel/LLM workflow; giữ shared AI-4. Thiết kế AI Value còn nguyên: dự báo conflict, tìm concession, mô phỏng paired chứng minh no-collateral rồi xin consent; không chỉ là CRUD hoặc chatbot.

## 3. Findings phải đóng
### B01 — P0 • R04/C03/C05: ambiguous Tx2 commit gây APPLIED sai với runtime
**Evidence độc lập (real simulator + real SQLite; fault injection mô phỏng mất ACK sau DB commit):**
1. Tạo AC booking 80%, hạn 200 phút, B0. Replan & coordinator scan xác nhận conflict (shortfall 0.144666667 kWh), hai option; chọn gia hạn 15 phút.
2. Wrap `repository.complete_negotiation_apply`: gọi hàm thật (commit thành công) rồi raise `ConnectionError("connection lost after DB transaction committed")`.
3. Gọi `approve_proposal` đúng resident, exact version/option/hash, confirm, idem key.
4. Kết quả API `database_unavailable`; DB deadline 215 phút / SoC 80%, proposal **APPLIED**, recovery_required=False, revision **rolled_back**; simulator vẫn deadline 200 phút / 80%. `capture_atomic_snapshot(rt, horizon_minutes=260)` → `SnapshotNotReadyError INCONSISTENT_COHORT`.

**Root cause:** `src/services/copilot/negotiation_lifecycle.py:1063–1078` bắt mọi exception Tx2 và restore simulator trước khi phân biệt commit đã thành công/chưa. `src/services/repository.py:1026–1045`: fail_negotiation_apply chỉ UPDATE proposal nếu APPROVED nhưng không kiểm rowcount, vẫn merge revision rolled_back khi CAS miss (proposal đã APPLIED). Recovery chỉ query recovery_required nên trường hợp trên bị bỏ sót. Đây là lỗi thực nghiệm, không phải chỉ ý kiến về style; fault injection không có nghĩa đã quan sát lỗi kết nối thật trên Neon.

**Remediation tối thiểu:**
- Khi Tx2 error, kiểm tra durable state bằng session mới (proposal/booking/revision/consent cùng attempt); nếu xác nhận đã commit, giữ hoặc hydrate runtime theo durable revised state, cập nhật booking_version, enqueue replan/event đúng một lần, trả kết quả nhất quán/idempotent. Nếu xác nhận chưa commit, restore pre-state và CAS compensation đúng attempt. Nếu DB không truy cập được hoặc dữ liệu mâu thuẫn, trạng thái unresolved/recovery phải fail closed, không tuyên bố đã hoàn tác hay APPLIED; chặn negotiation/apply bị ảnh hưởng, đảm bảo safety core vẫn vận hành và reconcile ngay khi DB trở lại. Không làm distributed transaction mới.
- `fail_negotiation_apply` chỉ đổi revision khi CAS chuyển đúng proposal APPROVED & đúng revision attempt thành công; nếu rowcount != 1 đọc trạng thái và không overwrite terminal record. Kiểm recovery path, kể cả startup lỗi (hiện startup catch-log rồi vẫn khởi động background; không mở negotiation khi recovery chưa được xác nhận).
- RED→GREEN: post-commit ACK-loss test như trên; pre-commit fail existing; DB unavailable during reconciliation + later reconnect; retry same key, no double revision, no false APPLIED/rolled_back, next snapshot OK; runtime version/guard replan nhất quán. Crash trước Tx2 khi live đã đổi và restart from DB old cũng phải giữ invariants. Không dùng shortcut sửa snapshot validator để bỏ qua mismatch.

### B02 — P1 • R03/C10: cooldown bypass do dùng station-global booking_version
**Evidence độc lập:** cùng AC booking fixture, first scan confirmed, shortfall 0.144666667. Tạo booking DC khác (2h, target 21%), replan, rescan ngay, không tịnh tiến station clock. Shortfall subject vẫn 0.144666667 (deterioration = 0); code tạo proposal ID mới, old SUPERSEDED; resident có **2 notifications** trong cùng cooldown window.
**Root cause:** `src/services/repository.py:776–805`, commitment_changed dùng provenance.booking_version (global tập booking của cả trạm). Mọi booking create/change/cancel có thể coi là commitment_changed của subject, bỏ 5 phút/2kWh. Không nới ngưỡng, không bỏ version guard cho freshness.
**Fix:** so sánh fingerprint/revision của chính booking subject (effective target/deadline + relevant consent/constraints; không dùng global version để kích supersede), severity delta >= 2 kWh là escalation; vẫn kiểm global booking/state version để discard stale kết quả. Phân biệt invalidation do thay đổi subject với notification throttling; chỉ emit khi durable transition thật. Test unrelated booking create/edit/cancel với unchanged shortfall → một active, giữ version, một notification; >=2 kWh và thay đổi thực subject vẫn supersede; cooldown expiry và active APPROVED vẫn block.

### B03 — P1 • R03/C10: check-then-persist có cửa sổ stale
**Evidence độc lập:** wrap `scan_and_propose_negotiations` (gọi thật) rồi inject advance_clock(1 minute) ngay khi coordinator gọi repository.get_booking, sau version check và trước persist. Evidence thời điểm 20:00, state_version=4; live tiến 20:01, version=5. Coordinator trả CONFIRMED, một proposal được persisted dù snapshot stale. Đây là controlled interleaving tương đương một read thread sync clock, không phải benchmark xác suất race.
**Root cause:** `negotiation_lifecycle.py:390–419`: kiểm safety/version trước các lần đọc/ghi DB nhưng không lock đồng bộ tại persistence boundary. Read-driven physics có thread riêng; get_booking có thể chờ network. Fresh T2 bảo vệ apply nhưng không bảo vệ publication/notification.
**Fix:** ngắn gọn dùng canonical booking_lock → decision_lock (pauses read-driven clock) ở final version/safety/as_of recheck + persisted transition; validate authoritative booking/consent; không giữ lock khi rollout/notify. Kiểm CAS status/version ở repository cho expire/supersede, không stale ORM write ghi đè terminal; nếu DB CAS miss thì typed stale/deferred. Test interleaving, no persisted proposal/no notification; regression no starvation/lock order/deadlock. Không sửa AI-4 solver hoặc snapshot semantics.

### B04 — P1 contract • C05: REST hash không thực sự được confirm từ client
`NegotiationApprovalRequest.patch_sha256: Sha256 | None = None` (`src/models/negotiation.py:413–418`), `ResidentOption` không có hash; `approve_proposal:828–832` chỉ so client hash nếu có. Probe thiếu hash vẫn APPLIED. Existing option_id đã gắn digest snapshot + patch hash, version checked và server lấy patch từ storage: **không phát hiện consent bypass hoặc tự sửa patch**. Tuy nhiên v3/Gate B yêu cầu exact version/option/hash, và G3 sẽ dựa vào structured card. Thêm hash (không lộ peer/private provenance) vào resident option projection, yêu cầu field hash trong approval, recheck dưới lock; cập nhật OpenAPI/TS + REST tests missing/null/wrong/correct. Nếu muốn bỏ client hash do option_id đã cryptographically bind, phải xin Tech Lead duyệt thay đổi contract, không làm ngầm. Giữ một approval service. Cùng contract Idempotency-Key UI/chat; đảm bảo fingerprint bao gồm các field có ý nghĩa, phân biệt historical replay với current booking nếu có revision sau đó.

## 4. R01–R04 / C01–C10
| Điều kiện | Verdict |
|---|---|
| R01 baseline | PASS trên SciPy 1.18.1 tại mirror; failure trên 1.17.0 quan sát trước, không quy lỗi AI-1; môi trường requirements >=1.11 nên pin/version evidence và fixture tránh LP tie-break riêng nếu cần, không sửa AI-4 test để ép pass. |
| R02 parity | PASS scope G2 fixture E2E (including DC attained/fault queue, DB hydrate). |
| R03 bounded/anti-spam | PARTIAL: bounded/coalescing pass; B02/B03 cần đóng. |
| R04 safe apply | PARTIAL/FAIL gate: consent + paired verification normal path pass, B01 P0 và B04 fail contract. |
| C01, C02, C07 | Giữ G0/G1 scope; original/effective, true deadline evidence, cohort. |
| C03, C04, C05 | C04 good fresh pair; C03/C05 blocked B01/B04. |
| C08, C10 | Bounded work đạt cơ bản; C10 thiếu cooldown/stale. |
| C06, C09 | NL/metrics holdout/ablation thuộc G3/G4; deferred theo plan. |

## 5. Kết quả test độc lập
| Kiểm tra | Kết quả độc lập |
|---|---|
| `pytest tests/ -q` (SciPy 1.17.0, ev2gym 2.0.0, proxies unset) | 909 passed, 8 skipped, 1 failed, 175.06s. Chỉ failure R01 known-at-T (dc-res-known 0 kWh), như snapshot G1 trước. |
| R01 exact node trên SciPy 1.18.1 | 1 passed (0.54s); không sửa test. |
| `pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_db/test_migrations.py -q` (SciPy 1.18.1) | 35 passed (27.12s), tập con — không cộng vào số full backend. |
| `pytest src/simulator/tests -q` (SciPy 1.18.1) | 180 passed (10.83s). |
| Ruff check / format | PASS; 262 files formatted. |
| OpenAPI export --check | PASS. |
| Frontend Vitest | 65/66 lần đầu (một test chat timing); rerun 66/66 (18 files); không thấy diff chat test. |
| Frontend typecheck | PASS (npm run typecheck, next typegen + tsc). |
| Docs | 50 md, 131 links; thiếu .env.example trong mirror, cùng limitation G1. Handoff báo file tồn tại tại P-019. |
| Offline eval | 55 inputs hợp lệ + dataset thresholds pass; không phải thực nghiệm accuracy LLM. |
| Independent probes | B01 inconsistent cohort, B02 duplicate notification dù delta 0, B03 stale persisted, B04 thiếu hash vẫn apply. |

Handoff Gemini báo 1.090 pass + 8 skip trên private export với SciPy 1.18.1. Chưa chạy full suite độc lập trên đúng version ấy: test backend 909 pass + 1 fail tại 1.17.0, failure rerun 1.18.1 pass, simulator 180 pass riêng. Không cộng các test overlap như một lần full xanh 1.090/1.090. Không xác minh production PostgreSQL, frontend build/lint hoặc NL accuracy trong đợt này.

## 6. Prompt bàn giao Gemini (chỉ remediation G2)
Bạn là senior implementation engineer của ChargePilot. Làm trực tiếp trên workspace P-019, nhánh feature/ai-1-integration thực, không assume SHA mirror là HEAD. Đọc toàn bộ file này và hai tài liệu contract trong mục đầu, AGENTS.md/HANDOFF.md. Tech Lead đánh giá CHANGES_REQUIRED G2; không bắt đầu G3 hay mở auto-trigger trước re-accept. Giữ phần Gemini đã làm đúng. Tạo regression RED trước, fix B01→B02→B03→B04, phạm vi nhỏ nhất có thể; giữ lock hierarchy, database authoritative, exact consent và shared AI-4 verification. Chỉ sửa optimizer/guard/core nếu có bằng chứng regression riêng và Tech Lead duyệt; không duplicate services hoặc nới safety. Chạy đầy đủ tests backend + simulator, migration, Ruff, OpenAPI/gen TS, typecheck, frontend tests, docs. Thu lại logs và provenance SciPy/HiGHS, bằng chứng độc lập từng negative test, cả SQLite và PostgreSQL CI/test DB nếu có (không chạm production DB). Handoff ghi rõ giới hạn; không push/merge tự động. Gate B PASS khi B01–B04 đóng với bằng chứng; sau đó mới xin GO G3 theo v3.

**Scope/limitations:** review mirror only; không truy cập private P-019, Neon production, LLM API hoặc test thật phần NL. Không sửa code trong đợt nghiệm thu. Kết quả fault injection là thử nghiệm controlled trên DB cục bộ; không khẳng định lỗi đã xảy ra production.
