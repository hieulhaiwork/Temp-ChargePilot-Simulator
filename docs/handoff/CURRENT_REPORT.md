# G8.5 — Review fixes sau merge Optimizer

**HANDOFF_READY (self-test).** Human duyệt sửa booking Resident, Battle Operator và tích hợp optimizer vào sản phẩm hiện tại. Mirror nền `7ca61d604b181c9add1ba6787de22995028fed17`; checkout detached, index trống, checkpoint G8.4 v2 cũ RECOVERABLE. Không stage/commit/push.

| Hạng mục | Thay đổi |
|---|---|
| A · Resident booking | Bấm đề xuất tự tạo quote mới, không tự tạo booking; chỉ xác nhận quote khả thi, có trạng thái đang tính/lỗi và thông báo thành công khi trở lại Lịch sạc. Bảo toàn identity/mode; loại phương án giữ nguyên yêu cầu, không vượt horizon form 12 giờ/còn lại của run. Backend chỉ kiểm horizon form trên REST quote/create, giữ contract admission nội bộ/AI. |
| B · Operator Battle | Nút trong panel và thanh vai trò; lý do disabled rõ ràng. Run active cần WS đã xác minh; run completed cần capability và observation xác minh. Run fence chỉ cho phép đọc catalog và POST Battle độc lập trên completed run, vẫn RBAC và kiểm owner/run ID; các Live mutation khác bị khóa. |
| C · Optimizer trong Showcase | Launcher nạp pack bbf (bao gồm các pack tiền nhiệm) ngay khi tạo config; hiển thị 4 policy Stable và M3a-RCL/RT3-C2 đủ điều kiện Live; LAB2-BBF chỉ Battle. Chọn policy mới dùng LIVE_POLICY_ID, quay về Stable xóa override; profile ghim policy vẫn ưu tiên. Backend xác minh đúng metadata policy. CLI benchmark/direct startup giữ opt-in, không thay production guard, thuật toán hay safety. |
| D · Reset | Nút Reset mô phỏng ở Operator local có xác nhận; endpoint đã có của RunSupervisor, trả 202 rồi tạo UUID mới. Reset và Battle không chồng lấn. Launcher chỉ nhận UUID mới khi kiểm lại metadata, DB và policy; history/tài khoản giữ nguyên. |
| E · Handoff/contract | Đồng bộ OpenAPI và type sinh tự động; README/.env.example chỉ rõ cách chọn policy, Battle và reset; sửa whitespace cuối 4 tài liệu merge. |

## Kiểm chứng

- **PASS** toàn bộ backend: **1.434 test** (PostgreSQL 16 isolated, 297,54 s); sau khi collection bắt đầu bổ sung 2 regression, đã chạy riêng nhóm 17 test (đều PASS). Full suite có test completed-run Battle: Operator được chạy, Resident/stale run bị chặn, Live không thay đổi.
- **PASS** frontend lint/typecheck/121 Vitest test/build production; thêm assertion nút panel và chạy lại 5 test UI PASS. **PASS** check-fast (lint/format/docs/OpenAPI/tooling); bổ sung test Launcher kiểm adoption của reset UUID, chạy focused PASS.
- **PASS** smoke HTTP Launcher + Chromium thật + PostgreSQL riêng + Mock AI, không export thủ công cấu hình policy pack: Start RT3-C2, Battle B0 vs RT3-C2 render kết quả, Kiosk guard, Resident VF8 bấm đề xuất tự quote lại và xác nhận (SOC 47%), Reset tạo UUID mới, Launcher nhận chính xác UUID, Restart M3b. Không có page error. Harness review sử dụng Existing DB fixture riêng thay cho Docker, không sửa logic sản phẩm để fake response.
- **NOT_RUN** Docker Compose thật, API AI thật, Chromium riêng ở trạng thái completed, public deployment, benchmark/điều chỉnh chất lượng thuật toán optimizer. Giữ schema 0011, Guard, physics, role và giới hạn an toàn.

Chờ Human áp patch đúng baseline, chạy Launcher và nghiệm thu trên laptop. Reviewer độc lập và quyết định mở gate vẫn thuộc Human.

---

# G8.4 v2 — Review fixes cho Charging Kiosk

**HANDOFF_READY (self-test, chưa Human nghiệm thu).** Patch incremental trên mirror `4f77848` (G8.4 v1); checkout reviewer detached tại đúng commit, index trống. Human yêu cầu patch sau review CONDITIONAL_PASS / NO-GO. Không stage/commit/push, không migration mới, không đổi UI, Guard, optimizer, giới hạn S9, admission Resident hoặc research physics.

