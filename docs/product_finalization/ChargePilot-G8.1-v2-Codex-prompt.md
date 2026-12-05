# ChargePilot — G8.1 v2: Targeted Remediation & Acceptance

## 0. Nhiệm vụ và phạm vi phê duyệt

Human đã review độc lập G8.1 v1 (`e4854b8` trên mirror `hieulhaiwork/Temp-ChargePilot-Simulator`, baseline G7.6 v2 `95572b4`) và quyết định **CONDITIONAL_PASS / NO-GO G8.2**. Nhánh sản phẩm local là `feature/demo-showcase`. Git local là source of truth; SHA local có thể khác SHA mirror. G8.1 v1 đã PASS 36/36 pytest tooling (29 test Launcher), Ruff, doc-check, PostgreSQL 16 thật, Chromium login hai vai trò, Start/Stop/Restart 3 run riêng, retention user/owned vehicle và giải phóng cổng. **Không làm lại G8.1 từ đầu.**

Human phê duyệt G8.1 v2 với chính xác bốn work items:

1. **P1-01:** Sửa preflight/nâng checkpoint 0010 → 0011 và bảo toàn account/catalog/owned vehicle.
2. **P1-02:** Đưa toàn bộ test Launcher vào CI và `make check-fast`; mở rộng scoped lint/format.
3. **P2-01:** Restart chỉ được chạy trên cùng DB/checkpoint hiện hành; từ chối đổi DB trước khi dừng runtime.
4. **Cleanup:** Chuyển đúng ba file governance ở root vào `.github/`, cập nhật tham chiếu cần thiết.

**Quota Codex còn khoảng 27%. Ưu tiên execution trực tiếp, diff nhỏ, không audit toàn repo/không tạo roadmap mới/không viết báo cáo dài.** Thực hiện lần lượt theo thứ tự trên, dùng code/harness/venv hiện có. Không hỏi lại các quyết định đã duyệt. Nếu gặp blocker ngoài khả năng hoặc quota, dừng tại checkpoint nhỏ, báo phần còn thiếu, không tự mở rộng phạm vi.

### Takeover bắt buộc

- Đọc `AGENTS.md`, phần checkpoint hiện hành trong `docs/handoff/HANDOFF.md`, `docs/handoff/CURRENT_REPORT.md`; đối chiếu `git status --short`, `git diff --stat`, branch, HEAD; nhận lock đúng protocol trước khi chỉnh sửa, giữ các thay đổi hợp lệ của Human/agent trước.
- Đọc đúng file liên quan từng work item bên dưới; không re-read toàn bộ docs/ADR/benchmark/evidence, không quét mọi module để tìm cải tiến khác.
- Không commit, push, PR, merge, deploy, reset/clean/stash hoặc restore ghi đè thay đổi. Không dùng secret thật, không in `.env`, API key, mật khẩu hoặc URL DB đầy đủ. Không dùng DB product để test hoặc xóa DB/volume hiện hữu.
- **Bất biến:** Unified Core, optimizer/registry/physics, Guard, PG ownership fence, JWT/role, AI-1 consent/CAS, AI-4 read-only, Battle isolation, one primary runtime/worker, frozen benchmarks, lịch sử/evidence và AI logs giữ nguyên. Không thay đổi `src/`, migration schema, frontend sản phẩm, manifests dependency, public deployment/CI triggers. Không triển khai Public Live (rolling workload/no-hold), redesign UI, zero-setup bootstrap, provider mới hoặc G8.2.

## 1. P1-01 — Fix 0010 → 0011 (bắt buộc)

### Bằng chứng độc lập

File: `scripts/launcher/database.py`, `inspect_checkpoint()` và `unused_0010()` (~L85–140). Reviewer tạo DB PostgreSQL 16.16 riêng ở revision 0010, không có run, schema đúng; `inspect_checkpoint()` FAIL với lỗi đã sanitize. PostgreSQL thực tế ghi:

```text
ERROR: column runs.started_at does not exist
```

Nguyên nhân: `table.select().limit(1)` từ `Base.metadata` hiện tại chọn tất cả cột head 0011 dù DB 0010 chưa có `started_at`, `heartbeat_at`, `finish_reason`, `run_inputs`. Ngoài ra, `unused_0010()` hiện loại trừ catalog tables nhưng không loại trừ `users` và `owned_vehicles`; khác với migration guard của `migrations/env.py`, vốn cho phép nâng 0010 chưa có operational data nhưng có account/owned vehicles/catalog hợp lệ. `inspect_checkpoint()` còn trả về `Checkpoint(revision="0010", migrate=True)` trống accounts/catalog, trong khi `_prepare_db()` kiểm tra các role còn thiếu **trước** khi migrate; sửa query đơn thuần chưa đủ.

