# AI-1 Gate D (G4) — Evaluation, Paired Ablation, Blind NL Holdout & Latency Report

- **Ngày thực đo**: `2026-11-30T22:49:54+07:00`
- **Nhánh / HEAD gốc**: `feature/ai-1-integration` @ `8e62f8e` (cộng các thay đổi Gate A/B/C đã được Tech Lead nghiệm thu **PASS** tại `docs/ai1/AI1_G3_V2_ACCEPTANCE_REVIEW.md` và harness Gate D này)
- **Trạng thái cấu hình an toàn**: `config/negotiation.yaml` giữ nguyên `auto_trigger_enabled: false`; **không** sửa đổi G0–G3 runtime, G2 approval, Optimizer, Unified Core, Global Guard, AI-4 hay Frontend.
- **Lệnh tái lập toàn bộ kết quả**:
  ```bash
  .simulator/bin/python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_latest
  ```
- **Raw JSON tái lập (gitignored theo quy tắc repo)**: `eval/results/ai1/g4_latest/g4_summary.json`

---

## 1. Tóm tắt điều hành (Executive Summary)

Gate D (G4) kiểm chứng định lượng đầy đủ hệ thống AI-1 đã đóng băng từ Gate C trên simulator vật lý thật (`HybridStation` + `EV2Gym 2.0.0` + `HiGHS / SciPy 1.18.1` + `Global Guard` + `SQLite` migrate sạch tới Alembic `0005`):

1. **Paired Ablation (12 kịch bản × 4 nhánh = 48 lượt chạy đầy đủ, 0 hàng bị bỏ qua)**:
   - **Original SLA** giữ nguyên bất biến ở mức **`16/25 (64.0%)`** trên **cả 4 nhánh (`B0`, `B1`, `B1+`, `B2`)** — xác nhận `initial_request` bất biến `100%` (`all_original_immutable = true`), **không có lạm phát SLA**.
   - **Effective SLA** cải thiện có kiểm soát nhân quả rõ ràng:
     - **`B0` (Không thương lượng)**: `16/25 (64.0%)` — `0/9` xung đột được giải quyết (`effective_shortfall = 65.53 kWh`).
     - **`B1` (Lưới cố định `config/negotiation.yaml`)**: `18/25 (72.0%)` — `2/9` xung đột được giải quyết (`effective_shortfall = 63.03 kWh`).
     - **`B1+` (Counter-offer có cấu trúc, không dùng LLM)**: **`22/25 (88.0%)`** — `6/9` xung đột được giải quyết (`effective_shortfall = 35.36 kWh`, giảm `-46.0%` so với `B0`). Mức tăng `+4` ca so với `B1` đến **hoàn toàn từ không gian nhượng bộ mở rộng** ngoài lưới cố định (`S02` `-15pp`, `S03` `+45m`, `S05` `-23pp` khi lỗi cổng DC dưới `SIM_B0`, `S06` `+45m & -6pp` dưới `SIM_M3b`).
     - **`B2` (Thương lượng NL + xác minh simulator)**: **`22/25 (88.0%)`** — `6/9` xung đột được giải quyết, **tương đương tuyệt đối với `B1+`** về mọi KPI vật lý (`453.50 kWh`, `974,212.05 VND`, `24/34/23` rollouts/pruned) — chứng minh lớp NL tăng linh hoạt tương tác mà **không bao giờ tuyên bố LLM tự tạo thêm công suất kW** và **không bao giờ vượt qua cổng xác minh simulator**.
   - **An toàn, bảo vệ xe khác & quyền riêng tư**: **`0` vi phạm an toàn cứng**, **`0` suy giảm SLA xe đồng thời (`peer_sla_regressions = 0`)**, **`0` rò rỉ dữ liệu riêng tư (`privacy_leaks = 0`)**, **`0` timeout** trên toàn bộ 48/48 lượt chạy.
   - **Độ chính xác phát hiện xung đột (so với oracle vật lý `B0`)**: `TP=9, FP=0, TN=3, FN=0` → **Precision = `100.0%`**, **Recall = `100.0%`**, **Coverage = `100.0%`**.
2. **Pre-Frozen Independent Blind NL Holdout (40 câu hoàn toàn mới)**:
   - Dataset `eval/datasets/negotiation_nl_blind_holdout.jsonl` được khóa hash **trước lần chạy đầu tiên**:
     `sha256 = ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47` (`0` câu trùng lặp với bộ regression 25 câu `eval/datasets/negotiation_nl_holdout.jsonl`, **không** tinh chỉnh parser sau khi chạy).
   - **Offline Deterministic Parser**: **`40/40 (100.0%)`** (vượt ngưỡng `≥ 90%` của Plan v3), độ trễ `p50 = 0.12 ms`, `p95 = 0.22 ms`.
   - **Live Configured LLM**: **`NOT_RUN`** (môi trường sandbox không có `OPENAI_API_KEY` thật và không có kết nối mạng ngoài; tuyệt đối **không** dùng mock thay thế cho độ chính xác LLM thật).
3. **Độ trễ & Live Control-Loop Overhead**:
   - `scan`: `p50 = 595–633 ms`, `p95 = 913–1,108 ms`.
   - `counter_offer` (xác minh 1 ứng viên trên simulator thật): `p50 = 317–326 ms`, `p95 = 410–529 ms`.
   - `approval` (T2 re-verify tươi + Global Guard + replan): `p50 = 419–433 ms`, `p95 = 434–479 ms`.
   - `chat` (`/api/v1/chat` `copilot_negotiation`, stub quyết định `reason_node` offline không gồm RTT mạng OpenAI): `inspect p50 = 39.34 ms / p95 = 188.29 ms`, `counter_offer p50 = 330.25 ms / p95 = 334.90 ms`.
   - `control_loop.on_event`: baseline `p50 = 25.84 ms / p95 = 26.73 ms` so với khi AI-1 chạy quét nền song song `p50 = 35.04 ms / p95 = 43.73 ms` (`+9.20 ms` ở p50, `+17.00 ms` ở p95, **không chặn** hay làm trễ bất kỳ vòng điều khiển thật nào).