| Review item | Sửa và phạm vi |
|---|---|
| P1-01 · Stale forecast Continuous 120× | Khi forecast Kiosk tức thời bị cũ, dựa trên thời gian tính thực để dự báo một phút commit cụ thể trong tối đa 15 phút mô phỏng, không vượt ranh giới quyết định/sự kiện/horizon/approval expiry. Nếu sát ranh giới, chờ control loop thật xử lý (có giới hạn) rồi chụp lại. Hai forecast bảo vệ từng cam kết vẫn chạy trên cùng trạng thái và policy/Guard. Tại commit phải khớp chính xác phút mô phỏng, physics/observation, booking/approval/plan/commands/catalog và không có outbox hoặc pending safety. Hoạt động Continuous tối đa 5 lượt forecast/commit, không tạo hold, không tiến đồng hồ live thủ công, không giữ lock trong forecast/wait. Vẫn có thể trả 409 an toàn khi trạng thái liên tục đổi. Thời điểm đến ghi nhận là phút tiếp nhận được xác minh, không phải phút bấm nút. |
| P1-02 · Chromium smoke | Restart-only dùng M3b cho fixture VF3 DC ngắn đã kiểm chứng khả thi; M3a không đạt fixture ở cả baseline G8.3. Giữ các mode smoke khác, thêm retry Freeze lease thực có giới hạn ở ranh giới; vẫn kiểm quote feasible và booking reservation thật, không fake response. |
| P1-03 · Capability contract | Cập nhật assert E2E contract chính xác cho `interaction_mode=freeze`, `guest_kiosk=false` khi không có run Kiosk active. |
| P2-01 · Research provenance | Dùng chung hàm hash workload logic cho runner và trace; bỏ ba metadata mới chỉ với booking legacy/committed không khai báo giờ rời, khôi phục hash lịch sử và giữ phân biệt workload có semantics mới tường minh. Không đổi hash vật lý. |
| P2-02 · Vòng đời Kiosk | Xóa state/ticket cache trong entry và cleanup lifespan, kể cả fixture tái dùng run ID. |

## Kiểm chứng

- **PASS** probe PostgreSQL thật, policy M3b, reservation AC 12 giờ đã xác nhận: 3/3 Kiosk được tiếp nhận ở 30×, 3/3 ở 120× (v1: 0/3 ở 120×). Lượt thứ ba 120× qua ranh giới Resident đến, vào hàng chờ, khoảng 6,5 giây thực. Đồng hồ fake chỉ dùng để seed fixture trước khi bật thời gian wall-clock thật; không có interaction hold.
- **PASS** full backend 1.235 tests trên PostgreSQL riêng ở bản v2 trước bổ sung xử lý ranh giới cuối cùng; focused suite trên code cuối **18/18 PASS**, gồm stale forecast, ranh giới quyết định, invalidation fail-closed, lifecycle, API capability và trace/hash.
- **PASS** hash so sánh G8.3 v2 với v2 dùng cùng fixture historical catalog, `hybrid_evening` 16 booking, SIM_DATE: logical `1c654803b1f7bf1c93f7bc59ebfe91ef7b71904d8ec9001343710881ac1e22c2`, physical `5b6ed8f12cfd663aef5abad001a5d41a0e3d9527abe3c266c3e84604d5290421`; đều trùng hai baseline.
- **PASS** Chromium thật + backend/Next thật + PostgreSQL riêng, Mock AI: Freeze, queue đầy, Operator/Resident login, reservation, Restart giữ DB, ticket cũ bị từ chối, Continuous không hold, stop. Harness thay bước tạo dedicated qua Docker bằng Existing DB fixture đã chuẩn bị riêng, không sửa code sản phẩm.
- **PASS** `make check-fast` (73 tooling tests, lint/format/docs/OpenAPI/JS/Bash), kiểm tra diff. Docker Compose thật, live AI và public deployment **NOT_RUN**. Không thay đổi cấu hình máy Human.

Chờ Human áp patch lên đúng nội dung G8.4 v1, chạy Launcher và kiểm nghiệm trực quan; reviewer độc lập đánh giá lại trước khi mở gate tiếp theo. Xem [HANDOFF](HANDOFF.md).

---

# G8.4 — Charging Kiosk và xe đến trực tiếp

**Checkpoint v1 (lịch sử; đã được review).** Human đã nghiệm thu G8.3 v2 và phê duyệt G8.4. Baseline mirror theo phê duyệt `81401d2`, checkout làm việc `feature/demo-showcase` tại `6bb2d85`. Khi tiếp nhận, index và diff tracked trống. [Phạm vi đã duyệt](../product_finalization/ChargePilot-G8.4-Codex-prompt.md).

## Thay đổi

| Hạng mục | Kết quả và tệp chính |
|---|---|
| A · Nguồn và loại cam kết | `src/models/charging.py` thêm source, service class và giờ rời khai báo vào payload JSON của Booking ở Alembic 0011. Booking cũ đọc thành legacy/committed. `src/services/repository.py` ghi identity nền, booking, receipt và sự kiện tạo/đến trong cùng giao dịch PostgreSQL. Guest dùng danh tính theo run với domain nội bộ `scenario.invalid`. |
| B · Admission khách | `src/services/guest_service.py` chụp hai fork từ cùng trạng thái. `src/services/admission.py` kiểm soát thiếu điện tại hạn của từng cam kết với policy, Guard và phê duyệt chờ của runtime. Kiểm lại quyền sở hữu, phút, queue, fingerprint, pin catalog và pending approvals trước khi ghi. S9 có 3 ô chờ dùng chung. Scenario reservation đi đường admission cũ, scenario walk-in dùng đường khách tại giờ đến. |
| C · Hợp đồng Kiosk | `src/api/guest.py` mở `POST /api/v1/demo/guest/arrivals`, `GET /api/v1/demo/guest/status` và `POST/PATCH/DELETE /api/v1/demo/guest/hold` trong Presentation cục bộ đang active. Các yêu cầu dùng `X-Expected-Run-ID`, kết quả có `X-Run-ID` và `Cache-Control: no-store`. Hold và submit dùng `Idempotency-Key` 32 byte ngẫu nhiên, trạng thái dùng `X-Guest-Ticket`. Ticket chỉ đọc phiên khách của chính nó và hết hiệu lực khi run kết thúc hoặc đổi run. |
| D · Showcase | `InteractiveShowcase.tsx` và `ChargingKiosk.tsx` đặt nút ở HUD trái, cập nhật trạng thái từ API, giữ ticket trong RAM qua đóng/mở, nhả lease khi rời form. Drawer phải dùng chung vùng nội dung ở màn hẹp. `ResidentBookingForm.tsx` luôn gửi reservation và cho chọn giờ sớm nhất. Chat mô tả đến ngay như một lịch của cư dân. `OperatorStationView.tsx` và cảnh 3D có xác thực hiển thị nguồn và best effort. |

