# 09 — Baseline Metric Contract (đăng ký trước, khoá trước khi đo)

**Phiên bản:** `SRC-1.0` · **Ngày khoá:** 2026-12-05 · **Hash của file này:** ghi trong `evidence/baseline/CONTRACT_LOCK.json`
(tính trước khi chạy bất kỳ phép đo baseline nào). Mọi sửa đổi sau khi đã đo phải thành phiên bản mới (`SRC-1.1` …), giữ bản cũ,
ghi lý do, và **không được áp ngược** cho kết quả đã đo. Candidate (Showcase R&D) đo bằng **đúng** contract này.

## 1. Đối tượng

| Môi trường | Commit | Vai trò |
|---|---|---|
| A — Showcase Original | tag `baseline/showcase-original-2026-12-05` = `79742d58d05f1470c04627c381fcdbcd36580d35` | Frozen baseline |
| B — Showcase R&D | `integration/showcase-rnd` (hiện = A) | Candidate, đo sau mỗi PR tích hợp |

Điều kiện chung bắt buộc cho so sánh A/B: cùng trạm `hybrid_9port` (`config/stations/hybrid_9port.yaml`), DC model
`vinfast_profiles_v0_1`, catalog `config/seeds/vehicle_models.v1.yaml`, tariff `config/seeds/tariffs.v1.yaml`, cùng kịch bản và
seed dưới đây, cùng máy, đo tuần tự (không chạy hai môi trường cùng lúc khi đo latency). Hash cấu hình/workload được ghi mỗi run.
Không sửa vật lý, catalog, tariff hay Guard để làm đẹp kết quả.

## 2. Tầng đo

| Tầng | Đường chạy | Mục đích |
|---|---|---|
| T1 Optimizer | `simulation_service.run_scenario` trong app đã claim run (cùng đường với Battle), in-process | KPI optimizer, latency quyết định, vi phạm |
| T2 System | Backend thật (`uvicorn`, 1 worker, PostgreSQL riêng), client HTTP | Latency booking, đồng thời, nhất quán DB, restart, tài nguyên |
| T3 Business | Kịch bản nghiệp vụ qua API (+ ảnh trình duyệt khi có) với tài khoản Resident/Operator | Năng lực nghiệp vụ có/không, đúng/sai |

## 3. Kịch bản và seed (T1) — cố định

| ID | Nguồn | Biến đổi trong harness (không sửa file cấu hình) | Seeds | Ghi chú |
|---|---|---|---|---|
| S1 `evening16` | `battle/hybrid_evening.yaml` | `seed` | 42, 101–110 | Battle hiện có |
| S2 `powerdrop16` | `battle/hybrid_power_drop.yaml` | `seed` | 42, 101–110 | Có sự cố nguồn + lỗi cổng |
| S3 `contention36` | `hybrid_evening` | `n_vehicles=36`, `seed` | 101–110 | Tải tương đương workload nghiên cứu S9 E1/E7 |
| S4 `contention60` | `hybrid_evening` | `n_vehicles=60`, `seed` | 101–105 | Tranh chấp cổng AC (vùng nghiên cứu ghi có lợi cho BBF) |
| H (holdout) | như S1–S4 | — | 201–210 | **Không chạy ở baseline.** Chỉ chạy một lần khi đánh giá candidate cuối, cho cả A và B |

Policy ở baseline A: B0, M2b, M3a, M3b (M3a = policy live mặc định; B0 = FIFO tham chiếu). Interactive `typical_day` có cùng cấu hình
16 xe/seed 42 với S1; harness ghi `workloadHash` để xác nhận trùng thay vì chạy lặp.

## 4. Định nghĩa metric T1

Ký hiệu: tập xe đã đến V; `a_i` giờ đến, `p_i` giờ cắm (None nếu không cắm), `d_i` deadline, `R_i` kWh yêu cầu, `D_i` kWh giao tới
deadline (từ `SessionOutcome`); frame = `ScenarioTraceFrame` mỗi phút.

| Metric | Định nghĩa | Nguồn |
|---|---|---|
| on_time_rate | KPI MT1 sản phẩm (`KpiReport.on_time_rate`) | `compute_kpis` |
| on_time_count | số xe khả thi có `R_i − D_i ≤ 0,05 kWh` (dung sai sản phẩm) | outcomes |
| energy_delivered_kwh | `KpiReport.delivered_energy_kwh` | KPI |
| energy_shortfall_kwh | `KpiReport.unmet_energy_kwh` | KPI |
| zero_energy_rate | tỷ lệ xe đã đến có `D_i < 0,01 kWh` | outcomes |
| wait_mean / wait_max (phút) | `p_i − a_i`; xe không cắm: `min(d_i, horizon_end) − a_i` (đánh dấu censored, có đếm riêng) | outcomes |
| ttfp_mean / ttfp_p90 (phút) | phút đầu tiên cổng của xe có `power_kw > 0` trừ `a_i`; không có điện: censored như trên | frames |
| overtaking_pairs | số cặp cùng vùng (AC/DC) với `a_i < a_j` và `p_j < p_i` (xe không cắm coi `p = +∞`) | outcomes + workload |
| fairness_jain | Jain trên `min(D_i/R_i, 1)` của xe khả thi | outcomes |
| fulfilment_p10 | phân vị 10 của `min(D_i/R_i, 1)` | outcomes |
| grid_utilization | trung bình `total_power / available_power` trên các phút có ≥ 1 xe cắm | frames |
| energy_cost_vnd, vnd_per_kwh | `KpiReport.energy_cost_vnd`; chia `delivered` | KPI |
| decision_latency p50/p95/p99/max (ms) | thời gian mỗi lần `control_loop` tính lại (`recorder.replan_durations_s`) | runtime recorder |
| hard_violations | `applied_constraint_violation_count + rejected_allocation_count`; kèm `sampled_power_over_limit_minutes` | `violations` |
| fallback_frequency | tỷ lệ quyết định có `fallback_reason` khác None ở chẩn đoán vùng của scheduler (B0–M3b: LP → equal share); candidate có Fallback E thì đếm thêm `deadline.fallback` | `scheduler.last_diagnostics` |

