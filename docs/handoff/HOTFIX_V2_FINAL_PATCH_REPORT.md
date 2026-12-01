# ChargePilot P-019 — Hotfix V2 Final Patch Report (AI-1 G3 Clause-Scoped Negation)

- **Ngày thực hiện:** 2026-12-01
- **Người thực hiện:** Antigravity (Senior AI/Software Engineer — tiếp quản phần còn lại của Hotfix V2 từ Codex)
- **Trạng thái bàn giao:** `HANDOFF_READY` (đã nhả khoá chỉnh sửa tại [HANDOFF.md](HANDOFF.md) §1.9, chờ Tech Lead nghiệm thu cuối cùng để đóng Hotfix V2)
- **Branch / Worktree:** `review/develop-fix-bug-ai` (`/home/lehieu/Projects/P-019-after-Lam-fix-bug`)
- **Base SHA chính thức (P-019):** `4ef837044ddbe496a97ad02d15c11d66f8b9fb5c` (`4ef8370`) + working tree Hotfix V2 chưa commit của Codex (lưu ý: SHA trên mirror nghiệm thu của Tech Lead là `f36cda965319fcf980dcefe63cfcecb1df4942df`; không checkout/reset theo SHA mirror; không tự commit/push/merge/rebase)

---

## 1. Nguyên nhân gốc của lỗi P1

Tech Lead đã xác minh 1 lỗi P1 functional correctness cuối cùng còn lại trong AI-1 G3 (`src/services/copilot/negotiation_nl.py`): phạm vi phủ định trong mệnh đề tự nhiên chưa được nhận diện đầy đủ khi có trợ từ/động từ tình thái hoặc cụm danh/động từ chen giữa từ phủ định và động từ nhượng bộ.

Cụ thể, trong bản Hotfix V2 trước bản vá này:
1. `_REFUSAL_PREFIX` chỉ cho phép một danh sách ngắn cố định các từ chen giữa từ phủ định (`không`, `don't`, `từ chối`, ...) và động từ nhượng bộ (`lùi`, `muộn`, `giảm`, ...). Do đó:
   - `"Tôi không muốn phải lùi tới 07:30"` và `"Tôi không chấp nhận việc phải lùi tới 07:30"` có từ `phải` chen trước `lùi` → không khớp `_REFUSAL_PREFIX` và `_DEADLINE_REFUSE_RE`.
   - `"Tôi không muốn nhận xe muộn tới 07:30"` có cụm `nhận xe` chen giữa `không muốn` và `muộn` → không khớp `_DEADLINE_REFUSE_RE`.
   - `"Tôi không muốn phải giảm xuống 50%"` có `phải` chen giữa `không muốn` và `giảm` → không khớp `_NEGATED_SOC_REFUSE_RE`, `_NEGATED_SOC_ACCEPT_RE` và `_SOC_REFUSE_RE`.
2. Hậu quả kéo theo ở cả nhánh deterministic và nhánh LLM grounding (`_validate_and_harden_parsed`):
   - Với các câu từ chối deadline nêu trên: `_classify_deadline_role` không thấy tín hiệu từ chối nên phân loại `07:30` là `"confirmed"` (từ `lùi`/`tới`) → suy diễn sai `allow_deadline_extension=True`.
   - Với `"Tôi không muốn phải giảm xuống 50%"`: `blocked_soc_spans` không che được mệnh đề từ chối, nên `_DESIRED_SOC_RE` trích xuất `50.0` làm `positive_desired_soc` → cả nhánh deterministic lẫn nhánh grounding LLM (khi LLM trả `allow_target_soc_reduction=True, desired_target_soc_pct=50.0`) đều chấp nhận và chạy 1 candidate rollout tạo phương án `50%` (`status=option_verified`, `proposal_version: 1 -> 2`), dù chưa tự apply booking (`applied=False`, `actual_booking_soc=80%`).