Forecast dùng giới hạn 12 giây mỗi lượt tính, tối đa ba lần kiểm nếu trạng thái trạm thay đổi. Freeze dùng một lease Kiosk riêng, TTL 25 giây và gia hạn khi đang nhập. Kiosk giới hạn 12 lượt mới/phút, mỗi thời điểm một rollout HTTP và giữ các biên nhận từ chối trong RAM của run. Thiếu giờ rời dùng mốc kết thúc run làm giới hạn vật lý. Dự báo chỉ xét trạng thái và cam kết đã biết tại lúc tiếp nhận. Sự cố hoặc tải đến sau có thể đổi kết quả.

## Nghiệm thu A1–A10

Codex hết quota trước khi cập nhật kết quả. Review v1 phát hiện các item P1/P2 đã xử lý ở v2 phía trên.

---

# G8.3 v2 — Camera và bố cục panel

**HANDOFF_READY; chờ Human nghiệm thu trực quan.** Human báo camera reset định kỳ khi quan sát không đăng nhập và panel che các góc nhìn. Baseline nội dung G8.3 đã áp; patch bổ sung chỉ sửa frontend và handoff.

- Nguyên nhân reset: `usePublicObservation` tạo layout/Map mới từ mỗi response. Effect của `StationSceneViewport` phụ thuộc vào reference layout, tái dựng `DualCanvasRenderer` và áp góc aerial. V2 dùng chữ ký các connector/cabinet/bay/zone/định mức, độc lập với thứ tự và telemetry, nên vẫn cập nhật snapshot mà giữ renderer và camera khi topology không đổi. Topology đổi thật vẫn tái dựng.
- Nguyên nhân che góc nhìn: panel Operator có height 100vh−120px nhưng bắt đầu ở top 84px, lấn vào hàng preset. V2 dùng một right workspace với grid `minmax(0, 1fr)` và `auto`: panel scroll độc lập ở hàng trên, camera preset ở hàng dưới luôn giữ chỗ, có wrap ở màn hẹp. Áp cả login, thu gọn/mở rộng, Resident và khi đóng panel.
- Trace `background_request_rejected`: `interactive_scenario._release_request` gọi `charging_service.book`; `_what_if` dùng rollout của policy hiện hành, chỉ chấp nhận khi có connector và unmet ≤ 0,05 kWh. Nếu proposal không khả thi, `PROPOSAL_EXPIRED` chứa các phương án thay thế; xe nền không được tạo booking/không tự gia nhập queue trong nhánh đó. Thời điểm lấy xe trong detail là gợi ý thay đổi, không phải deadline gốc hay bảo đảm. Không đủ dữ liệu trace để quy lỗi riêng optimizer; safety/nguồn/cổng/xe/lịch/consent đều có thể ảnh hưởng. Không sửa admission hoặc policy trong v2.

## Kiểm chứng

- **PASS** frontend lint, typecheck, 116 Vitest tests (25 test files), production build. Regression mock renderer qua các frame quan sát thật của hook: telemetry/thứ tự connector đổi không dispose/rebuild; định mức cổng đổi thật thì tái dựng. DOM regression: camera presets ở row riêng khi panel mở rộng/thu gọn, chuyển Resident, đóng panel và màn login; cả Freeze/Continuous.
- **NOT_RUN** chromium render/WebGL thực do không có executable khả dụng, Docker và API AI thật. Không chạy lại backend vì không đổi backend. Human kiểm tra xoay 360°, zoom, preset và không chồng lấn trong viewport thật.
- Không stage/commit/push; không sửa schema, optimizer, Guard hoặc credential.

---

# G8.3 — Operator dashboard, quan sát và danh tính

**HANDOFF_READY; self-test, chờ Human nghiệm thu.** Baseline mirror `29c2cd7` (G8.2 v4 đã được Human nghiệm thu). Patch incremental, không commit/push hoặc migration mới.

## Phạm vi

