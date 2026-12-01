# ChargePilot Hotfix V2

## Trạng thái bàn giao

Candidate là working tree của worktree riêng **review/develop-fix-bug-ai**, base **4ef837044ddbe496a97ad02d15c11d66f8b9fb5c**, tracking **origin/develop-fix-bug-ai**. Báo cáo của Tech Lead dùng mirror **1b84d685c289b59c6171af936ff1949b5afe316e**. Việc đối chiếu dựa trên hành vi và test của base địa phương. Hai tài liệu giao việc chưa được Git theo dõi. Checkpoint nhánh AI-1 cũ là sai lệch RECOVERABLE. [Chỉ thị Hotfix V2](CHARGEPILOT_CODEX_HOTFIX_V2_PROMPT.md) · [Review V1](CHARGEPILOT_HOTFIX_REACCEPTANCE.md)

Đây là kết quả tự kiểm chứng của Codex trên candidate chưa commit, chờ Tech Lead review độc lập. Các điểm tích hợp gồm HTTP/SSE, thẻ chat và kiểu OpenAPI, dịch vụ booking/repository, vòng đời AI-1, bằng chứng chat/WHY, receipt Guard, hạn ngạch WHAT-IF và cấu hình demo. H1/H2, kernel/physics, optimizer, prompts, migration, mặc định negotiation.yaml và phương pháp/dữ liệu G4 được bảo toàn tại các đường dẫn gốc.

## Checklist nghiệm thu

| Gate | Kết quả | Cách kiểm chứng |
|---|---|---|
| A1 | PASS | JSON và SSE đưa mã thẻ qua API đến frontend. Stale approve/reject, thiếu mã, sai chủ hoặc phiên, TTL, LLM đổi yêu cầu, dữ liệu thừa, quote hỏng hoặc bất khả thi và thay đổi trọng yếu đều được kiểm với điểm vào thật. Một lần approve hợp lệ ghi đúng booking SQLite và màn hình nhận đúng receipt. [API](../../tests/test_api/test_flows.py) · [Vitest](../../frontend/src/test/chat-resume.test.tsx) |
| A2 | PASS | Form và chat đều dùng khoá theo thao tác. Replay sau huỷ trả 409, hai yêu cầu cùng khoá tạo một lịch và yêu cầu với khoá mới vẫn đặt được lịch. Hồi quy form kiểm cả số sự kiện tạo lịch. [API](../../tests/test_api/test_flows.py) · [Cạnh tranh booking](../../tests/test_services/test_booking_concurrency.py) |
| B1 | PASS | Expiry trước và trong T2, lúc chờ khoá, trong parser/rollout counter-offer, cũng như tạm dừng đồng hồ và sự kiện an toàn chờ xử lý. Test dùng đồng hồ trạm giả định, simulator và SQLite thật. [G2](../../tests/test_services/test_ai1_g2_lifecycle.py) · [G3](../../tests/test_services/test_ai1_g3_negotiation_nl.py) |
| B2 | PASS | Phủ định theo mệnh đề Việt/Anh/hỗn hợp được chặn ở cả parser và nhánh grounding LLM. Giới hạn thời gian và mức pin tối thiểu vẫn có hiệu lực. G4 holdout 40/40. [G3](../../tests/test_services/test_ai1_g3_negotiation_nl.py) |
| C1 | PASS | Non-stream, SSE và resume trả mã lỗi chung. Stream có error và done. Khi finalize lỗi sau insert, API lấy receipt theo đúng khoá thẻ, rồi trả lịch thực tế. [Transport](../../tests/test_api/test_routes.py) · [Receipt SQLite](../../tests/test_api/test_flows.py) |
| C2 | PASS | Điện năng chỉ lấy từ các trường kWh được phép. Cổng đối chiếu theo mã đầy đủ. Tool lỗi và văn bản sinh không cấp dữ kiện. WHY ghi rõ khi thiếu độ phủ. [Chat guardrail](../../tests/test_llm_chat/test_guardrails.py) · [WHY](../../tests/test_services/test_why_engine.py) |
| C3 | PASS | Receipt thiếu, sai số lượng, sai loại hoặc skipped được ghi thực thi chưa xác nhận. Lệnh cho xe đã đổi cổng và lệnh phụ thuộc vào một lệnh gán đang chờ đều bị chặn. [Dispatcher](../../tests/test_guard/test_dispatcher.py) |
| C4 | PASS | Test reset độc lập limiter login. IP, email và semaphore scrypt có test. REST có cooldown 5 giây, 429 và Retry-After. Test dùng đồng hồ giả cho chủ khác, lỗi quyền/validation, hủy và eviction. Thuộc tính LF của holdout đã có trên base và đã đối chiếu. [Login](../../tests/test_api/test_routes.py) · [Quota API](../../tests/test_api/test_copilot.py) · [Quota service](../../tests/test_services/test_what_if.py) |
| D1 | PASS API · NOT_RUN trình duyệt | Profile demo đã qua app startup, vòng nền thật, sự cố API, hook của coordinator, WHY, list/inspect và approve của cư dân có JWT. [Demo E2E](../../tests/test_api/test_hotfix_demo.py) |
| D2 | ĐANG CHẠY | Tổng hợp full Python, G4, Ruff, OpenAPI, docs và frontend ở phần bằng chứng cuối. |