### Cách sửa tối thiểu

- Đọc `migrations/env.py` (`_guard_online_target`), revision 0011 và đúng phần liên quan `scripts/launcher/database.py`, `controller.py` (`_prepare_db`, `_summarize_db`, `_validate_accounts`), `scripts/seed_demo_accounts.py`. **Migration guard hiện hành là chuẩn, không sửa/weaken guard.**
- `unused_0010()` thực hiện kiểm tra existence (`SELECT EXISTS (SELECT 1 FROM <tên bảng tin cậy từ metadata>)` hoặc SQLAlchemy expression tương đương không chọn cột revision mới). Không interpolate identifier từ input người dùng; dùng tên table được allowlist/quote đúng. Giữ kiểm tra table set, revision, local app role, schema public, owner, privilege và advisory-lock như cũ.
- Khớp tập bảng operational với guard 0010: loại trừ catalog tables và `users`, `owned_vehicles`; **mọi bảng operational, đặc biệt `runs`, phải rỗng**. DB có owner đang active, data vận hành hoặc schema lạ vẫn phải refuse. Không bỏ kiểm tra nào và không nới checkpoint URL.
- Nhánh 0010 hợp lệ phải đọc được tình trạng catalog/credential/account thật, theo cột có ở 0010, hoặc sắp xếp preflight lại để sau migrate đọc DB thật trước khi xác định provisioning role. Không giả định tài khoản/catalog rỗng chỉ vì chưa head. Kết quả `inspect` phải đủ cho UI biết role nào còn thiếu. Nếu có sẵn cả hai role thì Start không yêu cầu password mới, không seed lại hay overwrite account/vehicle/catalog hợp lệ. Nếu thiếu đúng một role, chỉ provision role đó theo CLI/guard hiện có. Validate input và password; chặn thiếu role trước claim run.
- Sau upgrade, đọc lại revision, account, catalog và readiness. Chỉ seed phần thật sự thiếu theo quy trình G7. Không chạy `alembic current` (guard cũ không dành cho command này), không direct INSERT/UPDATE để bypass provisioning. Không đổi schema/version Alembic hoặc tự migrate DB historical.

### Regression bắt buộc

Thêm focused test ở `scripts/tests/test_launcher.py` (hoặc module test gần nhất) và một đường kiểm chứng PostgreSQL thật có thể tái lập. Tận dụng fixture/harness G7/G8 hiện có; `scripts/smoke_docker_checkpoint.py` đã có logic chuẩn bị 0010. Nếu cần fixture public schema để Launcher nhận đúng target, tạo **DB riêng disposable với non-admin app role** và dùng phương thức fixture-only để dựng đúng 0010 (ví dụ snapshot/restore từ fixture migration, hoặc đảo đúng thay đổi revision 0011 trong DB test mới, không chứa run). Không thay migration guard để cho product DB chạy `upgrade 0010`; không truyền `chargepilot_test` hoặc test schema làm product checkpoint. Teardown chỉ tài nguyên do test sở hữu; không xóa volume/database của Human.

Tối thiểu chứng minh trên PostgreSQL thật:

| Case | Acceptance |
|---|---|
| 0010 chưa có data vận hành, DB trống | Preflight migrate=True; nâng 0011 và provision đúng, không gặp missing column |
| 0010 có catalog, credential Resident/Operator và owned vehicle hợp lệ, chưa run | Nâng 0011 thành công; đúng user/vehicle IDs từ trước và không seed/overwrite lại; không yêu cầu mật khẩu mới |
| 0010 có dữ liệu operational hoặc lock owner active | Preflight refuse, không migration/seed/claim run |
| DB 0011 đã được chuẩn bị | Reuse như v1, không migrate/seed lại |

Thêm test case role thiếu một bên nếu dùng chung logic preflight; dùng fixture gọn, không cần hàng chục biến thể. Báo kết quả thực tế và lệnh tái lập. Nếu PostgreSQL/Docker thật không chạy được, báo `NOT_RUN` kèm blocker, không đổi thành stub PASS.

## 2. P1-02 — CI và check-fast thực sự chạy test Launcher

Bằng chứng reviewer: `python -m unittest discover -s scripts/tests -p 'test_*.py'` chỉ chạy 7 tests; `python -m pytest scripts/tests -q --tb=short` chạy 36 (7 cũ + 29 Launcher). CI báo xanh trong khi bỏ qua Launcher pytest tests.