- Trung tâm vận hành: bốn tab, chiều ngang mở rộng, KPI tải lưới/cổng/queue/SLA/chi phí backend, đầu nối theo AC/DC, trạng thái Việt hóa, snapshot timestamp và đánh dấu stale. Phiên và lịch dùng dữ liệu thật, không tự dựng ETA/gantt khi thiếu slot. Sự kiện bỏ tick, có lọc sự cố; quyết định dùng decision log thật; chọn xe/trụ từ bảng hoặc cảnh 3D. Battle riêng, giữ Freeze/Continuous và mutation guard.
- Không tạo tài khoản hoặc token Operator nền. Launcher khởi động runtime; `GET /api/v1/demo/observation` chỉ trả topology, occupancy, queue tổng theo zone, tải tổng, clock/scenario, no-store, run-fenced, demo/loopback. Với khách và Resident, xe chỉ là minh họa; không tiết lộ booking ID, SOC, model/danh tính người khác. Operator login mới xem chi tiết. Logout không tắt station.
- `POST /api/v1/auth/register` chỉ mở trong Showcase đang active, role server cố định Resident, password 6–256/xác nhận, create-only, loại email demo/legacy/persona, 5 lần/phút/IP, không echo password trong lỗi validation. Không xác minh email; không dùng cho production.
- Thêm Operator demo ở tab Demo Accounts của Launcher, chỉ domain `@example.demo.invalid`, xác nhận, Check DB đúng schema và Stop; ownership guard trong transaction, không overwrite. Mật khẩu ngẫu nhiên, quy trình hiện/copy G8.2; không endpoint backend public tạo Operator. Account giữ qua restart.

## Kiểm chứng

- **PASS:** `make check-fast`, 73 tooling tests; OpenAPI/schema TS đồng bộ.
- **PASS:** PostgreSQL 16, 28 tests (`test_run_fence.py`, `test_demo_capability.py`, `test_demo_clock.py`, `test_owned_vehicles.py`, `test_openapi_snapshot.py`).
- **PASS:** HTTP thật launcher/backend với role ứng dụng và DB fixture mới: auto seed, thêm Operator, chặn trùng/khác domain/external owner/đang chạy, quan sát không JWT trước login, stale run từ chối, đăng ký Resident, role injection và domain dành riêng từ chối, Resident 403 với Operator API; tạo Operator sau Stop trên DB đã có run. Teardown fixture PASS.
- **PASS:** frontend lint/typecheck, 115 tests (gồm 2 test observer), production build; tests G5 Freeze/Continuous và G7 vẫn giữ.
- **NOT_RUN:** Chromium render/E2E thực (binary trình duyệt thiếu), Docker, live AI, full backend regression, độc lập review. Human cần nghiệm thu trực quan 3D/UI và freeze/continuous trên laptop.
- Public deployment còn ngoài phạm vi: repo vẫn loopback và Public Live khóa. Trước public cần môi trường demo cô lập, xác minh email/chống spam và giới hạn tài nguyên, auth/session management, biệt lập quyền người xem/operator, review privacy/Guard; không expose admin Launcher hoặc cấp JWT quản trị tự động. Không dùng email/mật khẩu thật trên demo.

---

# G8.2 v4 — Demo Accounts

**HANDOFF_READY; self-test, chưa nghiệm thu độc lập.** Human duyệt tự tạo tài khoản demo thực, lọc demo/legacy và cấp lại mật khẩu qua Launcher, tab riêng. Patch incremental trên G8.2 v3, mirror `833ac6b`, không stage/commit/push, không migration mới.

| Phạm vi | Thay đổi |
|---|---|
| Launch Config / Demo Accounts | Chung Start/Stop/Restart, chọn cùng DB; bảng Role, Email, Password, Actions, tìm email, lọc role, Refresh từ DB; không trả email account thường. Không còn form nhập account mới ở Launch Config. |
| New Database | Tạo installation riêng, migrate/catalog/seed hai role mặc định với domain `example.demo.invalid` và mật khẩu ngẫu nhiên 16 ký tự, Resident có VF3 nếu canonical model có sẵn. Không mở runtime. Existing Check chỉ đọc DB; nút khởi tạo tường minh chỉ tạo vai trò thiếu ở DB chưa dùng. |
| Reset Password | POST CSRF local, bắt buộc xác nhận, Stop, đúng DB đã kiểm và role/email demo hoặc hai legacy chính xác. Repository guard role app sở hữu DB, head 0011 và advisory xact lock 701019; chỉ update password_hash. Không sửa dữ liệu nghiệp vụ. HMAC stamp của demo JWT đổi khi hash đổi, từ chối JWT cũ kể cả JWT demo phát hành trước v4. Tài khoản thật không đổi. |
| Credential | Mật khẩu demo tạo tự động lưu cục bộ 0600; biết mật khẩu cũ có thể lưu lại sau khi xác minh. Reveal/copy xác minh DB, tự che sau 20 giây/đổi tab, lỗi hiển thị tại tab. Nếu reset đã commit nhưng lưu local thất bại, trả mật khẩu mới duy nhất qua POST có CSRF và hiển thị hộp thoại copy. Không log/poll mật khẩu hoặc hash. |

## Nghiệm thu kỹ thuật v4

