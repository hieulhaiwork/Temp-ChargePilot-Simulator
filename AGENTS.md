# AGENTS.md — ChargePilot (P-019)

Tài liệu quy tắc dùng chung và duy nhất cho **mọi AI coding agent** (Claude Code, Codex, Gemini, Antigravity, Cursor, Copilot) làm việc trên kho mã ChargePilot (`feature/demo-showcase` — **Interactive Showcase**). `CLAUDE.md` và `GEMINI.md` ở gốc chỉ là adapter trỏ về tệp này.

Các quy tắc bổ sung theo thư mục (áp dụng thêm khi làm việc tại thư mục đó):
- [`frontend/AGENTS.md`](frontend/AGENTS.md) — Next.js 16 + Interactive Showcase frontend.
- [`src/simulator/AGENTS.md`](src/simulator/AGENTS.md) — Unified Core simulator standalone & CLI nghiên cứu.

---

## 1. Tiếp nhận công việc (Takeover Protocol — bắt buộc)

Mọi agent trước khi sửa bất kỳ tệp nào phải làm đúng thứ tự:

1. Đọc tệp này (`AGENTS.md`) và mục checkpoint hiện hành trong [`docs/handoff/HANDOFF.md`](docs/handoff/HANDOFF.md).
2. Kiểm tra trạng thái Git thực tế trước mọi thao tác:
   ```bash
   git status --short
   git diff --stat
   git rev-parse --abbrev-ref HEAD
   git rev-parse --short HEAD
   ```
3. Đối chiếu kết quả Git với `HANDOFF.md`. Nếu có sai lệch, phân loại `MINOR` / `RECOVERABLE` / `BLOCKING` theo `HANDOFF.md` §0; **repository luôn thắng checkpoint**. Mọi agent dùng chung một workspace cục bộ — thay đổi chưa commit là công việc hợp lệ của agent khác.
4. Kiểm tra phạm vi quyền được duyệt, nhận khoá chỉnh sửa tại `HANDOFF.md` trước khi sửa file, và chỉ làm đúng trong phạm vi gate được giao.
5. Đọc thêm tài liệu chuyên sâu khi task cần (ví dụ [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md), [`docs/FEATURE_REGISTRY.md`](docs/FEATURE_REGISTRY.md), [`docs/communication/HUMAN_AGENT_COMMUNICATION.md`](docs/communication/HUMAN_AGENT_COMMUNICATION.md)). Không tự ý làm lại audit khi bằng chứng hiện có còn hiệu lực.
6. Hoàn tất công việc chỉ đạt `HANDOFF_READY` khi đã cập nhật đủ kết quả, bằng chứng, trạng thái Git, việc tiếp theo và **nhả khoá chỉnh sửa** trong `HANDOFF.md`. Agent viết code/tài liệu không tự review độc lập phần của mình.

---

## 2. Giới hạn phê duyệt của Human Supervisor (cấm tự thực hiện)

Không được thực hiện khi chưa có duyệt tường minh của người giám sát:
- `git reset`, `git clean`, `git stash`, `git checkout` / `git restore` làm mất hoặc ghi đè thay đổi chưa commit.
- `git commit`, `git push`, `git merge`, `git rebase`, mở PR, sửa trigger deploy CI, hoặc triển khai production/public.
- Sửa đổi ngoài phạm vi gate đã duyệt, tái đưa vào các chế độ đã loại bỏ (Normal Operation, Forecast, product Replay Mode, Experiment Mode), dùng managed/public PostgreSQL khi chưa được duyệt, hoặc tự duyệt ADR. G7.1 Human chỉ cho phép PostgreSQL checkpoint cô lập, không chuyển dữ liệu lịch sử.
- Tắt hoặc vượt qua hook ghi AI log (`.claude/`, `.cursor/`, `.codex/`, `.gemini/`, `.github/hooks/`), dùng `--no-verify`, hoặc sửa/xoá lịch sử `.ai-log/` và hồ sơ nộp BTC. Luôn mở công cụ AI tại thư mục gốc repository, không mở bên trong `frontend/`.

---

## 3. Bất biến kỹ thuật được bảo vệ (Protected Invariants)