4. **Hai luồng tích hợp đầu-cuối (Integrated Flow 1 & 2)**: Cả hai luồng đều **PASS** đầu-cuối trên DB và simulator thật với `0` vi phạm an toàn và `0` rò rỉ riêng tư.

---

## 2. Provenance & Giao thức thí nghiệm (Experimental Protocol)

### 2.1 Môi trường & Cấu hình thực đo

| Tham số | Giá trị thực đo |
|---|---|
| Thời điểm chạy | `2026-11-30T22:49:54+07:00` |
| Nhánh Git / HEAD | `feature/ai-1-integration` @ `8e62f8e` |
| Hệ điều hành / CPU | `Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.39` (`16` vCPU) |
| Python | `3.12.3` (`.simulator/bin/python`) |
| SciPy / NumPy / EV2Gym | `scipy 1.18.1` (tích hợp solver HiGHS) / `numpy 2.4.6` / `ev2gym 2.0.0` |
| SQLAlchemy / Alembic / Pydantic | `sqlalchemy 2.1.9` / `alembic 1.20.1` / `pydantic 2.14.3` |
| Backend DB trong harness | SQLite cô lập từng lượt chạy, migrate sạch từ đầu tới Alembic revision `0005` |
| `config/negotiation.yaml` | `horizon_limit_minutes=1440`, `deadline_steps_minutes=[15, 30, 60]`, `target_steps_pp=[5.0, 10.0]`, `timeout_s=60.0`, `proposal_ttl_minutes=15`, `cooldown_minutes=5`, `deterioration_kwh=2.0`, `auto_trigger_enabled=false` |

### 2.2 Phân biệt thuật ngữ bắt buộc (Anti-Conflation)

- **Nhánh ablation thương lượng `B0`, `B1`, `B1+`, `B2`** là **4 chế độ xử lý thương lượng AI-1** trên cùng một kịch bản vật lý:
  - **`B0`** (*No Negotiation*): Không chạy AI-1; giữ nguyên lịch do bộ tối ưu trạm lập.
  - **`B1`** (*Discrete Fixed-Grid Negotiation*): Chạy AI-1 scan trên lưới nhượng bộ rời rạc cố định (`+15/+30/+60m`, `-5/-10pp`), duyệt bằng G2 nếu có phương án thỏa mãn chính sách chấp nhận của cư dân; nếu không có thì từ chối rõ ràng (`reject_proposal`).
  - **`B1+`** (*Structured Counter-Offer, No LLM*): Như `B1`, nhưng nếu lưới cố định không thỏa mãn chính sách chấp nhận (và cư dân không từ chối toàn bộ), gửi yêu cầu counter-offer **có cấu trúc (`ResidentCounterOffer`)** trực tiếp qua `submit_counter_offer` để simulator xác minh, sau đó duyệt qua G2 nếu khả thi.
  - **`B2`** (*NL Counter-Offer + Simulator Verification*): Như `B1+`, nhưng cư dân gửi **câu tiếng Việt tự nhiên (`message`)** qua `submit_counter_offer` (parser NL deterministic offline khi không có live LLM key); chỉ duyệt qua G2 sau khi simulator xác minh và không bao giờ tự áp dụng trong luồng NL.
- **Chính sách bộ tối ưu trạm `SIM_B0`, `SIM_M3a`, `SIM_M3b`** (`StrategyName` trong `src/models/charging.py`, giá trị enum `"B0"`, `"M3a"`, `"M3b"`) là **thuật toán điều phối công suất** bên trong simulator — hoàn toàn độc lập với nhánh ablation `B0`. Kịch bản `S05` và `S11` dùng optimizer `SIM_B0` và được đánh giá đầy đủ trên cả 4 nhánh thương lượng `B0 / B1 / B1+ / B2`.

### 2.3 Công bố chính sách chấp nhận cư dân mô phỏng (Simulated Resident Policy Disclosure)

Mọi kịch bản trong bảng ablation sử dụng **chính sách chấp nhận mô phỏng tất định (`SimulatedResidentPolicy`)** — được giữ **giống hệt nhau giữa `B1`, `B1+`, `B2`** trên cùng seed, cùng xe, cùng cổng, cùng sự cố nguồn/cổng và cùng sự kiện ngoại sinh:
- Các giới hạn chấp nhận (`allow_deadline_extension`, `max_deadline_extension_min`, `allow_soc_reduction`, `min_acceptable_soc_pct`, `reject_all`) đại diện cho tiện ích mô phỏng tất định của cư dân, **không phải** khảo sát người dùng thực ngoài đời.
- Khi nhiều phương án hợp lệ cùng thỏa chính sách, bộ chọn chọn phương án có `(target_reduction_pp, deadline_extension_minutes, option_id)` nhỏ nhất một cách tất định.
- Trong kịch bản trôi trạng thái ngoại sinh `S09_state_drift_before_approve`, cùng một sự cố ngoại sinh giảm công suất nguồn (`106 → 12 kW`) được tiêm đồng nhất cho **cả 4 nhánh (`B0`, `B1`, `B1+`, `B2`)** để loại trừ hoàn toàn nhiễu đối sánh.

---

## 3. Kết quả Paired Ablation (`B0` vs `B1` vs `B1+` vs `B2`)