- **PASS** `make check-fast`: lint, format, docs, OpenAPI, 68 tooling tests, JS/Bash syntax.
- **PASS** 82 bài test PostgreSQL 16 thật: `tests/test_services/test_service_contracts.py tests/test_api/test_owned_vehicles.py tests/test_architecture.py` (schema fixture riêng).
- **PASS** HTTP launcher + PostgreSQL 16 local fixture riêng, real backend + Next: kiểm tra DB trống không seed, khởi tạo tự động hai role, catalog/revision/không tạo run; query demo + legacy, loại tài khoản thường, từ chối reset khi DB có owner khác/Showcase ready. Sau Stop reset Resident và legacy Operator, giữ user_id/email/role/xe và run lịch sử, login mới thành công, login/JWT cũ 401, JWT của tài khoản khác hợp lệ; teardown fixture riêng.
- **PASS** DOM jsdom: tab, shared controls, New DB flow mock, filter, show/hide, reset confirmation, inline error, refresh, ready guard và đổi DB.
- **NOT_RUN** Docker Compose và Chromium thật (môi trường không có executable), full backend suite, live AI. Browser smoke đã cập nhật New Database → Demo Accounts → Start → Stop/Reset → Start; chạy trên máy Human bằng `python scripts/smoke_launcher.py --playwright-dir /path/to/toolkit --out /tmp/g82-v4-repro`. Không mở G8.3.

---

# G8.2 v3 — Launcher workflow refinement

**HANDOFF_READY; self-test, chưa nghiệm thu độc lập.** Human duyệt luồng PostgreSQL và Create Accounts độc lập. Baseline nội dung G8.2 v2, Git mirror `833ac6b`, không commit/push. Patch bổ sung, không migration mới.

| Hạng mục | Thay đổi |
|---|---|
| PostgreSQL | Existing Database hiện Kiểm tra DB. New Database chưa có installation hiện Tạo Database; đã có hiện Kiểm tra DB và Tạo Database khác. Bỏ menu Quản lý Database; chọn New Database không tự tạo DB. DB/volume cũ không bị xóa. Dedicated project được refresh từ status; không ghi nhầm project đã đổi. |
| Create Accounts | `POST /api/provision` dùng guard CSRF/loopback, validate 1 hoặc 2 vai trò còn thiếu. Có thể provision lần lượt, chuẩn bị migration/catalog còn thiếu bằng CLI guard cũ, kiểm lại role/email/password theo DB, lưu mật khẩu opt-in nếu chọn. Không claim run, không mở backend/frontend, không cần gọi AI. Đang có owner hoặc DB đã có run thì từ chối. |
| Start | Chỉ enabled khi DB đã xác minh và đủ hai vai trò, chưa có owner khác; backend kiểm lại. POST Start có account bị từ chối. Start vẫn preflight/reconcile schema/catalog còn thiếu trên checkpoint chưa dùng có đủ account, không seed credential. Stop/Restart giữ tài khoản/xe/lịch sử cùng checkpoint. |
| Bất biến | Password 6–256, hash, authentication, Freeze/Continuous, Guard, consent, optimizer, Battle và run fence giữ nguyên. Không mở Sign up. |

**Kiểm chứng:**
- PASS `make check-fast`: 63 tooling tests, lint/format/docs/OpenAPI/JS/Bash syntax; gồm guard provision, role thiếu, stale dedicated project, HTTP CSRF và không gọi Start khi provision.
- PASS DOM jsdom (mock HTTP): contextual DB actions, ẩn/hiện form, tạo từng role, reset draft khi đổi DB, Start chỉ gửi choices.
- PASS HTTP smoke trên Launcher thật, PostgreSQL 16 riêng, Mock AI: Existing Database fixture trống được inspect; provision Resident, verify local saved credential, schema/catalog, SQL xác nhận 0 runs và không lắng nghe 8000/3000; Start thiếu Operator bị từ chối; provision Operator cũng không tạo run; Start Freeze rồi Stop/Start Continuous, login/clock/hold/Restart mode guard đều qua; DB đã dùng từ chối provision. Fixture DB/role thu hồi. Đây không phải Chromium E2E.
- NOT_RUN Docker Compose thật, Chromium thật (thiếu executable), full backend suite, live AI. Browser smoke `scripts/smoke_launcher.mjs` đã cập nhật luồng New Database → Create Accounts → Start. Human tái lập trên laptop với `python scripts/smoke_launcher.py --restart-only --playwright-dir /path/to/toolkit --out /tmp/g82-v3-repro`.

---

# G8.2 v2 — Điều chỉnh UX Account và password policy

**HANDOFF_READY; self-test, chưa nghiệm thu độc lập.** Human yêu cầu nhãn New Database, giao diện phân biệt mật khẩu đã/chưa lưu, giảm tối thiểu mật khẩu tạo mới từ 12 xuống 6. Patch bổ sung trên nội dung G8.2; không commit/push, không đổi revision 0011.

- Chính sách tạo tài khoản 6–256 ký tự (không ép kiểu ký tự); Launcher lấy giới hạn từ bootstrap backend, xác nhận khớp mật khẩu; seed CLI và seed startup đều kiểm tra lại. Giữ đăng nhập tài khoản hiện hữu, scrypt, JWT, create-only, role/ownership. Lưu mật khẩu đã tồn tại không phải tạo mật khẩu mới.
- New Database chỉ đổi nhãn, không thay đổi installation/schema. Demo Accounts chỉ trả thêm trạng thái cục bộ, không trả mật khẩu hay hash qua status/preset; ô nhập hiện khi chưa lưu, khi đã lưu dùng placeholder che, nút hiện/copy/xóa bản lưu. Mật khẩu lưu cục bộ opt-in 0600 như G8.2, được xác minh lại khi hiện/copy.
- Sign up chưa triển khai. Khi bổ sung cần tái sử dụng giới hạn backend, xác thực danh tính/chống brute force, không cho tự đăng ký role Operator, đánh giá lại bảo mật nếu public.