## Hành vi được triển khai

- **Đặt lịch qua chat.** Trước đây browser gửi quyết định theo phiên, nên một lần nhấp từ thẻ cũ có thể tác động thẻ mới. Bây giờ pending.quote_id gắn với thẻ đang hiển thị và được kiểm cùng chủ, phiên, yêu cầu chuẩn hoá, hash và thời hạn. Mã thiếu hoặc sai trả 409. Thẻ hết hạn hoặc sai lệch trọng yếu yêu cầu tính lại và xác nhận thẻ mới. Thay đổi đầu nối, điện năng, trạng thái hàng chờ, mức phụ thuộc phê duyệt, chênh quá 5 phút hoặc quá max(5%, 5.000 VND) đều cần thẻ mới. So sánh dùng kết quả admission vừa chạy bằng consent thật trong luồng đặt lịch chung. [ADR-008](../adr/ADR-008-quy-uoc-api.md)
- **Biên nhận đặt lịch.** Bản gốc xoá khoá của lịch đã hủy. Candidate lưu khoá đã sử dụng cùng giao dịch, giữ khoá sau khi huỷ và trả booking_conflict khi cùng yêu cầu của lịch đã hủy hoặc thiếu biên nhận. Khác request trả idempotency_mismatch. Khoá chat là digest theo phiên và thẻ, dài 69 ký tự để vừa cột 80 ký tự hiện hữu. Hồ sơ booking vẫn dùng hash request trước đây. Khi finalize bị lỗi, đường resume dùng đúng khoá và request phía server để đọc receipt.
- **Thương lượng AI-1.** Vòng kiểm chứng ngoài khoá chạy trên một snapshot ghép cặp. Sau khi chờ, phép kiểm TTL dùng phút mà đồng hồ runtime có thẩm quyền đã tới. Trong khoá commit, kiểm lại hạn, phiên bản, cam kết, sự kiện, phê duyệt, Guard và trạng thái mới nhất. Quy tắc phủ định có chung nguồn cho parser offline và grounding LLM. Cam kết gốc và cam kết hiệu lực là hai trường riêng. Cam kết hiệu lực chỉ đổi sau xác nhận tường minh.
- **Chat, Guard và Copilot.** Lỗi transport có mã chung và thông điệp an toàn. Bằng chứng kWh/cổng là trường đã định danh trong kết quả tool. WHY phân biệt sự cố trực tiếp của xe với tác động gián tiếp chưa có bằng chứng, đồng thời báo thiếu độ phủ dự báo. Dispatcher đọc receipt boolean theo thứ tự và ghi lỗi hợp đồng nếu receipt sai. WHAT-IF dùng một hàng đợi và worker chung, kiểm điều kiện rẻ trước snapshot và giữ hạn chờ qua việc loại bản ghi kết quả. [Hợp đồng công cụ Copilot](../ai4/G6B_TOOL_CONTRACTS.md)
- **Showcase.** Loader dùng hồ sơ default hoặc demo đã validate và cache riêng từng hồ sơ. Production từ chối hồ sơ demo. Hook chỉ mở khi vòng nền bật và startup recovery thành công trong demo. Sự cố giảm nguồn 106 → 45 kW tạo đề xuất cần cư dân xác nhận, sau đó T2 xác minh trước khi ghi revision.

