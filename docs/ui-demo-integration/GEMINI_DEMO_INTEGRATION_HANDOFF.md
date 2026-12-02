# GEMINI — Bàn giao tiếp tục tích hợp và test ChargePilot Demo 3D

## 1. Vai trò, repo và đích đến

Bạn là Implementation Engineer và QA Engineer của ChargePilot P-019 (SC-16/T019). Tôi là Tech Lead. Codex đã triển khai một phần và hết ngân sách giữa chừng. Hãy **tiếp quản code đang có, chỉnh sửa code thật, chạy test thật và hoàn thành tích hợp** theo các gate còn thiếu. Không chỉ phân tích, không viết lại từ đầu, không dừng sau khi đề xuất plan.

- Repo chính: `AI20K-Build-Phase-Cohort-5/P-019`, tại `~/Projects/P-019`.
- Branch thực tế tại checkpoint: `demo-3d-integration`, tạo từ develop đã merge AI-1 Hotfix V4 và PR #31.
- BASE được Codex khóa: `4d57836933626d812ace5598215519022751f953`.
- Mirror chỉ để đối chiếu code đã upload: https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/b1c4bf9da77b6fffc07348b7d2fdfd7d1d648c08
- Source demo-3d-test tham khảo: `8ad162e6db5fbb1684e7def1fcb5f346ce624c3e` (local); snapshot mirror `1430b71a010e3304e276c2ca8d8a2032fa2723f2`. Không phải BASE target.

**Chú ý:** tôi chủ định bỏ `.github/` và `demo-integration/` khi upload mirror cho reviewer; tuyệt đối không suy ra chúng cần bị xóa ở repo chính. Không checkout/merge mirror vào target. Chạy trên branch hiện có tại repo chính, không tạo worktree. Target code là nguồn sự thật.

### Tài liệu cần đọc (theo thứ tự)

1. `AGENTS.md`, `CLAUDE.md`, các instruction theo module và HANDOFF/PROJECT_STATE hiện hành, tuân theo routing của repo.
2. `docs/handoff/DEMO_PORT_PROGRESS.md` — checkpoint thực tế của Codex, nguồn chính về việc đã làm.
3. `demo-integration/DEMO_PORT_PLAN_V2.md` — specification, đặc biệt §2–5, G3–G5.
4. `demo-integration/DEMO_PORT_CHECKPOINT_ACCEPTANCE.md` — independent review của checkpoint, nếu đã được tôi đặt ở đó.
5. `demo-integration/DEMO_REFERENCE_MANIFEST.txt`, plan gốc v3 và UI source whitelist: chỉ đọc file liên quan đến phần đang thực hiện; không scan toàn bộ reference, không execute hay copy source cũ nguyên khối.

Nếu reference/report không còn local, dùng checkpoint và specification tóm tắt trong prompt này; không coi thiếu reference là lý do làm lại G0–G2. Chỉ yêu cầu tài liệu cụ thể nếu thật sự cần để giải quyết một blocker.

## 2. Trạng thái bàn giao đã nghiệm thu độc lập

Verdict: **APPROVED TO CONTINUE FROM G2 — NO-GO MERGE / FULL DEMO ACCEPTANCE.**

| Gate | Tại checkpoint | Phần chưa xong |
|---|---|---|
| G0 — Baseline lock | PASS | Verify nhanh branch, BASE, trạng thái local và vùng protected. Không chạy lại toàn bộ G0. |
| G1 — 3D engine | PARTIAL | Engine, scene mapping, renderer, tour, mock dev fixture đã có; còn browser WebGL, reset và FPS thực. |
| G2 — Trace Python | PARTIAL | Observer, collector, S9, 2 gzip bundles, replay endpoint đã có; còn S9/API tests, validation frontend, provenance cuối. |
| G3 — Battle/Presentation | Chưa hoàn thành | Kết nối UI với trace thật, playback, KPI, scenario controller, OpenAPI/schema. |
| G4 — Resident | NOT_RUN | Booking thật, ChatPanel V4, selection/continuity, role sessions. |
| G5 — Live/polish | NOT_RUN | Live adapter, AI-4 đúng context, E2E/role isolation. |