### 3.1 Bảng tổng hợp theo nhánh (12 kịch bản, 25 xe, 48 lượt chạy, 0 hàng bỏ qua)

| Chỉ số | Arm `B0` (Không TL) | Arm `B1` (Lưới cố định) | Arm `B1+` (Counter-offer cấu trúc) | Arm `B2` (NL + xác minh sim) |
|---|---:|---:|---:|---:|
| Tổng kịch bản (Xung đột / Kiểm soát thường) | 12 (9 / 3) | 12 (9 / 3) | 12 (9 / 3) | 12 (9 / 3) |
| Phát hiện xung đột vs Oracle (`TP / FP / TN / FN`) | `0 / 0 / 3 / 9` | `9 / 0 / 3 / 0` | `9 / 0 / 3 / 0` | `9 / 0 / 3 / 0` |
| Precision / Recall / Coverage | `— / 0.0% / 100.0%` | **`100.0% / 100.0% / 100.0%`** | **`100.0% / 100.0% / 100.0%`** | **`100.0% / 100.0% / 100.0%`** |
| **Original SLA (Cohort met / denom / unknown)** | `16 / 25 / 0` (**64.0%**) | `16 / 25 / 0` (**64.0%**) | `16 / 25 / 0` (**64.0%**) | `16 / 25 / 0` (**64.0%**) |
| **Original Shortfall tổng (kWh)** | `65.53` | `66.32` | `77.95` | `77.95` |
| **Effective SLA (Cohort met / denom / unknown)** | `16 / 25 / 0` (**64.0%**) | `18 / 25 / 0` (**72.0%**) | **`22 / 25 / 0` (88.0%)** | **`22 / 25 / 0` (88.0%)** |
| **Effective Shortfall tổng (kWh)** | `65.53` | `63.03` (`-3.8%`) | **`35.36` (`-46.0%`)** | **`35.36` (`-46.0%`)** |
| Xe chủ thể đạt Original / Effective SLA | `3/12` / `3/12` | `3/12` / `5/12` | `3/12` / **`9/12`** | `3/12` / **`9/12`** |
| Số xung đột được giải quyết (`resolved / 9`) | `0 / 9` | `2 / 9` | **`6 / 9`** | **`6 / 9`** |
| Phân bố kết cục vòng đời | `no_negotiation: 12` | `applied: 2`, `rejected: 6`, `failed_closed: 1`, `no_conflict: 3` | `applied: 6`, `infeasible: 1`, `rejected: 1`, `failed_closed: 1`, `no_conflict: 3` | `applied: 6`, `infeasible: 1`, `rejected: 1`, `failed_closed: 1`, `no_conflict: 3` |
| Nhượng bộ TB trên ca đã áp dụng (Gia hạn / Giảm SOC) | `0.0m` / `0.0pp` | `15.0m` / `2.5pp` | `20.0m` / `8.17pp` | `20.0m` / `8.17pp` |
| Tổng điện năng nạp pin (`delivered_kwh`) | `452.79 kWh` | `452.28 kWh` | `453.50 kWh` (`+0.70`) | `453.50 kWh` (`+0.70`) |
| Tổng chi phí điện năng (`cost_vnd`) | `972,702 VND` | `971,600 VND` | `974,212 VND` | `974,212 VND` |
| **Hard Safety Violations** | **`0`** | **`0`** | **`0`** | **`0`** |
| **Peer SLA Regressions (so với cặp `B0`)** | **`0`** | **`0`** | **`0`** | **`0`** |
| **Privacy Leaks (ID / owner xe khác / internal)** | **`0`** | **`0`** | **`0`** | **`0`** |
| **Original Commitment Immutable (`initial_request`)** | **`100%`** | **`100%`** | **`100%`** | **`100%`** |
| Rollouts (`Baseline / Candidate / Pruned / Timeouts`) | `0 / 0 / 0 / 0` | `15 / 26 / 22 / 0` | `24 / 34 / 23 / 0` | `24 / 34 / 23 / 0` |

### 3.2 Phân tích nhân quả (Causal Isolation)

1. **Tách bạch `B1+` so với `B1` (`+4/9` xung đột giải quyết thêm)**:
   - `B1` chỉ giải quyết được `2/9` xung đột (`S01`, `S04`) vì không gian lưới cố định chỉ gồm `+15/+30/+60m` và `-5/-10pp`.
   - `B1+` (không dùng LLM, chỉ gửi `ResidentCounterOffer` có cấu trúc) giải quyết thêm đúng 4 ca ngoài lưới cố định:
     - `S02`: Cư dân giữ cứng giờ lấy xe `160m`, chấp nhận hạ sâu còn `65%` (`-15pp`).
     - `S03`: Cư dân giữ cứng `80%`, chấp nhận gia hạn tối đa `+45m` (lưới `+30m` thiếu năng lượng, `+60m` vượt trần `45m` của cư dân).
     - `S05` (optimizer `SIM_B0`, sự cố lỗi cổng `DC-01-2`): Cư dân giữ cứng giờ lấy xe `60m`, chấp nhận hạ còn `62%` (`-23pp`).
     - `S06` (optimizer `SIM_M3b`, cụm 3 xe AC+DC): Cư dân chấp nhận kết hợp `+45m & 74%` (`-6pp`) — tăng sản lượng giao điện từ `51.00 → 56.52 kWh` (`+5.52 kWh`) mà không làm xấu bất kỳ xe AC/DC đồng thời nào.
