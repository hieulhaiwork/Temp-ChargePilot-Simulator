# ChargePilot P-019 — Hotfix V2 Final Patch Report (AI-1 G3 Clause-Scoped Negation)

- **Ngày thực hiện:** 2026-12-01 (cập nhật bổ sung sau review V3 của Tech Lead)
- **Người thực hiện:** Antigravity (Senior AI/Software Engineer — tiếp quản phần còn lại của Hotfix V2 từ Codex)
- **Trạng thái bàn giao:** `HANDOFF_READY` (đã nhả khoá chỉnh sửa tại [HANDOFF.md](HANDOFF.md) §1.9, chờ Tech Lead nghiệm thu cuối cùng để đóng Hotfix V2)
- **Branch / Worktree:** `review/develop-fix-bug-ai` (`/home/lehieu/Projects/P-019-after-Lam-fix-bug`)
- **Base SHA chính thức (P-019):** `4ef837044ddbe496a97ad02d15c11d66f8b9fb5c` (`4ef8370`) + working tree Hotfix V2 chưa commit (lưu ý: các SHA trên mirror nghiệm thu của Tech Lead là `f36cda965319fcf980dcefe63cfcecb1df4942df` cho V2 và `a6ffa79c44a3f8efa0594c3c1182a9d02a78701c` cho V3; không checkout/reset theo SHA mirror; không tự commit/push/merge/rebase)

---

## 1. Nguyên nhân gốc các lỗi P1 trong AI-1 G3

### 1.1. Lỗi P1 gốc (đã được Tech Lead xác nhận đóng trên V3)
- `_REFUSAL_PREFIX` chỉ khớp danh sách từ chen ngắn cố định nên bỏ sót các trợ từ/cụm chen giữa từ phủ định và động từ nhượng bộ (`phải`, `việc phải`, `nhận xe`) trong:
  - `"Tôi không muốn phải lùi tới 07:30"`
  - `"Tôi không chấp nhận việc phải lùi tới 07:30"`
  - `"Tôi không muốn nhận xe muộn tới 07:30"`
  - `"Tôi không muốn phải giảm xuống 50%"`
- Hậu quả: cả parser tất định lẫn server-side LLM grounding (`_validate_and_harden_parsed`) đều suy diễn sai quyền `allow_deadline_extension=True` / `allow_target_soc_reduction=True` (và tạo phương án `50%` ở integration dù chưa tự apply booking).

### 1.2. Finding P1 hẹp từ review độc lập V3 của Tech Lead (phủ định lựa chọn option)
- Tech Lead xác nhận V3 đã đóng hoàn toàn lỗi deadline/SOC (`22/22`, `40/40`, `25/25`), nhưng phát hiện 1 finding P1 tồn đọng từ V2 ở mục lựa chọn phương án (`negotiation_nl.py` section 4):
  - `"Tôi không muốn phải chọn phương án 1"` → `approve_existing_option` (option 1)
  - `"I don't want to choose option 2"` → `approve_existing_option` (option 2)
  - `"Chọn phương án 1 thì không được"` → `approve_existing_option` (option 1)
  - `"Tôi không muốn phải chọn phương án 2, nhưng giảm còn 75% được"` → `approve_existing_option` (option 2)
- Nguyên nhân gốc: phần trích xuất `positive_option_ids` vẫn chỉ dựa vào `_NEGATED_OPT_RE` ngắn cũ, chưa tái sử dụng cơ chế **clause-scoped negation** mới cho `_OPT_ID_RE`, `_OPT_INDEX_RE`, `_OPT_FIRST_RE` và `_OPT_SECOND_RE`. Do đó cả parser tất định lẫn `_validate_and_harden_parsed` (nhánh mock LLM) đều tin evidence `positive_option_ids` sai và trả `OPTION_SELECTED` với chính option bị từ chối (`candidate_rollouts=0`, `applied=False`).

---

## 2. Giải pháp và phạm vi từng tệp thay đổi

Dùng chung một cơ chế **clause-level masking & scoped negation** trong `_extract_raw_evidence` cho cả 3 chiều (**deadline**, **SOC**, và **lựa chọn option**), áp dụng thống nhất cho parser tất định (`deterministic_parse_counter_offer`) và server-side LLM grounding (`_validate_and_harden_parsed`):

