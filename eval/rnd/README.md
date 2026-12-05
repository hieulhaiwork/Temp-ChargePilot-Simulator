# eval/rnd — Showcase R&D measurement harness (contract SRC-1.0)

Công cụ đo dùng chung cho mọi so sánh A0 (Showcase Original) / B-safe / Bn (Showcase R&D). Contract khoá:
[`CONTRACT_SRC-1.0.md`](CONTRACT_SRC-1.0.md) (SHA-256 `b7d77dde…`). Không sửa contract; phiên bản mới phải là file mới.

| Script | Tầng | Việc |
|---|---|---|
| `t1_optimizer_bench.py` | T1 | Chạy `simulation_service.run_scenario` (đường Battle) trong app đã claim run; ghi KPI, latency quyết định, vi phạm, fallback |
| `t1_summarize.py` | T1 | Trung bình theo kịch bản × policy, Δ ghép cặp theo seed + KTC 95 % |
| `t2_t3_system.py` | T2/T3 | Backend thật (uvicorn 1 worker, PostgreSQL riêng), latency booking, đồng thời, nhất quán DB theo run, restart, nghiệp vụ |
| `gate_compare.py` | Gate | So mọi trường không phải latency/định danh giữa candidate và tham chiếu (G0 / parity); báo trường chỉ có ở một phía và dòng thiếu tham chiếu; exit 1 nếu có khác biệt |
| `safe_a01_forensics.py` | Safety | Tái lập + pháp y SAFE-A-01 (S4 seed 102, M2b) |

Chỉ dùng trong môi trường cô lập (`D:\VIN\SHOWCASE_RND_ENV`); không trỏ vào DB dùng chung. Script không được import bởi `src/`.
Holdout (`--holdout`) chỉ chạy một lần ở đánh giá cuối với candidate đã khoá.

```bash
python eval/rnd/t1_optimizer_bench.py --port 55442 --pw-file <env>/run/pg_test.pw --out <file.jsonl> --label Bn [--policies B0,M3a] [--only S1_evening16] [--seeds 42]
python eval/rnd/t1_summarize.py <file.jsonl> <summary.md> <summary.json>
python eval/rnd/t2_t3_system.py --env-dir <env> --pg-port 55442 --db chargepilot_showcase_rnd --api-port 18102 --label Bn --out-dir <dir> [--provision]
```

## Quy ước và giới hạn metric (ghi theo QA PR-E1)

- **`fallback_frequency`** (T1): tỉ lệ số lần gọi `scheduler.plan` có **ít nhất một** fallback (một cờ cho mỗi lần gọi,
  không đếm theo vùng): cờ bật khi bất kỳ vùng nào có `fallback_reason` khác rỗng hoặc `deadline.fallback`. Mẫu số là số lần
  gọi `scheduler.plan`, không phải số phần tử `replan_durations_s`; hai số có thể lệch. `fallback_decisions` = tử số.
  Nhánh `REJECTED_BEFORE_APPLY` (Guard từ chối, giữ an toàn 0 kW) **không** tính là fallback; nó được đếm trong
  `rejected_allocation_count` / `hard_violations`.
- **`db_consistency`** (T2/T3) hẹp hơn định nghĩa contract §5. Hiện kiểm: (1) mỗi run không có resident có >1 booking
  active; (2) mỗi run không có connector có >1 dòng `bookings.status='charging'`; (3) mọi dòng `decision_log` trỏ tới run
  tồn tại. **Chưa** kiểm chồng lấn trong `schedule_plans` hiện hành, chưa xác nhận `decision_log` thuộc run hiện hành, và
  chưa đối chiếu số booking qua API với số dòng DB (phần đối chiếu API nằm riêng trong `station_consistency`). A và B dùng
  cùng harness nên vẫn so sánh được với nhau; không diễn giải metric này là "nhất quán DB đầy đủ".
- **Latency booking `e2e_ms`** = tổng round-trip HTTP của quote + confirm + đọc `bookings/current`, mỗi phần đo trong
  `Api.call()` (không gồm parse/ghi trace).
