# Evaluation & Benchmarking (`eval/`)

Thư mục `eval/` quản lý toàn bộ công cụ kiểm chứng offline/online, benchmark thuật toán, bộ test eval (`eval/tests/`) và kho bằng chứng đóng băng (`eval/evidence/`).

> **Nguyên tắc trung thực:** Số liệu từ **offline stub** (`OPENAI_API_KEY=""`, `LLM_PROVIDER=mock`) chỉ xác nhận pipeline chạy đúng và không bị crash — **không** phải đánh giá chất lượng LLM thật.

---

## 1. Phân loại 6 nhóm đánh giá & bằng chứng

| Nhóm | Công cụ / Đường dẫn | Mục đích & Giới hạn |
|---|---|---|
| **1. Offline Template Smoke** | `eval/run_eval.py --smoke --out <tmp>` | Thực thi pipeline LangGraph offline stub (10 ca mẫu), xác nhận 0 lỗi thực thi (exit `2` nếu có exception hoặc dataset rỗng), kiểm cấu trúc report và bảo vệ đường dẫn sinh mặc định `eval/results/report.md` (cả khi có mặt lẫn vắng mặt ở clean checkout). Dùng trong CI; không đo chất lượng AI thật. |
| **2. Agent regression và đánh giá AI** | `eval/run_agent_eval.py`, `eval/ai1/run_g4_eval.py`, `eval/ai4/` | `--legacy-fixture --offline` xác thực 55 ca lịch sử (`eval/datasets/charging_requests.jsonl`) và ngưỡng `eval/thresholds.yaml`. AI-1 G4 (`eval/ai1/run_g4_eval.py`) chạy đối chứng ghép cặp 48 lượt `B0`/`B1`/`B1+`/`B2` và bộ blind NL holdout 40 câu (`eval/datasets/negotiation_nl_blind_holdout.jsonl`). Đánh giá live LLM với dataset phù hợp catalog sản phẩm hiện `NOT_RUN`. |
| **3. Research Benchmark** | `eval/run_benchmark.py` | Chạy benchmark các policy trong `src/optimizer/registry.py` (`B0`, `M2b`, `M3a`, `M3b`) trên `HybridStation` với `--strict-incidents`. Xuất ra `eval/results/benchmark.{json,md}` (`kind: generated`, chưa phải baseline). |
| **4. Performance Benchmark** | `scripts/measure_showcase.py`, `eval/evidence/g6-a-showcase/`, `eval/evidence/g6-b-showcase/` | Đo độ trễ đọc trạm khi Battle chạy, thời gian chạy Battle và CPU của Interactive Showcase (`hybrid_9port`, SQLite WAL, 12 lượt JSON khoá SHA-256). |
| **5. Frozen Versioned Evidence** | `eval/evidence/2026-11-24-unified-core-frozen-baseline/` | Baseline bất biến (100 lượt chạy trên 4 cổng `CP-01`, `manifest.json` + `benchmark.json`) mà `GET /api/v1/simulation/benchmark` đọc trực tiếp và Docker image đóng gói nguyên vẹn. |
| **6. Generated Temporary Outputs** | `eval/results/` (gitignored, trừ `.gitkeep` và `archive/`) | Thư mục chứa đầu ra tạm khi chạy cục bộ (`benchmark.{json,md}`, `report.md`, `ai1/`). Khi chạy thử hoặc chạy CI, luôn truyền `--out <thư mục tạm>`. |

Chi tiết toàn bộ các nhóm bằng chứng lịch sử và chuẩn tạo evidence mới: [`eval/evidence/README.md`](evidence/README.md).

---

## 2. Các lệnh thường dùng

```bash
# 1. Bộ kiểm thử eval/tooling đầy đủ (AI-1 G4, eval scripts, refactor tools)
make eval-test

# 2. Kiểm tra dataset & ngưỡng F1 lịch sử (offline)
make eval-agent
python eval/run_agent_eval.py --legacy-fixture --offline --out /tmp/agent-eval-offline
# Chạy graph với mock LLM và kiểm các ngưỡng đã khóa
python eval/run_agent_eval.py --legacy-fixture --out /tmp/agent-eval-mock

# Dataset canonical v1 trên catalog fixture từ manifest seed
make eval-agent-canonical
python eval/run_agent_eval.py --canonical-fixture --out /tmp/agent-eval-canonical-mock

# 3. Smoke pipeline template offline (fail nếu có exception, dataset rỗng, report hỏng hoặc chạm report mặc định)
OPENAI_API_KEY="" python eval/run_eval.py --smoke --out /tmp/eval-report.md

# 4. Benchmark lịch sử G7.1 (historical catalog + synthetic provider mặc định)
python eval/run_benchmark.py \
  --station-profile hybrid_9port \
  --scenario-purpose battle \
  --scenarios hybrid_evening,hybrid_power_drop \
  --strategies B0,M3a \
  --seeds 42 \
  --strict-incidents \
  --out /tmp/bench-s9-history

# 5. Candidate G7.2: canonical seed fixture + profile DC tường minh (không claim DB)
python eval/run_benchmark.py \
  --station-profile hybrid_9port \
  --scenario-purpose battle \
  --catalog canonical-seed --dc-provider vinfast_profiles_v0_1 \
  --scenarios hybrid_evening,hybrid_power_drop --strategies B0,M3a --seeds 42 \
  --strict-incidents --out "$(mktemp -d)/g72-canonical"
```

Benchmark canonical-seed không mở DB và không giả run pin; nội dung revision được đối chiếu với PG thật ở test product. Manifest ghi source/catalog content và manifest hash, cấu hình/provider thực, fingerprint v2, raw workload và physical workload hash đã chuẩn hoá alias (không bỏ thông số vật lý). Legacy historical + profiles chỉ là counterfactual nghiên cứu. Canonical + synthetic bị từ chối; canonical cần output mới/rỗng. Không ghi vào evidence/archive. Bảng API baseline cũ vẫn đọc artifact đóng băng.

Flag `--legacy-fixture` dùng xe giả [DEMO-60 v1](../tests/fixtures/catalog/demo-60.v1.yaml) cho cả validator và graph trong tiến trình eval. Khi chạy graph, flag buộc dùng mock LLM. Lệnh chạy với catalog sản phẩm cần truyền `--dataset` tương thích. Với template smoke, đặt `OPENAI_API_KEY=""` theo ví dụ trên.

Bản canonical v1 giữ ID, nhóm, hành động, thời gian, SOC và ngưỡng của 55 ca. Mọi trường xe đã chọn, nhãn xe và tên `DEMO-60` được nhắc tường minh được chuyển thành `VINFAST_VF8_P001`. Dung lượng fixture lịch sử là 60.0 kWh, profile canonical là 60.13 kWh. Hai chế độ fixture được ghi trong report, chạy offline hoặc mock.

### G7.3 tariff mode

Historical default preserves the G7.2 cost fixture. To compare the weekly tariff on the exact same Monday workload, choose explicit `--tariff weekly-seed --reference-date 2026-11-23` with a new `--out`; Sunday example `--reference-date 2026-11-29`. Combine with `--catalog canonical-seed --dc-provider vinfast_profiles_v0_1` for product-like vehicle inputs. Seed benchmark is not a PostgreSQL claim; provenance includes tariff content, version and reference date.
