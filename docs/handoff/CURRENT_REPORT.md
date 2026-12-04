# G7.6 — Nghiệm thu tích hợp cuối

**G7.6 v2 · HANDOFF_READY** · Browser E2E và Docker final PASS trên PostgreSQL test riêng. Kết quả do Codex chạy và chờ reviewer độc lập cùng Human nghiệm thu.

## G7.6 v1

Human và reviewer xác nhận 1.216 backend, 37 eval, 183 simulator, 111 frontend và 7 tooling PASS. Ruff, format, docs, OpenAPI và frontend build PASS. Archive restore 37/37, protected checksums 231/231, benchmark lịch sử 16/16 và CP-01 hiện hành 12/12 PASS. Pre-G7 timing MATCHED, measurement smoke/full hoàn tất và PostgreSQL teardown PASS. Verifier dừng ở Browser E2E với exit 1. Docker final khi đó NOT_RUN.

Evidence v1 ở `/tmp/chargepilot-g76-verify.ylgufl8s/`, gồm `run-status.json`, `measurement-full.json`, `measurement-smoke.json` và `pre-g7/comparison.json`.

## G7.6 v2

- Browser harness đặt `G7_TEST_SCHEMA` và `TEST_DATABASE_URL` trong tiến trình seed, rồi khôi phục environment. Playwright dùng bộ đệm Chromium đủ cho response Battle thật.
- Docker harness chuẩn hóa hai cách PostgreSQL biểu diễn cùng phép cast mảng trong CHECK constraint sau restore. Vẫn so sánh toàn bộ định nghĩa và dùng phép kiểm tra hash hiện có.
- Browser E2E **PASS** trên Next.js production build, Chromium, Uvicorn và PostgreSQL thật. Kiểm credential hai vai trò, WebSocket, xe sở hữu, role isolation, AI-1 SSE mock và refusal, quote và xác nhận booking, clock hold/release, AI-4 WHY, Battle B0 vs M3a, Live isolation và browser exceptions.
- Docker final **PASS** cho startup/readiness, auth, Battle provenance trong image thiếu `.git`, upgrade 0010 → 0011, hai run tuần tự, account và xe giữ nguyên, booking scope, backup/restore 22 bảng và 92 constraint.
- Focused regression **PASS** với 9 pytest tooling, Ruff, format và syntax JS/Bash. Comparator nhận diện đủ 92 định nghĩa tương đương và phát hiện đổi literal, type hoặc tên. Teardown **PASS** trên cả sáu project đã tạo, với 0 test schema trước khi xoá và 0 container/network của từng project sau teardown.

Evidence v2 ở `/tmp/chargepilot-g76-v2.4oenyaSs/`, gồm `remediation-status.json`, `browser-4/browser.json`, `docker-3/docker-final.json` và terminal logs theo lượt. V2 chỉ sửa harness. Full verifier và live LLM **NOT_RUN** cho v2. Reviewer đối chiếu evidence hai lượt trước khi Human quyết định G7.6. [Tiêu chí](G7_RELEASE_PLAN.md).