- Trong `.github/workflows/ci.yml`, thay đúng bước DB-free tooling `unittest discover` bằng `python -m pytest scripts/tests -q --tb=short` hoặc command tương đương thu đủ test cũ + mới. Không đụng trigger, concurrency, runner, jobs/deploy, test database setup/teardown hay các lệnh test backend/eval/simulator hiện có.
- Trong `Makefile`, cập nhật `check-fast` cùng cơ chế test; đưa `scripts/demo_launcher.py`, `scripts/launcher/`, `scripts/smoke_launcher.py`, `scripts/tests/` vào scoped Ruff check/format trong CI và `check-fast` (không bỏ phạm vi tooling đã có). Dùng `node --check scripts/launcher/launcher.js`, `node --check scripts/smoke_launcher.mjs`, `bash -n scripts/demo_launcher.sh` để kiểm tra assets/entrypoint; chỉ đưa vào CI nếu môi trường job sẵn có executable phù hợp, không thêm setup job/trình cài mới.
- Test thuần tooling không truy cập product DB/live LLM; regression PG thật dùng fixture tách biệt và không khiến DB-free CI step phụ thuộc `.env` hay Docker product. Nếu tích hợp real-PG regression vào CI, chỉ đặt tại job có PG fixture hợp lệ, không thiết kế lại pipeline. Không sửa verifier G7 historical chỉ để buộc full G7 chạy test mới.
- Chứng minh hiện tại `pytest scripts/tests` thu đủ **ít nhất 36 tests + các regression mới**, toàn bộ 7 test cũ vẫn chạy. Không đổi test sang skip/xfail hoặc sửa mất assertions để xanh.

## 3. P2-01 — Restart chỉ trên checkpoint đang hoạt động

Bug: `scripts/launcher/launcher.js` hiện cho sửa DB/Compose khi phase `ready`. `Controller.launch("restart", ...)` (~L186–195) chỉ validate lựa chọn cơ bản và AI; `_restart()` gọi `stop_all()` trước `_start()`. Nếu user chọn dedicated chưa provision hoặc DB khác, có thể dừng runtime cũ rồi mới lỗi; dialog hứa giữ tài khoản/xe/lịch sử là không chính xác khi đổi DB.

- Ghi nhận DB target/choices hiệu lực ở controller khi một Start thành công (identity nội bộ, không expose URL/password). Cùng checkpoint được xác định theo lựa chọn DB và đích canonical thực tế; không chỉ so sánh một label UI hoặc tên DB. Dọn trạng thái đó khi Stop/lỗi theo state machine; không lưu secret vào preset/UI.
- Khi `ready`, disable DB selector, compose project/start-compose và các action đổi DB (đã disable create/inspect nếu phù hợp). Chú thích ngắn: "Muốn đổi database, Stop trước rồi chọn checkpoint mới." Giữ quyền đổi tốc độ, station/scenario/policy/provider/negotiation hợp lệ cho Restart; không redesign giao diện.
- **Backend cũng phải enforce**, không chỉ disable UI: POST restart với DB target khác, hoặc yêu cầu Compose target khác, phải bị reject 409/LauncherError trước khi schedule/stop bất kỳ child nào; phase vẫn ready, run_id cũ còn nguyên. Vẫn yêu cầu `confirm_new_run=true`, không nhận account provisioning khi Restart, giữ kiểm tra choices/provider. Cho phép Restart cùng DB thực sự với option hợp lệ; tạo UUID run mới, giữ account/owned vehicle/history. Stop rồi Start được đổi DB theo flow tường minh.
- Focused tests: restart khác checkpoint bị từ chối trước `stop_all` và không làm mất effective run; restart cùng checkpoint hợp lệ; đổi DB sau Stop được phép. Có assertion backend/controller, và nếu có browser smoke fixture sẵn, verify DB controls disabled khi ready — không cần chạy lại full Chrome scenario G7.

## 4. Cleanup root — CHỈ ba file governance

Di chuyển (không xóa nội dung hồ sơ, không tạo bản trùng):

```text
CONTRIBUTING.md    → .github/CONTRIBUTING.md
CODE_OF_CONDUCT.md → .github/CODE_OF_CONDUCT.md
SECURITY.md        → .github/SECURITY.md
```

