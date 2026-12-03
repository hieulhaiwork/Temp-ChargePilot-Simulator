# Evaluation & Benchmarking (`eval/`)

Thư mục `eval/` quản lý toàn bộ công cụ kiểm chứng offline/online, benchmark thuật toán, bộ test eval (`eval/tests/`) và kho bằng chứng đóng băng (`eval/evidence/`).

> **Nguyên tắc trung thực:** Số liệu từ **offline stub** (`OPENAI_API_KEY=""`, `LLM_PROVIDER=mock`) chỉ xác nhận pipeline chạy đúng và không bị crash — **không** phải đánh giá chất lượng LLM thật.

---

## 1. Phân loại 6 nhóm đánh giá & bằng chứng

| Nhóm | Công cụ / Đường dẫn | Mục đích & Giới hạn |
|---|---|---|
| **1. Offline Template Smoke** | `eval/run_eval.py --smoke --out <tmp>` | Thực thi pipeline LangGraph offline stub (10 ca mẫu), xác nhận 0 lỗi thực thi (exit `2` nếu có exception hoặc dataset rỗng), kiểm cấu trúc report và bảo vệ đường dẫn sinh mặc định `eval/results/report.md` (cả khi có mặt lẫn vắng mặt ở clean checkout). Dùng trong CI; không đo chất lượng AI thật. |
| **2. Actual AI Evaluation** | `eval/run_agent_eval.py`, `eval/ai1/run_g4_eval.py`, `eval/ai4/` | `--offline` xác thực 55 ca có nhãn (`eval/datasets/charging_requests.jsonl`) + ngưỡng `eval/thresholds.yaml`. AI-1 G4 (`eval/ai1/run_g4_eval.py`) chạy đối chứng ghép cặp 48 lượt `B0`/`B1`/`B1+`/`B2` và bộ blind NL holdout 40 câu (`eval/datasets/negotiation_nl_blind_holdout.jsonl`). Đánh giá với live LLM thực hiện khi cấu hình `OPENAI_API_KEY` thật (hiện `NOT_RUN`). |
| **3. Research Benchmark** | `eval/run_benchmark.py` | Chạy benchmark các policy trong `src/optimizer/registry.py` (`B0`, `M2b`, `M3a`, `M3b`) trên `HybridStation` với `--strict-incidents`. Xuất ra `eval/results/benchmark.{json,md}` (`kind: generated`, chưa phải baseline). |
| **4. Performance Benchmark** | `scripts/measure_showcase.py`, `eval/evidence/g6-a-showcase/`, `eval/evidence/g6-b-showcase/` | Đo độ trễ đọc trạm khi Battle chạy, thời gian chạy Battle và CPU của Interactive Showcase (`hybrid_9port`, SQLite WAL, 12 lượt JSON khoá SHA-256). |
| **5. Frozen Versioned Evidence** | `eval/evidence/2026-11-24-unified-core-frozen-baseline/` | Baseline bất biến (100 lượt chạy trên 4 cổng `CP-01`, `manifest.json` + `benchmark.json`) mà `GET /api/v1/simulation/benchmark` đọc trực tiếp và Docker image đóng gói nguyên vẹn. |
| **6. Generated Temporary Outputs** | `eval/results/` (gitignored, trừ `.gitkeep` và `archive/`) | Thư mục chứa đầu ra tạm khi chạy cục bộ (`benchmark.{json,md}`, `report.md`, `ai1/`). Khi chạy thử hoặc chạy CI, luôn truyền `--out <thư mục tạm>`. |

Chi tiết toàn bộ các nhóm bằng chứng lịch sử và chuẩn tạo evidence mới: [`eval/evidence/README.md`](evidence/README.md).

---

## 2. Các lệnh thường dùng

```bash
# 1. Bộ kiểm thử eval/tooling đầy đủ (30 ca: AI-1 G4, eval scripts + R1/R2 smoke, refactor tools)
make eval-test

# 2. Kiểm tra dataset & ngưỡng F1 offline (không gọi LLM)
make eval-agent
# tương đương: OPENAI_API_KEY="" python eval/run_agent_eval.py --offline --out /tmp/agent-eval

# 3. Smoke pipeline template offline (fail nếu có exception, dataset rỗng, report hỏng hoặc chạm report mặc định)
OPENAI_API_KEY="" python eval/run_eval.py --smoke --out /tmp/eval-report.md

# 4. Benchmark nghiên cứu trên cấu hình Showcase 9 cổng (xuất tạm, không chạm frozen baseline)
python eval/run_benchmark.py \
  --station-profile hybrid_9port \
  --scenario-purpose battle \
  --scenarios hybrid_evening,hybrid_power_drop \
  --strategies B0,M3a \
  --seeds 42 \
  --strict-incidents \
  --out /tmp/bench-s9
```

> Lưu ý: `eval/run_eval.py` và `eval/run_agent_eval.py` coi mọi giá trị `OPENAI_API_KEY` khác rỗng là key thật. Khi chạy offline, luôn đặt `OPENAI_API_KEY=""`.