1. **Che giới hạn âm hợp lệ trước khi xét phủ định (`_mask_non_refusal_negatives`):**
   - Tách mệnh đề độc lập theo dấu câu và liên từ đối lập (`_iter_clause_spans` dùng `_CLAUSE_SPLIT_RE`).
   - Chỉ che phần **toán tử giới hạn hợp lệ** bằng khoảng trắng cùng độ dài (giữ nguyên số/mốc giờ để vẫn bắt phủ định kép):
     - Sàn pin: `không dưới/thấp hơn/ít hơn/nhỏ hơn`, `no less than`, `not below/under/lower than/less than` ngay trước `%`.
     - Trần trễ tương đối: `không quá/hơn`, `no more than`, `not more than` ngay trước thời lượng.
     - Trần giờ: `không muộn/trễ/chậm hơn`, `không quá`, `no later than`, `not later than` ngay trước mốc giờ/ngày.
     - Thành ngữ không mang nghĩa từ chối (`không nhất thiết đầy/đủ`, `không sao`, `không vấn đề`, `no problem/issue/worries`, `no. <số>`) và hạt nghi vấn cuối câu hỏi yes/no (`(được|khả thi|ổn|kịp) không?`).
2. **Phát hiện phủ định theo phạm vi mệnh đề (`_has_scoped_negation`):**
   - `_clause_has_deadline_refusal`: bắt phủ định đứng trước `_CLAUSE_DEADLINE_CUE_RE` hoặc vị ngữ phủ định đứng sau (`_POSTPOSED_NEGATION_RE`) trên mệnh đề đã che giới hạn hợp lệ.
   - `_clause_has_soc_refusal` & `_clause_has_rejected_soc_value`: tách bạch giữa từ chối chiều giảm pin (`allow_target_soc_reduction=False`, giữ invalidation hợp lệ cho option xung đột) và từ chối một con số `%` đứng trơ như `"Không chấp nhận 50%"` (`allow_target_soc_reduction=None`, bảo toàn C02a).
   - `_clause_has_option_refusal` (bổ sung cho finding P1 review V3): tái sử dụng `_mask_non_refusal_negatives` + `_has_scoped_negation(..., _CLAUSE_OPTION_CUE_RE)` trên `clause_spans`, áp cho cả 4 bộ khớp `_OPT_ID_RE`, `_OPT_INDEX_RE`, `_OPT_FIRST_RE`, `_OPT_SECOND_RE`. Chỉ chặn option trong mệnh đề bị phủ định; bảo toàn lựa chọn dương ở mệnh đề độc lập (vd. `"không chọn phương án 1, chọn phương án 2"` và `"Tôi không muốn phải chọn phương án 2, nhưng giảm còn 75% được"`), đồng thời loại trừ trường hợp mâu thuẫn tự phủ định và tự chọn cùng một option (`positive_option_ids -= negated_option_ids`).
3. **Siết grounding thống nhất cho nhánh LLM (`_validate_and_harden_parsed`):**
   - Chặn mọi output LLM đặt `allow_deadline_extension=True`, `allow_target_soc_reduction=True`, hoặc `APPROVE_EXISTING_OPTION` trái với phủ định trong văn bản gốc (`0` rollout, `0` mutation).
   - Bảo toàn phủ định tường minh ở chiều còn lại nếu LLM bỏ trống (`None`) và ép `requires_clarification=True` khi `COUNTER_OFFER` không chứa bất kỳ nhượng bộ dương nào.

### Phạm vi tệp thay đổi (đúng 4 tệp)