**Kiểm chứng:** PASS make check-fast (56 tooling tests, lint/format/docs/OpenAPI/syntax); PASS 42 test auth/owned vehicles/service contracts/demo capability dùng PostgreSQL thật riêng; PASS jsdom kiểm giao diện (mock credential/refresh) form min 6, unsaved/saved, store/reveal/hide/remove. Chromium smoke có thêm bước UI lưu/xóa, NOT_RUN do môi trường thiếu binary Chromium; Docker thật/full backend suite NOT_RUN. Không test DB sản phẩm.

---

# G8.2 — Launcher polish và Interaction Mode

**HANDOFF_READY; self-test, chưa nghiệm thu độc lập.** Human duyệt Continuous phương án B, giữ Freeze mặc định. Baseline mirror `833ac6b` (G8.1 v2), bàn giao unified diff, không commit/push/deploy. Không nâng revision 0011, không đổi optimizer, station physics, Guard, consent hoặc Battle.

| Hạng mục | Thay đổi |
|---|---|
| Kịch bản | Nhãn Kịch bản Mô phỏng, Optimizer Policy, Interaction Mode; Station ID + profile, số cổng AC/DC, giờ bắt đầu và thời lượng. |
| AI | AI API Config, OpenAI/Custom endpoint, trạng thái kết nối kiểm chứng độc lập Chat/ASR; test ASR đích thực qua file nhỏ có xác nhận; Mock offline; AI-1 Auto Negotiation giữ luật consent. |
| PostgreSQL | Danh sách Compose project khớp file/cổng loopback, tìm kiếm/làm mới. Khi cho phép và kết nối thất bại, thử khởi động đúng project; không recreate/xóa volume. DB riêng là tùy chọn nâng cao. |
| Demo Accounts | Email/role và hiện/copy mật khẩu demo khi đã tự nguyện lưu, xác minh hash với DB; plaintext cục bộ quyền 0600, không dùng mật khẩu thật, không xuất vào log/preset/status. Hash cũ không thể đọc ngược. |
| Dependency | Check Dependencies trước, xác nhận cài nhóm thiếu, hiển thị Python executable/Node; ưu tiên môi trường chỉ định rồi venv phù hợp, .venv, legacy g72; không tự cài vào simulator. |
| Freeze/Continuous | Mode từ Launcher → env → runtime → capability/run_inputs → UI. Freeze giữ hold khi chat/booking/sửa/hủy/thương lượng/HITL. Continuous không hold ở cả hai vai trò, backend từ chối acquire; đồng hồ vẫn có thể dừng do safety hoặc hết run. Mode bất biến, Stop rồi Start để đổi. Kiểm lại deadline/trạng thái/approval/CAS tại commit, không bypass Guard. Tốc độ cao có thể cần quote lại hoặc giảm tốc. |

## Kiểm chứng G8.2

- **PASS** `make check-fast`: 52 tooling tests, lint/format, docs, OpenAPI, Node/Bash syntax.
- **PASS** frontend lint, typecheck, 113 tests (24 files), production build.
- **PASS** PostgreSQL 16 test fixture: 101 backend regression tập trung; 25 test clock/API mới và cũ, bao gồm book/change/cancel Continuous, thời gian tiến và từ chối hold hai vai trò. Không dùng DB sản phẩm.
- **PASS** smoke HTTP trực tiếp trên PostgreSQL 16 riêng và Launcher thật (Mock): check dependency, inspect, migrate/seed, hiện mật khẩu opt-in, đăng nhập hai vai trò, xác minh frontend HTTP 200, Freeze hold giữ station time, Continuous không giữ hold và station time tiến, Restart đổi mode bị từ chối 409 không mất run, Stop/Start tạo run mới. DB/role fixture đã thu hồi. Không tương đương browser E2E.
- **NOT_RUN/BLOCKED** Chromium thực tế: hệ thống thử thiếu Chromium executable bên dưới wrapper; frontend unit/integration đã chạy. Docker Compose thật, live AI/ASR và full backend suite chưa chạy. Cần tái lập smoke trên laptop với Docker và browser toolkit:
  `python scripts/smoke_launcher.py --restart-only --playwright-dir /path/to/toolkit --out /tmp/g82-restart-repro`.
- Human kiểm tra thực tế trước khi nghiệm thu, không suy diễn PASS cho flow chưa chạy.

---

# G8.1 — Demo Launcher cục bộ

## G8.1 v2 — Sửa theo review

**HANDOFF_READY.** Human duyệt bốn work item sau review v1 `CONDITIONAL_PASS / NO-GO G8.2`. Git local `feature/demo-showcase` tại `79742d5`, index trống. Codex tự kiểm v2. Human mirror để reviewer nghiệm thu độc lập. [Prompt](../product_finalization/ChargePilot-G8.1-v2-Codex-prompt.md).