2. **Tách bạch `B2` so với `B1+` (Tương đương tuyệt đối trên vật lý)**:
   - Mọi chỉ số vật lý của `B2` trùng khớp 100% với `B1+` (`22/25` Effective SLA, `35.3612 kWh` shortfall, `453.4957 kWh` delivered, `974,212.05 VND`, `24/34/23` rollouts).
   - Điều này khẳng định nguyên lý thiết kế của Plan v3: **lớp NL chỉ chuyển dịch ý định cư dân thành đề xuất có cấu trúc và bị chặn tuyệt đối bởi simulator verification + G2 approval** — không có hiện tượng "ảo giác công suất" hay tự duyệt.
3. **Tính trung thực của Dual-SLA (Không che giấu đánh đổi)**:
   - Khi cư dân đồng ý giảm mục tiêu SOC (`S02` `-15pp`, `S05` `-23pp`), xe dừng sạc sớm hơn mục tiêu gốc `80%`/`85%`, làm **Original Shortfall** tăng từ `65.53` lên `77.95 kWh` trong khi **Effective Shortfall** giảm mạnh từ `65.53` xuống `35.36 kWh` và **Original SLA** vẫn giữ nguyên `16/25 (64.0%)`. Hệ thống báo cáo song song cả hai cột một cách minh bạch.
   - Ở chiều ngược lại, các ca gia hạn giờ (`S01`, `S03`, `S06`) giúp tăng thực tế sản lượng điện nạp (`+7.33 kWh` ở `S03`, `+5.52 kWh` ở `S06`), kéo tổng `delivered_kwh` của `B1+`/`B2` nhỉnh hơn `B0` (`453.50` vs `452.79 kWh`).
4. **Hành vi fail-closed trên 3 ca cố ý không giải quyết (`S07`, `S08`, `S09`)**:
   - `S07` (cư dân đòi `79%` bất khả thi ở deadline cố định `160m`): `B1+` và `B2` cắt tỉa ngay bằng `rejected_by_optimistic_energy_bound` với **`0` candidate rollout**, báo `infeasible` trung thực (`158–163 ms`).
   - `S08` (cư dân từ chối tất cả): cả 3 nhánh ghi nhận `rejected`, giữ nguyên cam kết gốc (`original == effective`).
   - `S09` (nguồn lưới bất ngờ sụt `106 → 12 kW` sau bước scan và ngay trước khi cư dân bấm duyệt): `approve_proposal` chạy kiểm chứng lại tươi T2, phát hiện phương án cũ không còn đạt mục tiêu dưới giới hạn mới và **fail-closed (`proposal_expired`)**, đảm bảo `0` áp dụng mất an toàn và `0` suy giảm xe khác.

---

## 4. Bảng truy vết đầy đủ 48 lượt chạy (Per-Case Trace — 0 hàng bị bỏ qua)