Independent review thấy engine vẫn giữ phần lớn code 3D gốc; AI-1 parser V4, regression V4, AI-4 core, Guard, optimizer, simulator kernel và ChatPanel không bị thay thế. Đã kiểm độc lập 5.764 frames từ 4 traces; chưa chạy full pytest/UI/real WebGL độc lập.

Các kết quả do Codex báo: baseline 75 FE tests PASS; sau G1 là 79 tests PASS, lint/typecheck và Webpack build PASS; G2 có 16 focused observer/collector/runner tests PASS. Đây **không phải** chứng nhận full CI của candidate. Baseline từng gặp vấn đề socket EPERM, Turbopack internal port và architecture test quét local ignored folder `src/simulator/claude_rd`; chứng cứ từng phần đã ghi trong checkpoint. Xác minh nguyên nhân nếu tái hiện, không sửa logic/test để né lỗi.

Các điểm vào code (verify actual tree):
- `frontend/src/app/demo/page.tsx`, `frontend/src/components/demo/DemoPreview.tsx`, `DemoSceneViewport.tsx`, `DemoSpotlightTour.tsx`, `frontend/src/lib/demo/contract.ts`, engine `StationScene3D.ts`, `DualCanvasRenderer.ts`, `sharedAssets.ts`, `sceneLayout.ts`.
- `src/services/demo_trace_service.py`, `src/services/demo_scenario.py`, `src/services/demo_profiles/s9.yaml`, `src/services/simulation_service.py`, `scripts/export_demo_traces.py`.
- `src/api/demo.py` + đăng ký router trong `src/main.py`: POST `/api/v1/demo/replay`, Operator-only, opt-in, không production, process-local lock, no-store.
- `frontend/public/demo/traces/`: hai bundle gzip từ Python thật (`hybrid_evening` và `hybrid_power_drop`).
- UI /demo hiện chỉ có preview và nút dev “Kiểm tra dựng cảnh” với mock 3 frame. Chưa có ReplayAdapter thật.
- **Merge blocker:** OpenAPI snapshot và generated TypeScript chưa có route replay. Phải regenerate từ target, không copy schema cũ.

## 3. Ràng buộc không được phá

- Profile S9 đã chốt: 3 trụ AC 11 kW, 3 trụ DC 120 kW dual-head, tổng 9 connectors (3 AC + 6 DC), zone budget AC/DC 33/214 kW, grid cap 260 kW, efficiency 0.95. Power-drop 260→150 kW từ 19:00 đến 21:00; fault DC-01-2 từ 20:00 đến 22:00, theo thời gian trạm. Giữ profile S9 **biệt lập**. Canonical station 4 connectors/106 kW và config/scenario hiện hành bất biến.
- Battle mặc định B0 vs M3a từ policy registry thật, cùng frozen workload, seed/scenario/config/tariff/horizon/incidents. Không đổi sang M3b, không chỉnh thuật toán hay chọn seed để trình diễn đẹp hơn.
- Tái dùng Three.js engine đã port, single WebGLRenderer + setScissor, shared assets, lifecycle; snapshot-driven. Không chuyển framework hay dựng renderer thứ hai vô lý.
- Python runtime là source of truth cho scheduling, SOC, charging status, StationEvent, SessionOutcome, KPI và tariff. Không JS simulator, không gán WHY giả, không fabricate KPI. Distinguish replay/recomputed_replay/live và mock_g1 (dev/test only). Offline mode không cần login/backend.
- Bảo vệ `.github/`, canonical `config/`, `src/optimizer/`, `src/guard/`, `src/simulator/` (kernel), `src/services/copilot/`, `src/llm_chat/`, AI-1 V4/AI-4, models, migrations, CI/deploy, existing regression tests. Chỉ patch additive ở demo module và boundary cần thiết; mỗi patch shared phải có lý do, test default behavior. Không chỉnh parser, consent, negotiation, HITL, safety, policy hoặc WHAT-IF worker để phục vụ demo.
- Hero mẫu Nguyễn Minh Anh VF8, SOC 52%→85%, đến 20:00, deadline 06:30. Trace checkpoint thực tế hero chỉ đạt khoảng 57.976% ở frame cuối còn hiện diện, không đạt 85%. Kể story đúng dữ liệu; đây là cơ hội demo negotiation/HITL AI-1, không phải lý do giả lập thành công. M3a giảm cost ~6.27% (evening), ~3.95% (power_drop); normal on-time 62.5% như B0, power_drop giảm 62.5%→56.25%. Không hardcode các số này vào UI; đọc finalKpis của bundle thực tế.
- Không ghi vào station live/store khi tạo replay. Live chỉ dùng local demo backend + database biệt lập. Không dùng production. Resident/Operator tokens tách riêng trong RAM, role-scoped API client/WS, không global setSession/sessionStorage overwrite, không NEXT_PUBLIC credentials.
- Không tự xóa file, reset/clean/stash/checkout file, chuyển branch, merge/rebase/cherry-pick, commit, push, PR hoặc deploy; không ghi đè user changes. Tôi sẽ thực hiện Git actions sau review.