| Work item | Phạm vi và kiểm chứng |
|---|---|
| P1-01 | **PASS** PostgreSQL 16 fixture. `database.py` kiểm bảng operational bằng existence và đọc credential/catalog trên `0010`. `controller.py` kiểm lại ở `0011`, gọi seed CLI chỉ cho phần thiếu. DB trống, DB đủ hai vai trò và DB thiếu Operator đều nâng được. User, hash, owned vehicle và catalog có sẵn được giữ qua migrate. Từ chối DB có run hoặc owner lock. DB tại `0011` được dùng lại mà không migrate/seed. Teardown PASS. |
| P1-02 | **PASS** lệnh pytest dùng trong CI và `check-fast` thu 47 test, gồm 7 cũ, 29 Launcher v1 và 11 regression mới. Ruff đã bao phủ Launcher, smoke và seed catalog. Lệnh pytest của CI chạy cục bộ, `make -n check-fast` xác nhận wiring. Hai test socket cần quyền loopback trong sandbox. |
| P2-01 | **PASS** controller kiểm tra đích DB và Compose trước khi lên lịch Restart. Chromium xác minh UI khóa trường DB, POST đổi checkpoint bị từ chối 409 trong khi run cũ còn ready, Restart cùng checkpoint tạo UUID mới ở `30×`, giữ user và xe. Stop mở lại trường DB. Pytest kiểm thêm đổi DB sau Stop. Fixture teardown PASS, giải phóng cổng. |
| Cleanup | **PASS** giữ đúng ba bản đã chuyển vào `.github/`, cập nhật path `CODEOWNERS` và tham chiếu hiện hành. Owner assignments giữ nguyên. `CODE_OF_CONDUCT.md` khớp từng byte với bản gốc. CONTRIBUTING và SECURITY đã cập nhật cho ChargePilot. |

Ruff check/format, syntax Node/Bash, docs check `--all` và `git diff --check` **PASS**. Full G7.6, GitHub Actions, `make check-fast` nguyên target và live AI **NOT_RUN**. Evidence PostgreSQL và Chromium đã redact tại `/tmp/chargepilot-g81-v2-0010/` và `/tmp/chargepilot-g81-v2-restart/`. Tái lập bằng backend venv, Docker Compose và Playwright/Chromium có sẵn.

```bash
.local/g72-backend/bin/python scripts/smoke_launcher.py --checkpoint-0010 --out /tmp/chargepilot-g81-v2-0010-repro
.local/g72-backend/bin/python scripts/smoke_launcher.py --restart-only \
  --playwright-dir /path/to/toolkit --out /tmp/chargepilot-g81-v2-restart-repro
```

## G8.1 v1 — Bằng chứng giữ lại

Human duyệt G7.6 và giao G8.1 trên `feature/demo-showcase`. Git cục bộ tại `79742d5`. Mirror `95572b4` dùng để tham chiếu G7.6 v2. Codex triển khai và tự kiểm v1. Human review v1 với kết quả `CONDITIONAL_PASS`.

## Chuyển giao G8.1