3. Ngoài ra, trên nhánh grounding LLM, `_validate_and_harden_parsed` chưa ép `requires_clarification=True` nếu LLM trả `COUNTER_OFFER` với thuần phủ định (`allow_deadline_extension != True` và `allow_target_soc_reduction != True`) nhưng quên đặt `requires_clarification=True`, và chưa khóa cứng trường hợp LLM bỏ sót `allow_*=False` khi văn bản gốc có phủ định tường minh ở chiều đó.

---

## 2. Giải pháp và phạm vi từng tệp thay đổi

Giải pháp dùng cơ chế **clause-level scoped negation** dùng chung cho cả parser tất định (`deterministic_parse_counter_offer`) và kiểm chứng grounding LLM (`_validate_and_harden_parsed`) thông qua nguồn bằng chứng duy nhất `_extract_raw_evidence`:

1. **Che chắn giới hạn âm hợp lệ trước khi xét phủ định (`_mask_non_refusal_negatives`):**
   - Tách câu thành các mệnh đề độc lập theo dấu câu và liên từ đối lập (`_iter_clause_spans` dùng `_CLAUSE_SPLIT_RE`).
   - Trong từng mệnh đề, chỉ che phần **toán tử giới hạn hợp lệ** (bằng khoảng trắng cùng độ dài, vẫn giữ nguyên con số/mốc giờ để phủ định kép vẫn bắt được):
     - Giới hạn sàn pin hợp lệ: `không dưới/thấp hơn/ít hơn/nhỏ hơn`, `no less than`, `not below/under/lower than/less than` khi đứng sát sau bởi `%`.
     - Giới hạn trần trễ tương đối hợp lệ: `không quá/hơn`, `no more than`, `not more than` khi đứng sát sau bởi thời lượng (`phút`/`giờ`/`tiếng`/`min`/`hours`).
     - Giới hạn trần giờ hợp lệ: `không muộn/trễ/chậm hơn`, `không quá`, `no later than`, `not later than` khi đứng sát sau bởi mốc giờ/ngày.
     - Thành ngữ mơ hồ/lịch sự không mang nghĩa từ chối: `không nhất thiết đầy/đủ`, `không sao`, `không vấn đề`, `no problem/issue/worries`, và thứ tự `no. <số>`.
     - Hạt nghi vấn cuối câu hỏi yes/no: `(được|khả thi|ổn|kịp) không?`.
2. **Phát hiện phủ định theo phạm vi mệnh đề (`_has_scoped_negation`, `_clause_has_deadline_refusal`, `_clause_has_soc_refusal`, `_clause_has_rejected_soc_value`):**
   - Trong bản mệnh đề đã che giới hạn hợp lệ (`scoped`), phát hiện tín hiệu phủ định (`_CLAUSE_NEGATION_CUE_RE`) đứng trước tín hiệu chiều deadline (`_CLAUSE_DEADLINE_CUE_RE`) hoặc chiều giảm pin (`_CLAUSE_SOC_REDUCTION_CUE_RE`), hoặc vị ngữ phủ định đứng sau (`_POSTPOSED_NEGATION_RE`, vd. `"Lùi tới 07:30 là không được"`, `"Giảm xuống 50% là không chấp nhận được"`).
   - Giữ phân biệt sạch giữa **từ chối chiều giảm pin** (`_clause_has_soc_refusal` → `explicit_soc_refusal=True`, `allow_target_soc_reduction=False`, hợp lệ hoá invalidation các option giảm pin xung đột) và **từ chối riêng một con số % đứng trơ** (`_clause_has_rejected_soc_value`, vd. `"Không chấp nhận 50%"` → `allow_target_soc_reduction=None`, `requires_clarification=True`, bảo toàn hành vi C02a).
   - Không gom từ chối đơn chiều (`explicit_deadline_refusal ^ explicit_soc_refusal`) thành `REJECT_ALL` nếu người dùng không dùng cụm từ chối toàn bộ tường minh.