Gộp: trung bình theo seed và KTC t 95 % ghép cặp theo seed khi so A/B (cùng seed, cùng workload hash).

## 5. Định nghĩa metric T2

| Metric | Định nghĩa |
|---|---|
| quote_latency p50/p95/max | `POST /resident/quotes`, đo phía client, tuần tự, N = 20, sau 2 warm-up |
| confirm_latency p50/p95/max | `POST /resident/bookings` sau quote hợp lệ, tuần tự |
| e2e_booking_latency | quote + confirm + lần đọc `GET /resident/bookings/current` thấy booking |
| concurrent_success_rate | K cư dân khác nhau đồng thời quote→confirm (K = 8, K = 24): tỷ lệ 201 |
| stale_quote_rate | tỷ lệ 409 `proposal_expired`/`booking_conflict` trong lượt đồng thời |
| runtime_responsiveness | p95 `GET /operator/station` lặp mỗi 200 ms trong lượt đồng thời |
| db_consistency | SQL: không cổng nào có > 1 booking đang hoạt động cùng lúc trong `schedule_plans` hiện hành; ≤ 1 booking hiệu lực/cư dân; mọi `decision_log` có `run_id` của run hiện hành; số booking API = số dòng DB |
| restart_recovery | dừng backend, khởi động lại cùng DB: run cũ có trạng thái kết thúc, run mới `active`, tài khoản/xe còn, dữ liệu vận hành run cũ không replay (đúng thiết kế G7), thời gian tới `/ready` |
| cpu_mem | CPU time và RSS đỉnh của tiến trình backend trong mỗi bài T2 |

## 6. Kịch bản nghiệp vụ T3

B01 resident booking · B02 concurrent booking · B03 connector contention · B04 power contention · B05 late arrival · B06 deadline
change · B07 SOC target change · B08 consent accept/reject (AI-1) · B09 operator intervention (replan, manual assign, approvals) ·
B10 fault handling · B11 reservation lifecycle (quote/confirm/check-in/no-show/expire) · B12 restart recovery · B13 AI explanation
(AI-4 WHY). Mỗi kịch bản có kết quả `SUPPORTED_PASS / SUPPORTED_FAIL / NOT_SUPPORTED / NOT_RUN` kèm request/response.

## 7. Tiêu chí chấp nhận cho candidate (so với A, cùng contract)

Một capability chỉ được đề xuất đưa về Showcase chính khi **đồng thời**:
1. **An toàn (bắt buộc):** `hard_violations = 0` mọi run; không test an toàn nào đỏ; không tắt Guard/oracle.
2. **Không hồi quy nghiệp vụ:** mọi kịch bản T3 `SUPPORTED_PASS` ở A vẫn PASS ở B.
3. **Lợi ích chính** (ít nhất một): on_time_count tăng có KTC 95 % dưới > 0 ở ≥ 1 kịch bản S1–S4 **và** holdout H cùng dấu; hoặc
   năng lực T3 mới chuyển `NOT_SUPPORTED → SUPPORTED_PASS`; hoặc T2 cải thiện có ý nghĩa.
4. **Biên bảo vệ** (theo kiểm toán, BD-3 tạm thời): wait_max không tăng quá 60 phút; zero_energy_rate không tăng quá 2 điểm %;
   fairness_jain không giảm quá 0,02 — ở mọi kịch bản. Vi phạm ⇒ ghi `TRADE_OFF`, PO quyết, không tự chấp nhận.
5. **Latency:** decision max < 1 000 ms; quote p95 không xấu hơn A quá 2× ở T2 tuần tự.
6. Định nghĩa "sạc đủ" mặc định 0,05 kWh; báo thêm 1 kWh như phân tích độ nhạy (U-03), không dùng để đảo kết luận.

## 8. Quy tắc trung thực

Không chọn lại kịch bản/seed sau khi xem kết quả; run lỗi môi trường được ghi và chạy lại đúng một lần với lý do; kết quả âm được báo
cáo; số đo ghi kèm máy, commit, thời điểm, lệnh.