## 4. Thứ tự thực thi — ưu tiên deadline, hoàn tất từng lát có test

### Bước 0 — Resume audit (ngắn)

Xác nhận `pwd`, repo root, remote, branch, HEAD, `git status --short --untracked-files=all`, BASE tồn tại và là tổ tiên HEAD. Inventory diff so với BASE (kể cả untracked). Xác nhận các file checkpoint, engine, bundles, profile, API, .github và V4 regressions hiện diện. Local có thể dirty vì Codex chưa commit; **đó là code phải tiếp tục**, không reset. Phân biệt known changes với thay đổi không giải thích được. Nếu branch khác, BASE khác, .github/V4 mất hoặc core bị sửa không rõ, dừng phần liên quan và báo blocker; không thao tác Git phá hủy. Ghi kết quả vào checkpoint. Không repeat baseline G0 đã có bằng chứng.

### Mốc A — P0: Đóng G2 và G3, có /demo chạy thật

1. Dùng contracts, collector, scene mapping, runner và 2 trace bundle hiện có. Implement ReplayAdapter đọc/decompress gzip theo cách phù hợp Next.js/browser; validate schema version, policies, profile, config/scenario/workload/tariff/seed parity, timestamps/horizon/frame count (24h = 1.441 frames), connector mapping/occupancy, incident planned/applied/skipped (strict, skipped=0). Fingerprint có policy không cần bằng nhau. Xử lý load/error/invalid data rõ; không fallback sang mock mà không báo.
2. Kết nối snapshot với DemoSceneViewport/engine đã có: normal/evening và power_drop; single/Battle B0 vs M3a, sync camera/timeline, play/pause/seek/speed/reset, next/previous key event, presentation flow 3–5 phút có pause tại key events: hero, giờ cao điểm/tariff, grid drop/restore, fault/repair. Source badge rõ, không cần backend cho pre-baked replay. Không render mọi frame bằng setState toàn app gây lag; giữ một renderer và lifecycle.
3. KPI từ finalKpis, event facts từ backend. Timezone trạm, peak output khác input, tariff verified=false ghi là giả định. Cumulative cost chỉ dùng chuỗi do backend cung cấp theo accounting chuẩn; nếu chưa có, hiển thị final cost chính thức, không suy diễn bằng JS. Nêu đúng trade-off on-time/cost, không giả lập AI.
4. Hoàn thành trigger recomputed replay qua API hiện có, auth Operator thật. State spec bất biến (seed, scenario, revision, hero/urgent, incidents), stable IDs, không mất hero khi rerun; last good bundle, stale response protection và bounded requests. Offline chỉ chọn trace đóng gói đúng kịch bản. Phân biệt reset playback và reset scenario. Không gọi “live” khi đang re-simulate.
5. Bổ sung focused tests S9 và API: 200 Operator, 401 không auth, 403 Resident, 404 demo disabled/production, 422 invalid, 429 busy, cách ly khỏi live runtime/DB, two policies frozen workload, đúng fault/restore và power limit. Test malformed trace, timestamp/hash mismatch, occupancy, incident/hero continuity, error giữ last good, playback/reset. Không sửa test cũ để xanh.
6. Regenerate API ngay khi route/model ổn định: `make openapi`; `(cd frontend && npm run gen:api)`; `make openapi-check`. Kiểm diff additive, FE dùng type contract đúng. Enable replay server bằng export `CHARGEPILOT_DEMO_ENABLED=1`; không giảm bảo mật.
7. Chạy focused tests mới + lint/typecheck/build, browser smoke offline nếu có. Update checkpoint với evidence. **G3 usable là milestone ưu tiên:** 2 trace thật, Battle + KPI + playback offline; giữ nó ổn định kể cả khi mốc B gặp blocker.