3. **Siết grounding thống nhất cho nhánh LLM (`_validate_and_harden_parsed`):**
   - Mọi output của LLM cố gắng đặt `allow_deadline_extension=True` hoặc `allow_target_soc_reduction=True` trái với phủ định đã trích xuất từ văn bản gốc đều fail-closed về `_ungrounded_clarify(...)` với `0` rollout và `0` thay đổi proposal/booking.
   - Bảo toàn phủ định tường minh ở chiều còn lại nếu LLM bỏ trống (`None`), và bắt buộc `requires_clarification=True` nếu `COUNTER_OFFER` không chứa bất kỳ nhượng bộ dương nào để đảm bảo không bao giờ chạy rollout trái ý định.

### Phạm vi tệp thay đổi trong bản vá cuối này

Chỉ chạm đúng 2 tệp mã/kiểm thử và 2 tệp tài liệu bàn giao:

| Tệp | Thay đổi |
|---|---|
| `src/services/copilot/negotiation_nl.py` | Bổ sung clause-level masking & scoped negation helpers (`_iter_clause_spans`, `_mask_non_refusal_negatives`, `_has_scoped_negation`, `_clause_has_deadline_refusal`, `_clause_has_soc_refusal`, `_clause_has_rejected_soc_value`), nối vào `_classify_deadline_role`, `_extract_raw_evidence`, `_validate_and_harden_parsed`, mở rộng `_DEADLINE_EXPLICIT_LATEST_CUE_RE` cho `không muộn/trễ/chậm hơn` / `no later than`. |
| `tests/test_services/test_ai1_g3_negotiation_nl.py` | Bổ sung 24 regression tests mới (phủ 4 câu Tech Lead, biến thể Việt/Anh/mixed, giới hạn âm hợp lệ `không quá`/`không dưới`, đa mệnh đề độc lập, mock LLM sai chiều, và integration thực trên simulator + SQLite với booking 80% & câu từ chối giảm xuống 50% + kiểm chứng DB consent/revision). |
| `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md` | Báo cáo bàn giao bản vá cuối Hotfix V2 (tệp này). |
| `docs/handoff/HANDOFF.md` | Cập nhật checkpoint §1.2, §1.3, §1.4, §1.8, §1.9 (nhận và nhả khoá), §1.10, §1.11 về trạng thái `HANDOFF_READY`. |

---

## 3. Kết quả RED trước sửa và GREEN sau sửa

Môi trường kiểm chứng: Python `3.12.3` (`/home/lehieu/Projects/P-019/.simulator/bin/python`), SQLite `3.45.1`, SciPy `1.18.1` (HiGHS `1.12.0`), NumPy `2.4.6`, EV2Gym `2.0.0`, Pydantic `2.14.3`, SQLAlchemy `2.1.9`, FastAPI `0.163.2`, pytest `9.2.0`, `OPENAI_API_KEY=""` (không gọi API trả phí / không đụng DB production).

### 3.1. RED trước khi sửa `src/services/copilot/negotiation_nl.py`

1. Chạy bộ 24 regression test mới trước khi sửa code production:
   - Lệnh: `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "hotfix_v2" -v --tb=short`
   - Kết quả: **`14 failed, 10 passed, 32 deselected in 2.01s`**
   - Tái hiện chính xác cả 4 câu lỗi của Tech Lead (`"Tôi không muốn phải lùi tới 07:30"`, `"Tôi không chấp nhận việc phải lùi tới 07:30"`, `"Tôi không muốn nhận xe muộn tới 07:30"`, `"Tôi không muốn phải giảm xuống 50%"`), biến thể đa mệnh đề (`"Tôi không muốn phải lùi tới 07:30, nhưng giảm còn 75% được"` bị suy diễn `allow_deadline_extension=True`), và các biến thể Việt/Anh/mixed.