- Dùng move an toàn cho working tree, giữ các thay đổi chưa commit. Sửa các path rules tương ứng trong `.github/CODEOWNERS` và các link tương đối/tham chiếu đang sử dụng; rà bằng `git grep` cho đúng ba tên file. Giữ nguyên owner assignments/branch protection/triggers. Không sửa/xóa historical evidence hoặc hồ sơ BTC chỉ để cập nhật link lịch sử.
- Cập nhật ngắn nội dung template lỗi thời của `CONTRIBUTING.md` (quy trình đóng góp ChargePilot, tham chiếu AGENTS/README) và `SECURITY.md` (không trỏ báo cáo security vào starter-code-template; nếu chưa có private advisory/report channel đã xác minh, hướng dẫn liên hệ riêng maintainer, không bịa địa chỉ/SLA). Giữ nguyên tinh thần quy tắc ứng xử. Cập nhật relative links theo vị trí mới, không viết tài liệu governance dài.
- **Không tự ý di chuyển/xóa bất kỳ file khác**: `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `README.md`, `JOURNAL.md`, `WORKLOG.md`, `LICENSE`, `.env`, `.env.example`, Docker/Render/Makefile/pytest/Ruff/Alembic/Git/dependency configs. `JOURNAL.md` và `WORKLOG.md` có protected checksums và là deliverables BTC. Không chỉnh sửa frozen checksums, AI logs hoặc archived G7 evidence.

## 5. Verification tối thiểu — ưu tiên quota

Dùng backend venv existing `.local/g72-backend` (hoặc venv backend đã xác nhận), Node 22; **không cài lại toàn bộ dependencies/frontend nếu đã có**. Chạy từ repo root, không lấy secret thật. Đặt `PY` tới interpreter hợp lệ (ví dụ `PY=.local/g72-backend/bin/python`).

```bash
"$PY" -m pytest scripts/tests -q --tb=short
"$PY" -m ruff check scripts/demo_launcher.py scripts/launcher scripts/smoke_launcher.py scripts/tests
"$PY" -m ruff format --check scripts/demo_launcher.py scripts/launcher scripts/smoke_launcher.py scripts/tests
"$PY" scripts/check_docs.py --all
node --check scripts/launcher/launcher.js
node --check scripts/smoke_launcher.mjs
bash -n scripts/demo_launcher.sh
git diff --check
git status --short
git diff --stat
```

Chạy regression PG thật cho 0010 theo mục 1. Chạy đúng tooling command mới của CI hoặc kiểm tra pytest collection thực tế. Chỉ smoke lại luồng cùng DB/đổi DB ở mức cần xác nhận lỗi P2-01; có thể tái sử dụng smoke/harness v1, không thêm browser framework. Kiểm tra 3 file governance ở đúng nơi và link/owner path hiện tại khớp. **Không chạy full `make check-all`, full G7.6 verifier, 1.216 backend tests, simulator/eval suites, frozen benchmark hay Docker build toàn hệ thống chỉ để tăng số PASS**; G8.1 v2 thuần tooling, không thay runtime/API/schema. Nếu phát hiện phải thay core để giải quyết lỗi, dừng và báo Human thay vì vượt scope.

## 6. Handoff và điều kiện đóng gate

Cập nhật ngắn `docs/handoff/CURRENT_REPORT.md`, `docs/handoff/HANDOFF.md` theo protocol, nhả lock (không tạo thêm nhiều docs, không xóa history). README chỉ sửa nếu cần ghi rõ đổi DB phải Stop trước hoặc đường dẫn governance; không viết lại README. Báo tiếng Việt, tối đa một báo cáo ngắn:

- Từng work item: P1-01/P1-02/P2-01/Cleanup — `PASS`, `FAIL` hoặc `NOT_RUN`, file thay đổi và lý do.
- Với PG: revision, case 0010, account/vehicle retention, refusal; fixture riêng, teardown status; lệnh tái lập và vị trí evidence đã redact nếu có. Không log secret hay claim kết quả chưa chạy.
- Số test pytest thực tế (cũ và thêm), lint/format/docs/syntax, CI discovery đã sửa (không nói GitHub Actions PASS nếu không chạy thật).
- Git status/diff summary, hạn chế còn lại, next action. Không tự approve công việc của mình, không tự nhận G8.1 ACCEPTED hoặc khởi động G8.2.

**Chỉ đặt `HANDOFF_READY` nếu cả bốn work items hoàn tất và kiểm chứng bắt buộc thật sự PASS; nếu quota/môi trường chặn, ghi rõ phần chưa hoàn tất và trạng thái BLOCKED/WORK_IN_PROGRESS theo HANDOFF protocol.** Human sẽ mirror code và reviewer nghiệm thu độc lập.

**Bắt đầu sửa ngay theo thứ tự P1-01 → P1-02 → P2-01 → Cleanup → targeted verification/handoff. Không dừng sau khi chỉ viết kế hoạch.**