### Mốc B — G4 Resident rồi G5 Live, tiếp tục nếu có điều kiện

8. G4: reuse **ChatPanel V4 và booking API target**, không copy chat/negotiation cũ. Resident flow: login riêng, AI-1 booking/HITL thật, explicit confirm; chọn đúng booking đã xác nhận của user, kiểm ownership, hiển thị nguồn và clone có consent sang sim alias/stable sourceBookingId trong isolated demo. Giữ SOC/model/zone/SLA và deadline qua đêm hợp lệ; nếu không map được, báo lỗi, không tự clamp. Mở rộng DemoReplaySpec additive nếu cần để replay giữ booking được chọn, urgent booking có ID riêng; rerun/trigger không mất hero. Không write booking clone vào live. Sample persona ghi nhãn sample và không chứa PII tài khoản thật trong static gzip.
9. Auth scoped: hai phiên độc lập Resident/Operator trong RAM; chuyển role không overwrite session sản phẩm; reuse service/API/client hiện tại. Nếu ChatPanel cần injection, chọn patch nhỏ tại boundary, default legacy behavior không đổi, test chat-resume, consent/confirmation, voice, role switch và 401/403. Không chỉnh AI-1/AI-4 backend để tiện cho demo. Nếu không thể cô lập bằng patch nhỏ, ghi blocker và giữ replay usable, không bypass auth.
10. G5: LiveAdapter riêng nối REST station/bookings và WebSocket operator **thật** của demo backend biệt lập. Kiểm target route/contract trước khi gọi. Source badge LIVE chỉ khi data từ runtime thật, reconnect/stale handling, role-scoped logout/expiry. Live fault/urgent action theo quyền hiện hành; không gửi lệnh tới prod. Nhúng Operator ChatPanel reuse AI-4 WHY/WHAT-IF/HOW-TO thật; nếu AI-4 chỉ đọc live station, không cho nó giả giải thích replay. Trace facts phục vụ replay. Giữ các hiệu ứng plumbob, glowing path, cable pulse và thought bubble có evidence.
11. E2E: offline không backend, 2 role trên isolated backend, booking/HITL, replay trigger, booking survival, live REST/WS/reconnect, logout, resident/operator default regressions. Mock LLM được dùng để test wiring, phải ghi rõ; live LLM smoke khi có key hợp lệ. Không cần gọi LLM thật nếu thiếu key, không xin secret qua file/chat log.
12. Browser thật G1: 9/9 checklist scene theo plan, 9 connectors đúng ID, queue/occupied/FINISHED/paused/throttled/fault đúng, seek/reset ≥10 vòng, resize, single/battle, console errors, memory/drawCalls; FPS mục tiêu Intel UHD 620 ≥30 Battle, ≥45 single. Chỉ ghi FPS từ thiết bị thực tế. Nếu không có browser/GPU tương ứng, ghi NOT_RUN/PARTIAL và lệnh/steps để tôi test.

Nếu deadline, credentials hoặc hardware hạn chế: hoàn thành Mốc A trước, sau đó tối đa hóa G4/G5 có kiểm thử. Không tự mở rộng scope, không bỏ các test bảo vệ core. Nếu chỉ một gate bị block, làm tiếp phần độc lập; không lặp lại task đã PASS. Không tự nhận G4/G5 hoàn thành bằng stub/mock.

## 5. Test và nghiệm thu cuối

Dùng Python env hiện tại của project (verify `.simulator`/venv, Python 3.12), Node/npm đúng lock. Cài phụ thuộc chỉ khi thiếu bằng quy trình target. Không upgrade hàng loạt package. Chạy lệnh theo Makefile thực tế, kiểm path test trước; focused sau mỗi lát, full regression khi đã đóng slice tích hợp.

```bash
# Repo root, activate env đúng của repo trước
python -m pytest tests/test_services/test_trace_observer.py tests/test_services/test_demo_trace_service.py -q
# Cộng test S9, endpoint, auth, continuity mới.
python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_negotiation.py tests/test_services/test_what_if.py -q
# Cộng focused AI-4 WHY/HOW-TO/HITL, booking, chat-resume, simulator invariants.
python -m ruff check src/ tests/
python -m ruff format --check src/ tests/

# Export lại 2 gzip từ target khi backend/contract liên quan đã ổn định.
python scripts/export_demo_traces.py
make openapi
(cd frontend && npm run gen:api)
make openapi-check

make check-all
make web-check
# Makefile test không bao gồm simulator tests riêng:
python -m pytest src/simulator/tests -q
```

