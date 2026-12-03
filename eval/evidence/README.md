# Kho bằng chứng ChargePilot (`eval/evidence/`)

> Chỉ mục toàn bộ các nhóm bằng chứng đã nghiệm thu và lưu trữ trong ChargePilot.
> **Bất biến:** Không đổi tên, không sửa tay và không tái sinh các baseline đóng băng để ép checksum khớp. Mọi kết quả chạy thử tạm thời đi vào `eval/results/` (gitignored) hoặc `/tmp`.

---

## 1. Danh mục các nhóm bằng chứng hiện có

| Thư mục / Nhóm | Mốc lịch sử | Phân loại | Tạo tác chính | Tái lập / Tham chiếu | Giới hạn |
|---|---|---|---|---|---|
| [`2026-11-24-unified-core-frozen-baseline/`](2026-11-24-unified-core-frozen-baseline/README.md) | Unified Core đóng băng (24/11, `a9def2f`) | **Runtime-required · Checksum-protected · Research baseline** | `manifest.json`, `benchmark.json` (100 lượt: 5 kịch bản × 4 policy × 5 seed trên 4 cổng `CP-01`) | `GET /api/v1/simulation/benchmark` đọc trực tiếp; đóng gói vào Docker image (F04); kiểm bởi `tests/test_eval_baseline.py` | Mốc regression Unified Core trên 4 cổng; 60/100 run là kịch bản legacy và tải vượt năng lực ⇒ không dùng để nghiệm thu MT1/chọn policy |
| [`g6-a-showcase/`](g6-a-showcase/g5-baseline.json) | Product Finalization G6-A (03/12) | **Checksum-protected · Performance baseline** | `g5-baseline.json` (SHA-256 `8feb12b6...`) | Đo bằng `scripts/measure_showcase.py` trên `hybrid_9port` trước tinh gọn G6-A | Môi trường WSL2 ASGI in-process, mock LLM |
| [`g6-b-showcase/`](g6-b-showcase/comparison.md) | Product Finalization G6-B (03/12, mirror `a38ed17`) | **Checksum-protected · Performance evidence · Submission evidence** | `manifest.json`, `comparison.md`, `diagnostics.json`, 12 tệp JSON đo G6-A vs G6-B (5 persona + 1 credential mỗi mốc) | `scripts/measure_showcase.py`; kiểm 12/12 SHA-256 theo `manifest.json` | WSL2 ASGI in-process, SQLite WAL, uvloop, mock LLM; không đại diện FPS trình duyệt, mạng công khai hay live LLM |
| `2026-11-23-refactor-phase3/`, `2026-11-23-refactor-phase3-baseline/`, `2026-11-24-unified-core-final-baseline/` | Refactor Unified Core Phase 3–4 (23–24/11) | **Checksum-protected · Historical reference** | `manifest.json`, `benchmark.json`, raw logs | Kiểm byte-copy & hash bởi `tests/test_eval_baseline.py` | Giữ nguyên bản để truy vết trước khi khoá frozen baseline |
| [`2026-11-22/`](2026-11-22/README.md) & `../results/archive/2026-11-22-pre-refactor/` | Pre-refactor `LiveStation` + LP A–D (22/11) | **Historical · Golden provenance · Archive** | `AGENT_MANUAL_EVAL.md`, raw sim-hardware, archive benchmark A–D | Đọc bởi `scripts/refactor/run_sim_kpi_gate.py --evidence` & `eval/build_simulator_evidence.py` | Kiến trúc `LiveStation` + LP A–D đã xoá; không trộn số liệu với Unified Core |
| `2026-11-21/`, `2026-11-23/`, `2026-11-23-refactor-{llmchat,phase1,phase2,phase4}/` | Nghiên cứu SC-16 & Refactor Phase 1–4 (21–23/11) | **Historical · Reproduction** | `RD_RERUN.md`, `ARCHIVE_LABELS.md`, logs AST & golden | Báo cáo trong `docs/refactor/`; công cụ `scripts/refactor/` | Chỉ mang tính lịch sử; không đại diện trạng thái Interactive Showcase |
| `2026-11-24-ai4-{p0,4-0,4-0-remediation,4-1,4-1-remediation,4-2a}/`, `2026-11-25-ai4-4-2b/`, `2026-11-26-ai4-4-4a/` | Triển khai AI-4 các cổng (24–26/11) | **Historical · Gate evidence** | Manifest, SHA, script `verify.sh` / `run_gate.sh`, raw logs | Báo cáo tương ứng tại `docs/ai4/` | Gắn với commit/snapshot gốc từng cổng |
| `2026-11-26-ai4-g5/`, `2026-11-26-ai4-g6b/` *(chỉ có cục bộ / gitignored)* | AI-4 G5 & G6B (26/11) | **Historical · Local-only (`REVIEW_REQUIRED`)** | Các vòng log kiểm chứng cục bộ (442 tệp, ~62,4 MiB) | Báo cáo AI-4 G5/G6B lưu local (không track trong Git) | Chưa xoá; chờ Human chốt chính sách lưu trữ trước khi dọn cục bộ |

---

## 2. Chuẩn cấu trúc cho Evidence mới (Future Evidence Standard)

Mọi đợt đo lường hoặc nghiệm thu mới phải lưu theo cấu trúc thư mục có phiên bản:

```text
eval/evidence/YYYY-MM-DD-<gate-name>/
├── README.md        # Mục đích đo, phạm vi, phương pháp và giới hạn kết luận
├── manifest.json    # Source ref / diff hash, môi trường, config, seed, lệnh chạy và SHA-256 mọi artifact
├── summary.md       # Bảng tổng hợp có đơn vị rõ ràng và cách tái lập
└── raw/             # Chỉ chứa dữ liệu gốc duy nhất hoặc được test/gate đọc trực tiếp
```

- Không đưa đầu ra scratch/tạm thời (`eval/results/`, thư mục đầu ra nghiên cứu của simulator, `.local/`) vào Git.
- Không trộn số liệu giữa các topology khác nhau (4 cổng `CP-01` vs 9 cổng `hybrid_9port`) hoặc giữa `HybridSimulator` và `HybridStation` khi khác `TimeConfig`.