- Trước G8.1, người vận hành tự chạy migration, seed, Uvicorn và Next.js. Giờ `make demo-launcher` mở giao diện loopback để kiểm tra và khởi chạy Showcase bằng một nút Start.
- Launcher chặn claim run khi thiếu catalog hoặc credential, tránh tình huống đã chạy rồi mới phát hiện thiếu tài khoản. Khi cần catalog hoặc credential mới, Launcher gọi Alembic và seed CLI với guard G7 hiện có rồi đọc lại PostgreSQL.
- Thay đổi thuộc công cụ khởi chạy Web hai vai trò (F5), credential (FR1) và xe sở hữu (F10). Một Shared Run hữu hạn dùng kịch bản Interactive và hold hiện có. Battle vẫn chạy theo luồng riêng của sản phẩm. [Feature Registry](../FEATURE_REGISTRY.md).
- Các bước CLI trở thành phương án dự phòng. Launcher dùng `DATABASE_URL` hiện có theo mặc định. Tạo checkpoint riêng là thao tác tường minh, lưu credential hệ thống quyền `0600` trong `.local/launcher/`.
- Stop và Restart quản lý các tiến trình con do Launcher mở. Restart hỏi xác nhận và tạo run mới. PostgreSQL giữ tài khoản, xe và lịch sử trên cùng checkpoint. Public Live là lựa chọn chưa hỗ trợ. [Quick Start](../../README.md#4-khởi-chạy-nhanh-quick-start).

## Kiểm chứng G8.1

| Cổng | Kết quả |
|---|---|
| Tooling tập trung | **PASS** 36 pytest, gồm 29 case Launcher. Kiểm tra allowlist, redaction, quyền HTTP loopback, từ chối cấu hình sai, trình tự DB, cổng bị chiếm, timeout, lỗi một phần, hủy và quyền sở hữu tiến trình. |
| Kiểm tra tĩnh | **PASS** Ruff check/format trên tệp sửa, syntax Node/Bash, docs check `--all`, `git diff --check` và script mở Launcher với `--help`. |
| Chromium và PostgreSQL 16 Docker | **PASS** tạo checkpoint riêng, migrate `0011`, xác minh catalog và credential hai vai trò. Đăng nhập hai vai trò từ Showcase trên Chromium. Sau Stop → Start và Restart, xác minh cùng user ID, xe sở hữu, đồng hồ và policy qua API có run fence. Bốn UUID khác nhau, ở `60×/M3a`, `30×/M3a`, `30×/M3b` và `60×/M3a`. Chat dùng Mock. |
| Dùng lại DB và vòng đời tiến trình | **PASS** mở lại Launcher, dùng DB có sẵn qua `DATABASE_URL` với `POSTGRES_DB` khác tên. Cùng container PostgreSQL, bỏ qua migration và seed. Đóng Chromium giữ run hoạt động. Ctrl+C dọn các tiến trình và giải phóng cổng 8000/3000. Teardown chỉ xóa Compose fixture sở hữu. |
| Lỗi và secret | **PASS** lượt cuối không ghi nhận uncaught browser exception hay fixture secret trong phản hồi Launcher/nhật ký. Các lượt trước phát hiện thiếu run header khi đọc `/status` và hai điểm đồng bộ trong harness Chromium. Đã sửa và chạy lại toàn luồng. |
| Phần còn lại | **NOT_RUN** kết nối live Gemini/OpenAI-compatible/Local, ASR thật, Windows auto-open, cấu hình `.env` và DB trên laptop Human, cài dependency từ venv rỗng và nhánh nâng 0010 bằng Launcher. Full suite G7 và OpenAPI export/gen không chạy lại ở gate tooling này. |

Evidence đã redact lưu dưới `/tmp/chargepilot-g81-smoke-restart/` gồm `smoke.json`, `fresh.json`, `reuse.json` và `launcher.log`. Smoke tạo bản sao mã tạm với `.env` fixture, Docker Compose project và cổng PG riêng. Có thể tái lập với Docker Desktop đang chạy, Node 22, backend venv và Playwright/Chromium cài riêng.

```bash
.local/g72-backend/bin/python scripts/smoke_launcher.py \
  --playwright-dir /path/to/toolkit \
  --out /tmp/chargepilot-g81-repro
```

Có thể thêm `--chromium /path/to/chromium` để dùng executable có sẵn. Lượt PASS dùng Chrome for Testing đã cache cùng ba thư viện giải nén vào `/tmp`. Smoke dùng cổng Showcase 8000/3000 và xác minh chúng được giải phóng.

## G7.6 — Nghiệm thu tích hợp cuối

**G7.6 v2** · Browser E2E và Docker final PASS trên PostgreSQL test riêng. Human đã duyệt G7.6 khi giao G8.1.

## G7.6 v1

Human và reviewer xác nhận 1.216 backend, 37 eval, 183 simulator, 111 frontend và 7 tooling PASS. Ruff, format, docs, OpenAPI và frontend build PASS. Archive restore 37/37, protected checksums 231/231, benchmark lịch sử 16/16 và CP-01 hiện hành 12/12 PASS. Pre-G7 timing MATCHED, measurement smoke/full hoàn tất và PostgreSQL teardown PASS. Verifier dừng ở Browser E2E với exit 1. Docker final khi đó NOT_RUN.

Evidence v1 ở `/tmp/chargepilot-g76-verify.ylgufl8s/`, gồm `run-status.json`, `measurement-full.json`, `measurement-smoke.json` và `pre-g7/comparison.json`.

## G7.6 v2

- Browser harness đặt `G7_TEST_SCHEMA` và `TEST_DATABASE_URL` trong tiến trình seed, rồi khôi phục environment. Playwright dùng bộ đệm Chromium đủ cho response Battle thật.
- Docker harness chuẩn hóa hai cách PostgreSQL biểu diễn cùng phép cast mảng trong CHECK constraint sau restore. Vẫn so sánh toàn bộ định nghĩa và dùng phép kiểm tra hash hiện có.
- Browser E2E **PASS** trên Next.js production build, Chromium, Uvicorn và PostgreSQL thật. Kiểm credential hai vai trò, WebSocket, xe sở hữu, role isolation, AI-1 SSE mock và refusal, quote và xác nhận booking, clock hold/release, AI-4 WHY, Battle B0 vs M3a, Live isolation và browser exceptions.
- Docker final **PASS** cho startup/readiness, auth, Battle provenance trong image thiếu `.git`, upgrade 0010 → 0011, hai run tuần tự, account và xe giữ nguyên, booking scope, backup/restore 22 bảng và 92 constraint.
- Focused regression **PASS** với 9 pytest tooling, Ruff, format và syntax JS/Bash. Comparator nhận diện đủ 92 định nghĩa tương đương và phát hiện đổi literal, type hoặc tên. Teardown **PASS** trên cả sáu project đã tạo, với 0 test schema trước khi xoá và 0 container/network của từng project sau teardown.

Evidence v2 ở `/tmp/chargepilot-g76-v2.4oenyaSs/`, gồm `remediation-status.json`, `browser-4/browser.json`, `docker-3/docker-final.json` và terminal logs theo lượt. V2 chỉ sửa harness. Full verifier và live LLM **NOT_RUN** cho v2. [Tiêu chí](G7_RELEASE_PLAN.md).