| Tệp | Thay đổi |
|---|---|
| `src/services/copilot/negotiation_nl.py` | Bổ sung clause-level masking & scoped negation helpers cho deadline, SOC và option selection (`_iter_clause_spans`, `_mask_non_refusal_negatives`, `_has_scoped_negation`, `_clause_has_deadline_refusal`, `_clause_has_soc_refusal`, `_clause_has_rejected_soc_value`, `_clause_has_option_refusal`), nối vào `_classify_deadline_role`, `_extract_raw_evidence`, `_validate_and_harden_parsed`; mở rộng `_DEADLINE_EXPLICIT_LATEST_CUE_RE`. |
| `tests/test_services/test_ai1_g3_negotiation_nl.py` | Bổ sung tổng cộng **35 regression tests mới** (24 ca deadline/SOC + 11 ca option-selection negation), phủ đủ offline deterministic, adversarial mock LLM, giới hạn âm hợp lệ, đa mệnh đề độc lập, và integration thực trên simulator + SQLite (booking 80% + DB consent/revision). |
| `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md` | Báo cáo bàn giao bản vá cuối Hotfix V2 (tệp này). |
| `docs/handoff/HANDOFF.md` | Đồng bộ kết quả review V3, cập nhật checkpoint §1.2, §1.3, §1.4, §1.8, §1.9 (nhả khoá), §1.10, §1.11 về `HANDOFF_READY`. |

---

## 3. Kết quả RED trước sửa và GREEN sau sửa

Môi trường kiểm chứng: Python `3.12.3` (`/home/lehieu/Projects/P-019/.simulator/bin/python`), SQLite `3.45.1`, SciPy `1.18.1` (HiGHS `1.12.0`), NumPy `2.4.6`, EV2Gym `2.0.0`, Pydantic `2.14.3`, SQLAlchemy `2.1.9`, FastAPI `0.163.2`, pytest `9.2.0`, `OPENAI_API_KEY=""`.

### 3.1. Vòng 1 — Deadline & SOC negation (24 tests mới)
- **RED trước sửa:** `pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "hotfix_v2"` → **`14 failed, 10 passed`** (`2.01s`); integration thực `"Tôi không muốn phải giảm xuống 50%"` trả sai `option_verified` ở cả nhánh mock LLM lẫn offline (`1 failed` trong `1.70s`).
- **GREEN sau sửa:** **`56 passed in 15.90s`** (`0 failed`).

### 3.2. Vòng 2 — Option-selection negation từ review V3 của Tech Lead (+11 tests mới)
- **RED trước sửa:** `pytest tests/test_services/test_ai1_g3_negotiation_nl.py -k "negated_option" -v --tb=short` → **`10 failed, 2 passed, 55 deselected in 2.53s`** — tái hiện chính xác cả 4 câu Tech Lead (`"Tôi không muốn phải chọn phương án 1"`, `"I don't want to choose option 2"`, `"Chọn phương án 1 thì không được"`, `"Tôi không muốn phải chọn phương án 2, nhưng giảm còn 75% được"`), các biến thể explicit ID / thứ nhất / thứ hai / mixed-language, và service-level integration trả sai `option_selected`.
- **GREEN sau sửa:** **`67 passed in 16.85s`** (`0 failed`).
  - Toàn bộ câu thuần phủ định option trả `clarification_needed`, `recommended_option=None`, `candidate_rollouts=0`, `applied=False`, `proposal.version` giữ nguyên `1`, booking 80% và bảng consent/revision không đổi (cả offline lẫn adversarial mock LLM).
  - Các câu đa mệnh đề độc lập hoạt động đúng: `"không chọn phương án 1, chọn phương án 2"` chọn option 2; `"Tôi không muốn phải chọn phương án 2, nhưng giảm còn 75% được"` không chọn option 2 mà phân tích thành counter-offer `75%`; `"không chọn phương án 1, chọn phương án 1"` fail-closed về clarification.

---

## 4. Kết quả thực tế từng Acceptance Gate (sau vòng vá cuối)

| Gate | Lệnh chạy thực tế | Kết quả actual |
|---|---|---|
| **Gate 1 — Targeted regression** | `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py -q -rs` | **PASS** — **`67 passed in 16.85s`** (`+35` test mới so với 32 ca trước bản vá) |
| **Gate 2 — AI-1 regression** | `/home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py -q -rs` | **PASS** — **`137 passed in 94.40s`** (`0 failed`) |
| **Gate 3 — G4 evaluation** | `OPENAI_API_KEY="" /home/lehieu/Projects/P-019/.simulator/bin/python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_final_hotfix` | **PASS** — `48/48` ablation runs, `0` dropped rows, blind holdout `40/40 (100.0%)` offline / `NOT_RUN` live LLM (chi tiết ở §5) |
| **Gate 4a — Full Python & simulator suite** | `OPENAI_API_KEY="" /home/lehieu/Projects/P-019/.simulator/bin/python -m pytest tests src/simulator/tests -q -rs` | **PASS** — **`1268 passed, 8 skipped in 224.16s`** (`+35` so với baseline `1.233` của Tech Lead; 8 ca skipped là `forecast` hoãn theo ADR-015) |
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
  - **Offline deterministic parser:** **`40/40 (100.0%)`**, `p50 = 0.17 ms`, `p95 = 0.37 ms`
  - **Live configured LLM:** **`NOT_RUN`** (không có API key / mạng ngoài được cấp phép trong sandbox)