- **Code là nguồn sự thật kỹ thuật:** Code trong `src/` và `frontend/src/` luôn thắng tài liệu `.md` khi có mâu thuẫn; khi phát hiện lệch phải báo rõ.
- **Phạm vi sản phẩm hiện hành:** Nhánh `feature/demo-showcase` chỉ phục vụ **Interactive Showcase** trên route `/` (một Primary Live Runtime, một worker FastAPI, PostgreSQL + Alembic (G7.1: một run mới duy nhất, local-only), persona cục bộ có khoá loopback, Battle Operator-only tách biệt hoàn toàn).
- **Unified Core & Optimizer đóng băng (ADR-018, ADR-019):** Một kernel duy nhất `StationKernel` (`src/simulator/core/kernel.py`) cho cả backend `HybridStation` (`src/simulator/hybrid_station.py`) và CLI nghiên cứu `HybridSimulator` (`src/simulator/hybrid.py`). Nguồn policy duy nhất là `src/optimizer/registry.py` (`B0`, `M2b`, `M3a`, `M3b` đóng băng version `"1"`). Không sửa toán học tối ưu, vật lý sạc, tham số solver hay để optimizer đọc trực tiếp ground-truth SOC. Simulator phải giữ biên chạy độc lập (không FastAPI / DB / LLM).
- **Guard là chokepoint duy nhất (ADR-002):** Mọi lệnh điều khiển trạm ở backend đi qua `src/guard/dispatcher.py` → `StationActuator.apply_commands`. Ranh giới import được khoá bởi `tests/test_architecture.py`. Fail-safe sau khi áp (`guard.after_apply_failsafe`) và kiểm tra vật lý (`src/guard/physical/validator.py`) không được nới lỏng.
- **Phân quyền & AI an toàn (ADR-006, ADR-013, ADR-014):** `resident_id` và role lấy từ JWT phía server, LLM không thể đọc/ghi giả mạo. Năng lượng kWh do code tính (`src/services/energy.py`). AI-1 giữ consent/ownership và phê duyệt tường minh; AI-4 WHY/WHAT-IF/HOW-TO đọc `DecisionTrace` và sandbox chỉ đọc (`applied=false`). Prompts nằm ở `prompts/*.md`, không nhúng prompt dài trong Python.
- **Dữ liệu, API & Dependency (ADR-003, ADR-005, ADR-008, ADR-009):** ORM chỉ ở `src/db/` và `src/services/repository.py`; schema chỉ đổi qua Alembic trên PostgreSQL; không dùng SQLite fallback. G7.1–3 chưa có run-scoped persistence, cấm sử dụng như shared product; ADR-023 vẫn Proposed. Tham số trạm/kịch bản/xe/giá nằm ở `config/`. Mọi thay đổi API/schema phải chạy `python scripts/export_openapi.py` và `cd frontend && npm run gen:api`. Manifest dependency thống nhất duy nhất là `requirements.txt` qua `scripts/dependencies.py` (`backend` / `runtime` / `simulator`).
- **Tính toàn vẹn bằng chứng & kiểm chứng trung thực:** Không bịa kết quả chạy, không tái sinh frozen baseline để ép checksum khớp, không mô tả kết quả offline stub là chất lượng LLM thật. Ghi rõ trạng thái `PASS` / `FAIL` / `NOT_RUN` cho từng cổng kiểm tra.

---

## 4. Giao tiếp với người giám sát (HACP)

Áp dụng [`docs/communication/HUMAN_AGENT_COMMUNICATION.md`](docs/communication/HUMAN_AGENT_COMMUNICATION.md) khi báo cáo cho người giám sát (không áp cho chatbot cư dân):
- Trả lời thẳng câu hỏi/trạng thái ở câu đầu, tiếng Việt dễ hiểu, giữ nguyên định danh kỹ thuật tiếng Anh cần thiết.
- Thứ tự ưu tiên: **Cần quyết → Rủi ro → Kết quả → Việc tiếp → Tham chiếu kỹ thuật**.
- Tách rõ phần đã xác minh và phần chưa xác minh (`NOT_RUN`); chỉ hỏi khi thực sự cần quyết định.

---

## 5. Lệnh kiểm chứng nhanh

```bash
make check               # TEST_DATABASE_URL riêng đã cấu hình; ruff check + ruff format --check + pytest tests/ + guidebook docs-check
make docs-check-product  # scripts/check_docs.py --all (guidebook + product docs F06)
make openapi-check       # kiểm tra khớp frontend/openapi.json
make eval-agent          # eval/run_agent_eval.py --offline
make eval-test           # pytest eval/tests/ biệt lập
make web-check           # frontend lint + typecheck + vitest + Turbopack build
```

Khởi chạy Interactive Showcase cục bộ (loopback persona + PostgreSQL checkpoint cô lập): xem Quick Start duy nhất tại [`README.md`](README.md#4-khởi-chạy-nhanh-quick-start).

---

<!-- BEGIN P019-DISTILLATION-LOCAL-RULES -->
## 6. Agent Knowledge Library (external, local only)

Distilled agent-framework knowledge from this project was migrated on 2026-11-19 to `D:\VIN\Agent-Knowledge-Library` (outside this repo; the former `agent-distillation/` directory was removed). Before using, adapting, recommending, extending, implementing or integrating any distilled mechanism or framework (`M-001`…`M-022`, including `M-005` action-authorization-gate), follow `D:\VIN\Agent-Knowledge-Library\SOURCE_USE_POLICY.md`, then read `D:\VIN\Agent-Knowledge-Library\integration-guides\P-019.md`. Do not copy the library into this repo. `M-005` v1.1.0-rc is `RESTRICTED_PILOT` / `NOT_VALIDATED` / `NOT_PRODUCTION_READY`; integration needs separate owner approval plus prerequisites `PR-1`…`PR-6` and `PR-D3`. Never run `git add`, `git commit`, `git push`, `merge`, `rebase`, `checkout`, `reset`, `cherry-pick`, `stash`, or create PRs for that program; never modify existing product source on the program's behalf; do not publish or upload library artifacts without explicit approval.
<!-- END P019-DISTILLATION-LOCAL-RULES -->