Các chức năng liên quan là phiếu yêu cầu và đặt lịch qua chat (FR2), tính điện năng có căn cứ (FR3), Guard và nhật ký lệnh (FR13–FR15), thương lượng (F7, FR22–FR27) và Copilot (F8). Vận hành cần lấy đúng mã từng thẻ và dùng khoá mới khi tạo lần đặt lịch mới. Các thay đổi đã kiểm bằng test tự động trên simulator và SQLite, với LLM offline hoặc script trong test. [Registry](../FEATURE_REGISTRY.md)

## Bằng chứng kiểm thử

### So với base

- Trên bản xuất sạch **git archive 4ef8370**, 7 probe độc lập của Tech Lead tái hiện hành vi V1. Ba test hồi quy sản phẩm đỏ đúng nguyên nhân. Approve và reject từ thẻ cũ đều trả 200, replay form sau huỷ trả 201. Lệnh chọn probe và ba test cho kết quả **3 failed, 7 passed** trong **4,51 giây**. Các probe cố tình kiểm lỗi chỉ chạy trên bản xuất tạm.
- Gate A sau khi nối API, FE và service đạt **174 passed / 27,44 giây**. Vitest kiểm đúng ID của thẻ đang hiển thị và yêu cầu lấy thẻ mới khi nhận 409. Hai đường mutation đều dùng database thật cục bộ.
- Bộ G2–G4 và negotiation ở checkpoint Gate B đạt **100 passed / 96,31 giây**. Những test cuối bổ sung reject sau lúc chờ khoá và counter-offer hết hạn sau rollout nằm trong run cuối.
- Demo startup **5 passed / 3,31 giây**. Bài test kiểm hồ sơ cấu hình, mặc định, tắt vòng nền, recovery lỗi và một kịch bản power drop có JWT thật. Đồng hồ fixture giữ đúng mốc kịch bản để kết quả có thể chạy lại. Hook và worker chạy thực. Kiểm chứng browser được theo dõi riêng.

### Lệnh chạy cục bộ

Dùng Python 3.12.3, SciPy 1.18.1 với HiGHS nhúng 1.12.0, EV2Gym 2.0.0, FastAPI 0.163.2, SQLite 3.45.1, Node 22.23.5, npm 10.9.9 và Next.js 16.4.6. Bộ test dùng SQLite tạm nâng đến migration 0005. G4 tự tạo các database SQLite cách ly. OPENAI_API_KEY để trống. TEST_DATABASE_URL không cấu hình. Cần quyền socket nội bộ cho ASGI, LangGraph và worker của solver trong môi trường này.

    python -m pytest tests/test_guard tests/test_llm_chat tests/test_api/test_routes.py tests/test_api/test_copilot.py tests/test_api/test_unified_copilot.py tests/test_services/test_failsafe_after_apply.py tests/test_services/test_safety_event_delivery.py tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py tests/test_services/test_why_engine.py -q -rs
    python -m pytest tests src/simulator/tests -q -rs
    ruff check src/ tests/
    ruff format --check src/ tests/
    python scripts/export_openapi.py
    python scripts/export_openapi.py --check
    python scripts/check_docs.py
    python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_hotfix_v2
    git check-attr text eol -- eval/datasets/negotiation_nl_blind_holdout.jsonl
    git ls-files --eol eval/datasets/negotiation_nl_blind_holdout.jsonl

    cd frontend
    npm ci --offline --no-audit --no-fund
    npm run gen:api
    npm run lint
    npm run typecheck
    npm test
    npm run build
    npm run build -- --webpack

### Kết quả run cuối

Hồi quy P0–P1 cuối cho kết quả **405 passed / 151,20 giây**. Kết quả full Python + simulator đang chạy.

OpenAPI khớp ứng dụng và TypeScript đã sinh lại bằng openapi-typescript. Phạm vi chính thức của Makefile là src/ và tests/. Ruff theo phạm vi này PASS và docs-check kiểm 50 tài liệu với 131 liên kết. Lệnh thử rộng ruff check . gặp 8 lỗi có sẵn ở các script logging ngoài phạm vi Makefile.