2. Tái hiện riêng integration trên simulator + SQLite thực với booking 80% và `"Tôi không muốn phải giảm xuống 50%"` (nhánh mock LLM trả `desired_target_soc_pct=50.0, allow_target_soc_reduction=True` và nhánh offline):
   - Lệnh: `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "hotfix_v2_real_simulator" -v --tb=short`
   - Kết quả: **`1 failed, 55 deselected in 1.70s`** — cả nhánh mock LLM (`res_llm.status`) lẫn nhánh deterministic (`res_det.status`) đều trả sai `CounterOfferStatus.OPTION_VERIFIED` thay vì `CounterOfferStatus.CLARIFICATION_NEEDED`.

### 3.2. GREEN sau khi sửa

- Toàn bộ 24/24 test mới + 32/32 test G3 cũ: **`56 passed in 15.90s`** (`0 failed`).
- Trên kịch bản integration thực (booking 80%, `"Tôi không muốn phải giảm xuống 50%"`):
  - Nhánh mock LLM trả `allow_target_soc_reduction=True, desired=50%`: `status=clarification_needed`, `allow_target_soc_reduction is not True`, `candidate_rollouts=0`, `recommended_option=None`, `proposal.version` giữ nguyên `1`, không có phương án `50%`, `applied=False`, `booking.request.soc_target=80.0`.
  - Nhánh deterministic offline: `status=clarification_needed`, `allow_target_soc_reduction=False`, `candidate_rollouts=0`, `recommended_option=None`, không tạo phương án `50%`, `applied=False`, `booking.request.soc_target=80.0`, `original_request=None`, `list_negotiation_consents=[]`, `list_vehicle_revisions=[]`; vẫn giữ cơ chế invalidation hợp lệ cho option xung đột (và giữ nguyên option deadline không xung đột).

---

## 4. Kết quả thực tế từng Acceptance Gate

| Gate | Lệnh chạy thực tế | Kết quả actual |
|---|---|---|
| **Gate 1 — Targeted regression** | `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -q -rs` | **PASS** — `56 passed in 15.90s` (`+24` test mới so với 32 ca trước bản vá) |
| **Gate 2 — AI-1 regression** | `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py -q -rs` | **PASS** — `126 passed in 95.98s` (`0 failed`) |
| **Gate 3 — G4 evaluation** | `OPENAI_API_KEY="" /home/lehieu/Projects/P-019/.simulator/bin/python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_final_hotfix` | **PASS** — `48/48` ablation runs, `0` dropped rows, blind holdout `40/40 (100.0%)` offline / `NOT_RUN` live LLM (chi tiết ở §5) |
| **Gate 4a — Full Python & simulator suite** | `OPENAI_API_KEY="" /home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` | **PASS** — **`1257 passed, 8 skipped in 222.53s`** (`+24` so với baseline `1.233` của Tech Lead; 8 ca skipped đều là `tests/test_forecast/test_forecast_contracts.py` theo scope hoãn ADR-015) |
| **Gate 4b — Ruff lint** | `/home/lehieu/Projects/P-019/.simulator/bin/ruff check src/ tests/` | **PASS** — `All checks passed!` |
| **Gate 4c — Ruff format** | `/home/lehieu/Projects/P-019/.simulator/bin/ruff format --check src/ tests/` | **PASS** — `266 files already formatted` |
| **Gate 4d — OpenAPI check** | `/home/lehieu/Projects/P-019/.simulator/bin/python scripts/export_openapi.py --check` | **PASS** — `OK — frontend/openapi.json khớp với code.` |
| **Gate 4e — Docs check** | `/home/lehieu/Projects/P-019/.simulator/bin/python scripts/check_docs.py` | **PASS** — `Checked 50 md files, 131 internal links. ✅ doc-check PASS` |

---

## 5. Kết quả G4 và Frozen Dataset Hash

Raw output (gitignored): `eval/results/ai1/g4_final_hotfix/g4_summary.json`.

- **Frozen blind holdout:** `eval/datasets/negotiation_nl_blind_holdout.jsonl`
  - **SHA-256 (byte-for-byte unchanged):** `ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47`
  - **Git attributes:** `text: set`, `eol: lf`
  - **Offline deterministic parser:** **`40/40 (100.0%)`**, `p50 = 0.18 ms`, `p95 = 0.67 ms`
  - **Live configured LLM:** **`NOT_RUN`** (không có API key / mạng ngoài được cấp phép trong sandbox)