- **Paired ablation (`48/48` runs, `0` dropped rows, `all_original_immutable = true`):**

| Arm | Conflict resolved | Original SLA | Effective SLA | Hard safety / Peer reg / Privacy | Scan p50 / p95 (ms) | Counter-offer p50 / p95 (ms) | Approval p50 / p95 (ms) |
|---|---:|---:|---:|---|---:|---:|---:|
| **B0** | 0/9 | 16/25 (64.0%) | 16/25 (64.0%) | 0 / 0 / 0 | — | — | — |
| **B1** | 2/9 | 16/25 (64.0%) | 18/25 (72.0%) | 0 / 0 / 0 | 554.14 / 881.26 | — | 412.21 / 415.60 |
| **B1+** | 6/9 | 16/25 (64.0%) | 22/25 (88.0%) | 0 / 0 / 0 | 554.65 / 954.47 | 338.44 / 426.54 | 404.91 / 528.15 |
| **B2** | 6/9 | 16/25 (64.0%) | 22/25 (88.0%) | 0 / 0 / 0 | 560.14 / 787.79 | 301.71 / 519.04 | 393.90 / 415.38 |

- **Live `control_loop.on_event` overhead (8 samples):** baseline `22.69 / 23.77 ms` (p50/p95) vs concurrent scan `26.53 / 29.29 ms` (p50/p95).

---

## 6. Giới hạn chưa được kiểm chứng

- **Live configured LLM:** `NOT_RUN` (không dùng API key trả phí trong sandbox; cần chạy smoke live LLM riêng khi cấu hình môi trường showcase).
- **PostgreSQL CI/staging & GitHub Actions CI:** `NOT_RUN` tại môi trường cục bộ này (cần CI xanh trên nhánh tích hợp chính thức khi Project Owner duyệt commit/push).
- **Frontend suite & browser showcase:** không chạy lại toàn bộ frontend vì bản vá này có `0` byte thay đổi trên `frontend/**`, `src/api/**`, `src/models/**`, và `frontend/openapi.json` đã kiểm khớp (`export_openapi.py --check` PASS).
- **Natural-language coverage boundary:** cơ chế clause-scoped negation ưu tiên fail-closed trong phạm vi MVP (deadline, SOC, lựa chọn option, giới hạn âm hợp lệ và đa mệnh đề độc lập); các câu dấu câu mơ hồ chủ thể như `"Tôi không đồng ý, giảm xuống 50%"` không đặt mục tiêu NLP toàn năng ngoài MVP.

---

## 7. Xác nhận tuân thủ phạm vi

- **0 thay đổi** bổ sung ngoài đúng 4 tệp trong phạm vi (`src/services/copilot/negotiation_nl.py`, `tests/test_services/test_ai1_g3_negotiation_nl.py`, `docs/handoff/HOTFIX_V2_FINAL_PATCH_REPORT.md`, `docs/handoff/HANDOFF.md`).
- **Bảo toàn nguyên vẹn:** AI-4 WHY/WHAT-IF/HOW-TO, Unified Core, Simulator physics, AC/DC Optimizer & Global Coordinator, Guard/HITL/actuator receipt contract, AI-1 G0–G2 lifecycle & T2 verification, FR2 booking `quote_id` & idempotency, Frontend & OpenAPI contract, frozen G4 datasets (`ee252ceb...`) & scientific evaluation methodology, demo profile & `config/negotiation.yaml` (`auto_trigger_enabled: false`).
- Không thêm dependency/LLM provider, không mở G5, không đổi production timeout/solver tolerance, không xóa/skip test, không tự commit/push/merge/rebase.