Kiểm trace provenance cuối (BASE/commit + dirty fingerprint thật, SHA-256, schema, incident parity, 1.441 frames/policy), số KPI từ artifact mới. Không giả clean SHA. Nếu build Turbopack lỗi môi trường, kiểm chứng workaround Webpack nhưng ghi cả lỗi gốc; không sửa CI, không khẳng định CI PASS nếu chưa chạy tương ứng. Không disable tests, không tăng timeout tùy tiện, không giấu FAIL/SKIP.

Diff audit cuối:
```bash
BASE=4d57836933626d812ace5598215519022751f953
git status --short --untracked-files=all
git diff --stat "$BASE"
git diff --name-status "$BASE"
git diff --check "$BASE"
git diff --diff-filter=D --name-only "$BASE"
git diff --exit-code "$BASE" -- .github config src/optimizer src/guard src/simulator src/services/copilot src/llm_chat
git ls-files -- demo-integration/
git ls-files --others --exclude-standard
```
Protected diff dự kiến rỗng; xác minh all protected core và existing tests, .github còn đủ. Xác minh generated schema additive, no old reference/no secret tracked. Giải thích mọi shared patch. Không commit reference/raw logs/DB files.

## 6. Checkpoint liên tục và output

Cập nhật `docs/handoff/DEMO_PORT_PROGRESS.md` **ngay khi kết thúc mỗi lát nhỏ/gate, trước các full test tốn thời gian** (giữ lịch sử Codex, append progress Gemini), gồm BASE/HEAD, file đổi, status PASS/PARTIAL/BLOCKED/NOT_RUN, test commands + exact counts/log summary, evidence và next action chính xác. Nếu còn ít context/budget, lưu checkpoint trước rồi ưu tiên test/fix quan trọng; không mở task lớn mới. Không hỏi tôi các quyết định kỹ thuật thường nhật; tiếp tục tự chủ trong scope, chỉ hỏi khi cần credentials/đổi phạm vi/safety hoặc phát hiện thay đổi người dùng không rõ.

Tạo `docs/handoff/DEMO_INTEGRATION_TEST_RUNBOOK.md` (hoặc path hợp governance) với câu lệnh được kiểm chứng:
- Offline: cài frontend theo lock, chạy /demo, smoke normal & power_drop, playback/Battle/KPI/reset.
- Full isolated demo: backend .env local và DB mới, migrate/seed qua cơ chế target, bật demo flag, backend host localhost, frontend API/WS, account test dùng local server-side; không publish credentials. Steps test AI-1 booking/HITL, selected booking, Operator replay, AI-4 và WS. Nêu rõ phần nào đã chạy thật, phần nào hướng dẫn cho tôi.
- Test matrix G0–G5, expected/actual, exact blockers, known limitations, 3–5 phút trình diễn.

Báo cáo cuối bằng tiếng Việt:
1. BASE/HEAD/branch, danh sách code/test/docs thay đổi và lý do từng shared patch.
2. Gate G0–G5 + commands, count PASS/FAIL/SKIP, thời gian, môi trường và kết quả browser.
3. KPI/trace hashes và provenance, user journey đã chạy, regression AI-1 V4/AI-4, protected diff.
4. Runbook ngắn đủ để tôi chạy thử ngay, blocker/next step.
5. Verdict **READY_FOR_INDEPENDENT_REVIEW** chỉ nếu required gates và local CI equivalents đều đạt; nếu còn G4/G5/hardware/LLM/full test thiếu: **PARTIAL / READY_FOR_LOCAL_DEMO_ONLY** khi thực sự chạy được local replay, hoặc BLOCKED khi chưa chạy được. Không tự nhận accepted/merge-ready.

**Bắt đầu ngay tại Mốc A sau resume audit ngắn. Khi G3 ổn định, lưu checkpoint và chủ động tiếp G4 → G5 trong cùng task; không chờ tôi nhắc lại. Giữ nguyên tất cả code Codex đã làm đúng và toàn bộ hotfix AI. Không tự commit/push/merge.**