- **Paired ablation (`48/48` runs, `0` dropped rows, `all_original_immutable = true`):**

| Arm | Conflict resolved | Original SLA | Effective SLA | Hard safety / Peer reg / Privacy | Scan p50 / p95 (ms) | Counter-offer p50 / p95 (ms) | Approval p50 / p95 (ms) |
|---|---:|---:|---:|---|---:|---:|---:|
| **B0** | 0/9 | 16/25 (64.0%) | 16/25 (64.0%) | 0 / 0 / 0 | — | — | — |
| **B1** | 2/9 | 16/25 (64.0%) | 18/25 (72.0%) | 0 / 0 / 0 | 568.82 / 934.60 | — | 384.56 / 414.84 |
| **B1+** | 6/9 | 16/25 (64.0%) | 22/25 (88.0%) | 0 / 0 / 0 | 562.26 / 975.57 | 338.48 / 452.43 | 381.96 / 523.37 |
| **B2** | 6/9 | 16/25 (64.0%) | 22/25 (88.0%) | 0 / 0 / 0 | 563.77 / 809.93 | 288.84 / 543.94 | 382.47 / 421.93 |

- **Live `control_loop.on_event` overhead (8 samples):** baseline `22.78 / 23.60 ms` (p50/p95) vs concurrent scan `31.51 / 35.62 ms` (p50/p95).

---

## 6. Giới hạn chưa được kiểm chứng

- **Live configured LLM:** `NOT_RUN` (không cấu hình/sử dụng API key trả phí trong sandbox; nhánh LLM được kiểm chứng bằng mock LLM đối nghịch đi qua cùng hàm `_validate_and_harden_parsed` trên server).
- **PostgreSQL CI/staging:** `NOT_RUN` ở bản vá này (môi trường cục bộ không có PostgreSQL server; bản vá không sửa DB schema/migration/repository).
- **Frontend suite & browser showcase:** không chạy lại toàn bộ frontend vì bản vá cuối này có `0` byte thay đổi trên `frontend/**`, `src/api/**`, `src/models/**` và `frontend/openapi.json` đã kiểm khớp (`export_openapi.py --check` PASS); baseline FE (`75/75` Vitest, lint, typecheck, build) giữ từ lượt nghiệm thu Hotfix V2 trước đó.
- **Natural-language coverage boundary:** cơ chế clause-scoped negation giải quyết nhất quán phủ định theo mệnh đề kèm giới hạn âm hợp lệ và đa mệnh đề độc lập theo nguyên tắc fail-closed; không đặt mục tiêu parser ngữ nghĩa hoàn chỉnh cho mọi cấu trúc câu tiếng Việt tự do ngoài phạm vi MVP.

---

## 7. Xác nhận tuân thủ phạm vi

Đã đối chiếu `git diff` / `git status` trước và sau bản vá cuối:
- **0 thay đổi** bổ sung ngoài 4 tệp trong phạm vi (`src/services/copilot/negotiation_nl.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md`, `docs/handoff/HANDOFF.md`).
- **Bảo toàn nguyên vẹn** toàn bộ các phần đã được Tech Lead nghiệm thu: AI-4 WHY/WHAT-IF/HOW-TO, Unified Core, Simulator physics, AC/DC Optimizer & Global Coordinator, Guard/HITL/actuator receipt contract, AI-1 G0–G2 lifecycle & T2 verification, FR2 booking `quote_id` & idempotency, Frontend & OpenAPI contract, frozen G4 datasets (`ee252ceb...`) & scientific evaluation methodology, demo profile & `config/negotiation.yaml` (`auto_trigger_enabled: false`).
- Không thêm dependency/LLM provider, không mở G5, không đổi production timeout/solver tolerance, không xóa/skip test, không tự commit/push/merge/rebase.