Frontend ESLint, TypeScript và **75/75 Vitest** đều PASS trên lockfile hiện hành. Build production dùng Webpack PASS, Next.js tạo 17/17 trang. Build Turbopack mặc định trả lỗi **binding to a port: Operation not permitted** trong tiến trình CSS, kể cả khi đã chạy lại ngoài sandbox mặc định. Cấu hình build của dự án được giữ.

### G4 và khả năng tái lập

48/48 lượt hoàn thành, 0 dropped. Frozen holdout có SHA-256 **ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47**. Git báo i/lf w/lf attr/text eol=lf. Offline đạt 40/40. Live LLM **NOT_RUN**. Raw JSON nằm dưới eval/results/ai1/g4_hotfix_v2/, được Git bỏ qua.

| Arm | Giải được xung đột | SLA gốc | SLA hiệu lực | Safety / peer regression / privacy |
|---|---:|---:|---:|---|
| B0 | 0/9 | 16/25 | 16/25 | 0 / 0 / 0 |
| B1 | 2/9 | 16/25 | 18/25 | 0 / 0 / 0 |
| B1+ | 6/9 | 16/25 | 22/25 | 0 / 0 / 0 |
| B2 | 6/9 | 16/25 | 22/25 | 0 / 0 / 0 |

Lần chạy cuối mất **86,97 giây** trên môi trường ghi nhận 16 CPU logic. Latency dưới đây tính bằng ms, theo p50 / p95.

| Arm | Scan | Counter-offer | Approve và T2 |
|---|---:|---:|---:|
| B0 | — | — | — |
| B1 | 617,73 / 1042,72 | — | 459,10 / 489,89 |
| B1+ | 620,63 / 1041,15 | 318,64 / 503,74 | 409,07 / 442,86 |
| B2 | 623,14 / 952,43 | 320,36 / 382,54 | 405,96 / 612,97 |

Tám mẫu control loop ở mỗi điều kiện cho p50/p95 **29,77 / 42,70 ms** khi không scan và **36,69 / 85,81 ms** khi scan đồng thời. Độ trễ chat offline p50/p95 là **208,68 / 548,15 ms**, loại trừ thời gian gọi LLM từ xa. Parser holdout p50/p95 **0,11 / 0,19 ms**. Test khác cũng chạy trên máy lúc benchmark.

## Chạy showcase cô lập

Kịch bản xác định chạy bằng **python -m pytest tests/test_api/test_hotfix_demo.py -q -rs**. Kịch bản dùng hai lịch sạc AC/DC và giảm giới hạn nguồn từ 106 xuống 45 kW qua điểm vào API thật. Khi chạy tương tác, tạo SQLite mới trong thư mục tạm và khai báo tài khoản giả lập qua SEED_USERS_JSON theo .env.example.

    DEMO_DB_DIR=$(mktemp -d)
    export DATABASE_URL="sqlite:///${DEMO_DB_DIR}/showcase.db"
    export APP_ENV=development LLM_PROVIDER=mock AGENT_DEMO_SERVICES=false
    export NEGOTIATION_PROFILE=demo CONTROL_LOOP_ENABLED=true SIM_TIME_SCALE=1 LIVE_STRATEGY=M3a
    alembic upgrade head
    uvicorn src.main:app --host 127.0.0.1 --port 8000

Mở web bằng cấu hình API địa phương. Tạo hai lịch theo fixture test, gửi sự cố qua màn mô phỏng vận hành hoặc POST /api/v1/simulation/incidents. Dùng tài khoản cư dân của xe AC để xem WHY và đề xuất ở trang thông báo. Xem cam kết gốc, chọn một phương án, rồi xác nhận để chạy T2 và lưu. Kết quả demo kiểm việc giữ SLA gốc riêng, SLA hiệu lực cải thiện, số vi phạm an toàn và suy giảm SLA xe khác đều bằng 0. Profile mặc định giữ auto-trigger tắt.

## Giới hạn còn lại

- **NOT_RUN** cho PostgreSQL CI/staging vì môi trường không có DB test riêng. Live LLM chưa có cấu hình được phép. Browser showcase chưa có browser runner tại chỗ. Candidate chưa có SHA mới để gắn kết quả CI.
- Việc công khai hệ thống vẫn cần đánh giá proxy/load, quota voice/counter-offer, tuổi và số lượng bucket login, dung lượng lưu khoá idempotency, degraded safety alert/recovery và đường chạy nhiều worker hoặc phần cứng.