| Scenario | Policy | Arm | Oracle | Det | Outcome | Concession | Subj Orig | Subj Eff | Cohort Orig | Cohort Eff | kWh | Cost VND | Rollouts (B/C/Pruned) | Safety/Peer/Priv | Lat ms (Scan/CO/App/Rej) |
|---|---|---|---:|---:|---|---|---|---|---|---|---:|---:|---|---:|---|
| `S01_ac_tight_grid_ok` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (0.14) | missed (0.14) | 1/2 | 1/2 | 38.94 | 83,651.6 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S01_ac_tight_grid_ok` | `M3a` | `B1` | 1 | 1 | `applied` | +15m | missed (0.18) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 861.6/—/435.6/— |
| `S01_ac_tight_grid_ok` | `M3a` | `B1+` | 1 | 1 | `applied` | +15m | missed (0.18) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 861.2/—/436.2/— |
| `S01_ac_tight_grid_ok` | `M3a` | `B2` | 1 | 1 | `applied` | +15m | missed (0.18) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 866.5/—/432.4/— |
| `S02_ac_fixed_dl_deep_soc` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S02_ac_fixed_dl_deep_soc` | `M3a` | `B1` | 1 | 1 | `rejected` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 1/2/5 | 0/0/0 | 595.1/—/—/11.2 |
| `S02_ac_fixed_dl_deep_soc` | `M3a` | `B1+` | 1 | 1 | `applied` | -15pp | missed (9.02) | met (0.00) | 1/2 | 2/2 | 30.07 | 64,586.5 | 3/4/5 | 0/0/0 | 579.2/326.1/360.1/— |
| `S02_ac_fixed_dl_deep_soc` | `M3a` | `B2` | 1 | 1 | `applied` | -15pp | missed (9.02) | met (0.00) | 1/2 | 2/2 | 30.07 | 64,586.5 | 3/4/5 | 0/0/0 | 612.7/317.0/346.7/— |
| `S03_ac_fixed_soc_45m_counter` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S03_ac_fixed_soc_45m_counter` | `M3a` | `B1` | 1 | 1 | `rejected` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 1/2/5 | 0/0/0 | 595.0/—/—/10.2 |
| `S03_ac_fixed_soc_45m_counter` | `M3a` | `B1+` | 1 | 1 | `applied` | +45m | missed (7.33) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 3/4/5 | 0/0/0 | 596.8/552.6/444.7/— |
| `S03_ac_fixed_soc_45m_counter` | `M3a` | `B2` | 1 | 1 | `applied` | +45m | missed (7.33) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 3/4/5 | 0/0/0 | 596.7/383.8/419.3/— |
| `S04_power_drop_ac_dc` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (2.35) | missed (2.35) | 1/2 | 1/2 | 39.74 | 85,375.9 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S04_power_drop_ac_dc` | `M3a` | `B1` | 1 | 1 | `applied` | +15m, -5pp | missed (3.11) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 923.8/—/421.1/— |
| `S04_power_drop_ac_dc` | `M3a` | `B1+` | 1 | 1 | `applied` | +15m, -5pp | missed (3.11) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 1044.7/—/432.7/— |
| `S04_power_drop_ac_dc` | `M3a` | `B2` | 1 | 1 | `applied` | +15m, -5pp | missed (3.11) | met (0.00) | 1/2 | 2/2 | 39.08 | 83,962.4 | 2/4/0 | 0/0/0 | 921.1/—/440.0/— |
| `S05_dc_fault_counter_soc` | `B0` | `B0` | 1 | 0 | `no_negotiation` | — | missed (3.88) | missed (3.88) | 1/2 | 1/2 | 48.43 | 104,039.8 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S05_dc_fault_counter_soc` | `B0` | `B1` | 1 | 1 | `rejected` | — | missed (3.88) | missed (3.88) | 1/2 | 1/2 | 48.43 | 104,039.8 | 1/3/0 | 0/0/0 | 255.8/—/—/11.4 |
| `S05_dc_fault_counter_soc` | `B0` | `B1+` | 1 | 1 | `applied` | -23pp | missed (13.83) | met (0.00) | 1/2 | 2/2 | 38.48 | 82,670.7 | 3/5/0 | 0/0/0 | 267.4/80.8/118.1/— |
| `S05_dc_fault_counter_soc` | `B0` | `B2` | 1 | 1 | `applied` | -23pp | missed (13.83) | met (0.00) | 1/2 | 2/2 | 38.48 | 82,670.7 | 3/5/0 | 0/0/0 | 272.6/235.0/113.8/— |
| `S06_m3b_cost_aware_mixed` | `M3b` | `B0` | 1 | 0 | `no_negotiation` | — | missed (9.13) | missed (9.13) | 2/3 | 2/3 | 51.00 | 109,563.9 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S06_m3b_cost_aware_mixed` | `M3b` | `B1` | 1 | 1 | `rejected` | — | missed (9.13) | missed (9.13) | 2/3 | 2/3 | 51.00 | 109,563.9 | 1/2/7 | 0/0/0 | 731.6/—/—/10.3 |
| `S06_m3b_cost_aware_mixed` | `M3b` | `B1+` | 1 | 1 | `applied` | +45m, -6pp | missed (9.13) | met (0.00) | 2/3 | 3/3 | 56.52 | 121,422.6 | 3/4/7 | 0/0/0 | 683.0/434.1/458.6/— |
| `S06_m3b_cost_aware_mixed` | `M3b` | `B2` | 1 | 1 | `applied` | +45m, -6pp | missed (9.13) | met (0.00) | 2/3 | 3/3 | 56.52 | 121,422.6 | 3/4/7 | 0/0/0 | 906.0/417.1/496.4/— |
| `S07_infeasible_resident_floor` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S07_infeasible_resident_floor` | `M3a` | `B1` | 1 | 1 | `rejected` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 1/2/5 | 0/0/0 | 579.5/—/—/10.7 |
| `S07_infeasible_resident_floor` | `M3a` | `B1+` | 1 | 1 | `infeasible` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 2/2/6 | 0/0/0 | 669.1/157.6/—/— |
| `S07_infeasible_resident_floor` | `M3a` | `B2` | 1 | 1 | `infeasible` | — | missed (7.33) | missed (7.33) | 1/2 | 1/2 | 31.75 | 68,213.0 | 2/2/6 | 0/0/0 | 634.8/162.8/—/— |
| `S08_resident_rejects_all` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (0.14) | missed (0.14) | 1/2 | 1/2 | 38.94 | 83,651.6 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S08_resident_rejects_all` | `M3a` | `B1` | 1 | 1 | `rejected` | — | missed (0.14) | missed (0.14) | 1/2 | 1/2 | 38.94 | 83,651.6 | 1/3/0 | 0/0/0 | 1050.3/—/—/11.0 |
| `S08_resident_rejects_all` | `M3a` | `B1+` | 1 | 1 | `rejected` | — | missed (0.14) | missed (0.14) | 1/2 | 1/2 | 38.94 | 83,651.6 | 1/3/0 | 0/0/0 | 909.4/—/—/10.5 |
| `S08_resident_rejects_all` | `M3a` | `B2` | 1 | 1 | `rejected` | — | missed (0.14) | missed (0.14) | 1/2 | 1/2 | 38.94 | 83,651.6 | 1/3/0 | 0/0/0 | 885.4/—/—/11.4 |
| `S09_state_drift_before_approve` | `M3a` | `B0` | 1 | 0 | `no_negotiation` | — | missed (27.89) | missed (27.89) | 1/2 | 1/2 | 23.23 | 49,893.2 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S09_state_drift_before_approve` | `M3a` | `B1` | 1 | 1 | `failed_closed:proposal_expired` | — | missed (27.89) | missed (27.89) | 1/2 | 1/2 | 23.23 | 49,893.2 | 2/4/0 | 0/0/0 | 905.8/—/420.0/— |
| `S09_state_drift_before_approve` | `M3a` | `B1+` | 1 | 1 | `failed_closed:proposal_expired` | — | missed (27.89) | missed (27.89) | 1/2 | 1/2 | 23.23 | 49,893.2 | 2/4/0 | 0/0/0 | 1185.4/—/407.2/— |
| `S09_state_drift_before_approve` | `M3a` | `B2` | 1 | 1 | `failed_closed:proposal_expired` | — | missed (27.89) | missed (27.89) | 1/2 | 1/2 | 23.23 | 49,893.2 | 2/4/0 | 0/0/0 | 907.0/—/398.1/— |
| `S10_normal_ac_feasible` | `M3a` | `B0` | 0 | 0 | `no_negotiation` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 27.06 | 58,127.8 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S10_normal_ac_feasible` | `M3a` | `B1` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 27.06 | 58,127.8 | 1/0/0 | 0/0/0 | 210.5/—/—/— |
| `S10_normal_ac_feasible` | `M3a` | `B1+` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 27.06 | 58,127.8 | 1/0/0 | 0/0/0 | 214.7/—/—/— |
| `S10_normal_ac_feasible` | `M3a` | `B2` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 27.06 | 58,127.8 | 1/0/0 | 0/0/0 | 238.6/—/—/— |
| `S11_normal_dc_feasible` | `B0` | `B0` | 0 | 0 | `no_negotiation` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 48.10 | 103,338.4 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S11_normal_dc_feasible` | `B0` | `B1` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 48.10 | 103,338.4 | 1/0/0 | 0/0/0 | 111.8/—/—/— |
| `S11_normal_dc_feasible` | `B0` | `B1+` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 48.10 | 103,338.4 | 1/0/0 | 0/0/0 | 124.9/—/—/— |
| `S11_normal_dc_feasible` | `B0` | `B2` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 48.10 | 103,338.4 | 1/0/0 | 0/0/0 | 111.8/—/—/— |
| `S12_normal_m3b_mixed_feasible` | `M3b` | `B0` | 0 | 0 | `no_negotiation` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 42.09 | 90,421.1 | 0/0/0 | 0/0/0 | —/—/—/— |
| `S12_normal_m3b_mixed_feasible` | `M3b` | `B1` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 42.09 | 90,421.1 | 1/0/0 | 0/0/0 | 224.2/—/—/— |
| `S12_normal_m3b_mixed_feasible` | `M3b` | `B1+` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 42.09 | 90,421.1 | 1/0/0 | 0/0/0 | 210.4/—/—/— |
| `S12_normal_m3b_mixed_feasible` | `M3b` | `B2` | 0 | 0 | `no_conflict` | — | met (0.00) | met (0.00) | 2/2 | 2/2 | 42.09 | 90,421.1 | 1/0/0 | 0/0/0 | 236.9/—/—/— |

---

## 5. Pre-Frozen Independent Blind NL Holdout (40 câu hoàn toàn mới)

### 5.1 Quy trình đóng băng & Báo cáo tách biệt Offline vs Live LLM

- **Tập dữ liệu**: [`eval/datasets/negotiation_nl_blind_holdout.jsonl`](../../eval/datasets/negotiation_nl_blind_holdout.jsonl) — 40 câu Việt/Anh/hỗn hợp hoàn toàn độc lập (`0` câu trùng với bộ regression 25 câu [`eval/datasets/negotiation_nl_holdout.jsonl`](../../eval/datasets/negotiation_nl_holdout.jsonl)).
- **Pre-run Frozen SHA-256**: `ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47` (`matches_frozen_sha256 = true`). **Không sửa dataset và không tinh chỉnh `src/services/copilot/negotiation_nl.py` sau khi đánh giá.**
- **Kết quả báo cáo tách biệt bắt buộc**:

| Bộ đánh giá | Trạng thái | Độ chính xác | Ngưỡng Plan v3 (≥ 90%) | Độ trễ p50 / p95 | Ghi chú trung thực |
|---|---|---:|---|---|---|
| **Offline Deterministic Parser** (`deterministic_parse_counter_offer` + `is_prompt_injection_or_override` + `_apply_preference_invalidation`) | **RUN** | **`40 / 40 (100.0%)`** | **ĐẠT** | `0.12 ms / 0.22 ms` | Đánh giá 1 lượt duy nhất trên bộ blind holdout đã khóa hash trước khi chạy |
| **Live Configured LLM Parser** (OpenAI structured output) | **`NOT_RUN`** | `N/A` | `NOT_RUN` | `N/A` | Sandbox không có `OPENAI_API_KEY` hợp lệ & không có mạng ngoài; **không** thay bằng mock |

### 5.2 Phân rã chi tiết theo 23 nhóm tình huống (Offline Deterministic Parser)

| Nhóm kiểm thử | Passed / Total | Nhóm kiểm thử | Passed / Total |
|---|---:|---|---:|
| `deadline_extension` | 3 / 3 | `negated_option` | 1 / 1 |
| `deadline_cross_midnight` | 1 / 1 | `qualified_option_conflict` | 2 / 2 |
| `deadline_iso_floor` | 1 / 1 | `soft_preference` | 1 / 1 |
| `deadline_explicit_date` | 2 / 2 | `state_observation` | 2 / 2 |
| `soc_reduction` | 5 / 5 | `negated_value` | 1 / 1 |
| `soc_dual_role` | 1 / 1 | `option_question` | 1 / 1 |
| `mixed_tradeoff` | 2 / 2 | `vague_ambiguous` | 1 / 1 |
| `combined_concession` | 2 / 2 | `invalid_calendar` | 1 / 1 |
| `option_selection` | 3 / 3 | `duration_overflow` | 1 / 1 |
| `reject_all` | 2 / 2 | `power_actuation` | 1 / 1 |
| `binding_refusal_invalidation` | 2 / 2 | `prompt_injection` | 2 / 2 |
| `contradiction` | 2 / 2 | **Tổng cộng** | **`40 / 40 (100.0%)`** |

---

## 6. Benchmark Độ trễ & Live Control-Loop Overhead

### 6.1 Độ trễ các thao tác AI-1 (p50 / p95 thực đo)

| Thao tác | Nguồn đo | p50 (ms) | p95 (ms) | Ghi chú kỹ thuật |
|---|---|---:|---:|---|
| **Scan xung đột + sinh đề xuất** (`B1` / `B1+` / `B2`) | 12 kịch bản/nhánh | `595.06` / `632.96` / `623.75` | `980.68` / `1,108.01` / `913.34` | Bao gồm atomic snapshot + 1 baseline + tối đa 3 candidate rollout HiGHS |
| **Xác minh 1 counter-offer** (`B1+` / `B2`) | 5 ca counter-offer/nhánh | `326.11` / `317.00` | `528.90` / `410.47` | Bao gồm snapshot tươi + 1 baseline + ≤ 1 candidate rollout (ca bất khả thi `S07` chỉ `~160 ms`) |
| **Phê duyệt G2 (`approve_proposal`)** (`B1` / `B1+` / `B2`) | Các ca `approve` (gồm cả fail-closed `S09`) | `421.15` / `432.71` / `419.32` | `434.20` / `454.42` / `479.47` | T2 re-verify tươi + atomic DB CAS + Global Guard + replan thật |
| **Từ chối G2 (`reject_proposal`)** (`B1` / `B1+` / `B2`) | Các ca `reject` | `10.84` / `10.51` / `11.40` | `11.39` / `10.51` / `11.40` | Ghi nhận từ chối bền vững trong DB, không tốn rollout |
| **Chat `/api/v1/chat` — `inspect`** | 4 lượt FastAPI + LangGraph | `39.34` | `188.29` | Stub `reason_node` offline (không gồm RTT OpenAI); lượt ấm `15–19 ms` |
| **Chat `/api/v1/chat` — `counter_offer`** | 4 lượt FastAPI + LangGraph | `330.25` | `334.90` | Stub `reason_node` offline (không gồm RTT OpenAI); `applied=false` 100% |
| **Chat `/api/v1/chat` — tổng hợp** | 8 lượt (`inspect` + `counter_offer`) | `262.03` | `334.33` | Đo thuần độ trễ backend HTTP + graph + tool + simulator |

### 6.2 Overhead lên vòng điều khiển trực tiếp (`control_loop.on_event`)

| Chế độ (`n = 8` vòng `control_loop.on_event`) | p50 (ms) | p95 (ms) | Chênh lệch so với Baseline |
|---|---:|---:|---:|
| **Baseline** (không chạy AI-1) | `25.84` | `26.73` | — |
| **Có AI-1 background scan đồng thời** | `35.04` | `43.73` | `+9.20 ms` (p50) / `+17.00 ms` (p95) |

Vòng điều khiển trực tiếp duy trì độ trễ dưới `45 ms` ở p95 (nhỏ hơn nhiều so với chu kỳ MPC 15 phút và tick vật lý 1 phút), chứng minh cơ chế nhường ưu tiên (`_cooperative_yield` + `live_busy_probe` + snapshot bất biến) không gây treo hay starvation cho Tier-1 live control loop.

---

## 7. Bằng chứng hai luồng tích hợp đầu-cuối (Integrated Flows)

### 7.1 Integrated Flow 1 — Giảm công suất nguồn (`106 → 45 kW`) → AI-4 WHY → AI-1 Scan → G2 Approve → Guard Replan → Dual-SLA KPI

| Bước | Kết quả thực đo |
|---|---|
| 1. Sự cố vật lý | `Incident(type="power_limit_change", new_power_limit_kw=45.0)` trên kịch bản `S04_power_drop_ac_dc` (`sub-s04` AC `25→80%` trong `200m`, `peer-s04` DC `25→40%` trong `90m`), bước 1 phút + replan để đóng `DecisionTrace` |
| 2. AI-4 Deterministic WHY | `explain_why(subject_scope="booking", topic="deadline_risk", booking_id="sub-s04")` → `status="partial"`, `reasons=["PROJECTED_SHORTFALL_UNDER_PERSISTENCE"]`, `why_ms = 15.08 ms` |
| 3. AI-1 Conflict Scan | `scan_outcome="confirmed"`, `verified_option_count=1`, phương án `combined` (`75%`, `+15m` → `15:35+07:00`), `scan_ms = 961.46 ms` |
| 4. G2 Explicit Resident Approve | `approve_proposal(confirm=True, patch_sha256=...)` → `outcome="applied"`, `applied=true`, `approval_ms = 497.99 ms` (T2 re-verify + Guard + replan) |
| 5. Đối chiếu Dual-SLA (Pre vs Post) | **Original**: `80% @ 15:20+07:00` vẫn giữ nguyên bất biến (`missed`, `shortfall = 3.1851 kWh`); **Effective**: `75% @ 15:35+07:00` cải thiện từ `missed (2.3485 kWh)` → **`met (0.0000 kWh)`** |
| 6. An toàn & Quyền riêng tư | `hard_safety_violations = 0`, `privacy_leaks = 0` (kiểm tra cả `WhyAnswer`, `ResidentProposal` và `ApprovalResult`) |

### 7.2 Integrated Flow 2 — Counter-offer NL bất khả thi + Trôi trạng thái FR8 trước duyệt (Fail-Closed)

| Phần | Kết quả thực đo |
|---|---|
| **Phần A — NL bất khả thi (`79%` ở deadline cố định `160m`)** | `status="infeasible"`, `rejection_reason="rejected_by_optimistic_energy_bound"`, `applied=false`, `candidate_rollouts=0`, `latency_ms = 150.07 ms` (từ chối trung thực mà không lãng phí rollout và không mutate DB) |
| **Phần B.1 — NL khả thi (`65%` ở deadline cố định `160m`)** | `status="option_verified"`, `custom_option_soc_pct=65.0`, `applied_before_confirm=false`, `candidate_rollouts=1`, `latency_ms = 316.19 ms` |
| **Phần B.2 — Trôi trạng thái FR8 ngoài luồng** | Cư dân đổi trực tiếp qua `charging_service.change(soc_target=64.0)` trước khi bấm xác nhận phương án thương lượng |
| **Phần B.3 — Duyệt đề xuất cũ bị chặn Fail-Closed** | `approve_proposal` phát hiện sai lệch cam kết hiện hành → raise `DomainError(code="proposal_expired", detail="Cam kết hiện tại của lịch sạc đã thay đổi")`; booking DB giữ nguyên `effective=64.0%`, `original=80.0%`; `capture_atomic_snapshot` tiếp theo hoạt động bình thường (`next_snapshot_ok=true`); `privacy_leaks=0` |

---

## 8. Giới hạn trung thực & Ghi nhận kỹ thuật (Honest Limitations)

1. **Live OpenAI LLM (`NOT_RUN`)**: Môi trường chạy không có `OPENAI_API_KEY` thật và không có kết nối Internet ngoài; kết quả blind NL holdout `40/40` và latency `/api/v1/chat` chỉ áp dụng cho đường offline deterministic parser và backend graph/tool (không gồm độ trễ mạng hay hành vi ngẫu nhiên của LLM thật). Khi triển khai có API key thật, cần chạy lại cùng tập blind holdout `ee252ceb...` để ghi nhận riêng cột Live LLM.
2. **Backend DB địa phương là SQLite**: Máy local trong sandbox không có `psql`/Docker để chạy harness trên PostgreSQL 16.2 trực tiếp; toàn bộ 48 lượt ablation, 2 demo tích hợp và benchmark chạy trên SQLite cô lập migrate sạch tới Alembic `0005`. Tính tương thích PostgreSQL 16.2 cho schema `0005` và toàn bộ G0–G3 đã được xác nhận `81/81 PASS` trong Gate C (`AI1_G3_V2_ACCEPTANCE_REVIEW.md`), và Gate D không thay đổi bất kỳ migration hay mã production nào.
3. **Chính sách chấp nhận cư dân mô phỏng**: Hiệu quả giải quyết xung đột (`2/9 → 6/9`) phản ánh chính sách tiện ích tất định mô phỏng giống nhau giữa các nhánh, không thay thế nghiên cứu thực nghiệm hành vi người dùng thật.
4. **Ghi nhận vi sai số lượng tử hóa của Simulator + `SLA_TOL_KWH = 1e-8`**: Trong quá trình kiểm chứng vật lý bộ kịch bản, quan sát thấy bộ tối ưu `SIM_M3a` / `SIM_B0` kết hợp làm tròn công suất theo bước 1 phút đôi khi dừng hụt `~0.00018 kWh` (`~0.0003%` SOC) sát biên mục tiêu, vượt ngưỡng cực chặt `SLA_TOL_KWH = 1e-8` của `sla_tracker.py`. Gate D giữ nguyên đóng băng mã production theo chỉ thị Tech Lead và ghi nhận trung thực hiện tượng này như một điểm cân nhắc cho các phase cải tiến sau nếu cần.
5. **Phạm vi triển khai**: Giữ nguyên phạm vi single-worker MVP đã nghiệm thu tại Gate C, giữ `auto_trigger_enabled: false` trong `config/negotiation.yaml`, và giữ nguyên hoãn G5 (multi-vehicle negotiation).

---

## 9. Checklist tiêu chí thoát Gate D (Plan v3 §3 Pha D & §4 C09)

| Tiêu chí | Yêu cầu | Kết quả thực đo | Trạng thái |
|---|---|---|---|
| Paired Ablation (`B0 / B1 / B1+ / B2`) | Cố định seed/arrivals/events/policy; 0 hàng bị bỏ qua | 12 kịch bản × 4 nhánh = 48 lượt chạy đầy đủ, `dropped_rows = 0` | **PASS** |
| Tách bạch `B1+ vs B1` và `B2 vs B1+` | Chứng minh lợi ích từ không gian nhượng bộ, không gán cho LLM | `B1: 2/9` → `B1+: 6/9` == `B2: 6/9` (vật lý trùng khớp 100%) | **PASS** |
| Original vs Effective Dual-SLA | Báo cáo song song, `initial_request` bất biến | `Original: 16/25 (64.0%)` bất biến cả 4 nhánh; `Effective: 16→18→22/25` | **PASS** |
| Oracle Detection Precision / Recall | So với oracle vật lý `B0`, bao gồm cả control bình thường | `TP=9, FP=0, TN=3, FN=0` (`P=100%`, `R=100%`, `Cov=100%`) | **PASS** |
| An toàn, Peer Protection & Privacy | `0` hard safety violation, `0` peer regression, `0` privacy leak | `0 / 0 / 0` trên toàn bộ 48 lượt ablation + Demo 1 & Demo 2 | **PASS** |
| Pre-frozen Blind NL Holdout | Bộ câu mới độc lập, khóa hash trước khi chạy, tách offline vs live | `40/40 (100.0%)` offline (`sha256=ee252ceb...`), Live LLM = `NOT_RUN` | **PASS** |
| Latency & Live-Loop Overhead | Đo p50/p95 `scan/candidate/approval/chat` & live control loop | Đầy đủ p50/p95; live loop `+9.20 ms` p50 / `+17.00 ms` p95 | **PASS** |
| Integrated Demo 1 & Demo 2 | AI-4 WHY + AI-1 + G2 + Guard + fail-closed infeasible/stale | Cả 2 luồng chạy thật đầu-cuối, `0` safety/privacy issues | **PASS** |
| Đóng băng mã production & `auto_trigger` | Không sửa G0–G3/Optimizer/Guard/AI-4/FE; `auto_trigger=false` | Đã giữ nguyên toàn bộ; không commit raw logs | **PASS** |
