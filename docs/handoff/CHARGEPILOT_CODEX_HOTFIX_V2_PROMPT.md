# CODEX TASK — ChargePilot develop Hotfix V2 (P0 consent/idempotency + P1 integration)

**Vai trò:** Senior Software Engineer/Tech Lead triển khai hotfix có kiểm chứng, không dừng ở lập kế hoạch.
**Workspace:** repository chính P-019 đang mở trong Codex. Làm việc trực tiếp từ repo đó; không giả định có thư mục ai1-review, /tmp/p019-hotfix-review, bản sao mirror hoặc script tạm của ChatGPT.
**Nguồn giao việc:** file CHARGEPILOT_HOTFIX_REACCEPTANCE.md đi kèm (đặt tại docs/handoff/CHARGEPILOT_HOTFIX_REACCEPTANCE.md hoặc đường dẫn repo-local người dùng cung cấp). Đọc toàn bộ, kể cả phần probe cuối tài liệu. Các probe cố tình assert hành vi lỗi để chứng minh hiện trạng; không đưa nguyên trạng vào CI như test nghiệm thu.
**Mục tiêu:** hoàn thành một vòng Hotfix V2 tập trung, đóng các blocker đã xác minh, giữ AI Value, khả năng tái lập G4, các invariant Unified Core/Guard/HITL và các flow FE/BE hiện có. Không viết lại hệ thống.

## 0. Preflight (bắt buộc)

1. Đọc AGENTS.md, CLAUDE.md, các rule áp dụng, ARCHITECTURE.md, docs/plan/30-ai.md, các ADR/contract liên quan đến Unified Core, Guard, HITL, idempotency, AI-1/AI-4, HANDOFF và báo cáo nghiệm thu đi kèm. Tuân thủ ownership/lock/handoff của repo; không ghi đè thay đổi của thành viên đang làm song song.
2. Kiểm tra git status, branch, HEAD, remote/tracking, diff đang có. Ghi SHA base chính thức. Snapshot mirror được Tech Lead review là 1b84d685c289b59c6171af936ff1949b5afe316e (trước đó 83f605d). SHA repo chính có thể khác do mirror, **không checkout/reset/force-push theo SHA mirror**. So code/module và test thay vì yêu cầu commit hash trùng. Nếu thay đổi mới liên quan, đọc lại trước khi sửa và bảo toàn các thay đổi hợp lệ.
3. Làm trên branch/worktree riêng cho hotfix nếu chưa có branch task phù hợp; không checkout đè dirty worktree, không tự chuyển branch nếu làm mất thay đổi người dùng. Không tự commit/push/merge/rebase/force-push. Chỉ sửa code và test repo-local, cập nhật handoff.
4. Dùng môi trường đã có trong P-019 (ví dụ .simulator/bin/python hoặc .venv). Nếu thiếu dependency, dùng requirements.txt và hướng dẫn repo, ev2gym==2.0.0 cài --no-deps khi cần. Ghi version Python/SciPy/HiGHS/EV2Gym và DB. Chỉ SQLite cô lập hoặc PostgreSQL CI/staging được cấu hình cho test; tuyệt đối không đụng production DB, secrets hoặc gọi LLM trả phí để test nếu chưa được cấp cấu hình hợp lệ.
5. Tái hiện các lỗi bằng probe độc lập trong báo cáo và test baseline có liên quan. Nếu lỗi đã được fix bởi commit khác, kiểm chứng và không sửa lại. Ghi rõ red-before/green-after mới. Trước khi viết code, lập checklist ngắn theo Gate A–D dưới đây, rồi **thực hiện ngay**, không chờ phê duyệt plan trung gian. Nếu bị chặn môi trường thì tiếp tục các phần không bị chặn, báo chính xác giới hạn; không đoán PASS.

### Baseline / acceptance context đã xác minh độc lập

- 180/180 simulator PASS, G4 full harness 48/48 runs; B0/B1/B1+/B2 resolved 0/9, 2/9, 6/9, 6/9; Original SLA 16/25 cả bốn arm, Effective SLA 16/25, 18/25, 22/25, 22/25; safety/peer regression/privacy đều 0; blind offline 40/40. Live LLM NOT_RUN.
- Regression rộng của bản hotfix V1: 332 PASS/3 FAIL/24 ERROR setup; login limiter không reset giữa test. Khi reset limiter bằng fixture test-only, hai nhóm Copilot API 29 PASS/4 FAIL do REST throttle 5 giây. Không phải lỗi môi trường cần bỏ test.
- H1/H2 đã được Tech Lead chấp nhận trong phạm vi đã kiểm. H3 sửa được LLM đổi args nhưng chưa end-to-end client consent. Còn các lỗi idempotency replay, T2 TTL, phủ định, typed grounding, non-stream error đã tái hiện. Đọc report để lấy vị trí và probe cụ thể.
- Snapshot hashes và benchmark cũ là bằng chứng để đối chiếu, không thay thế chạy test trên HEAD sau hotfix V2.

## 1. Invariant bảo toàn (không thương lượng)

- Giữ các sửa H1/H2: giải phóng setpoint FINISHED không mất occupancy; revive không dùng stale held setpoint; emergency time/Guard cùng snapshot như hiện có; stale_state vẫn chặn lệnh thường; pending safety chỉ clear sau khi xác minh an toàn. Không xóa safety hold/reset clock để test pass. Không sửa optimizer LP/B0–M3b, charging physics, baseline policy hoặc contract AI-4 để che lỗi BE.
- Shared Core/BE là source of truth cho receipt, state, clock, ownership và DB. Ưu tiên sửa BE để phục vụ AI-4, trừ khi có giải pháp nhỏ hơn ở AI-4 mà không trùng chức năng và không phá contract. Không thêm một optimizer, Guard, negotiation coordinator, job service hay grounding engine thứ hai.
- AI-1 vẫn advisory/explicit consent; T2 verify baseline/candidate cùng snapshot, không xấu peer SLA, privacy scope đúng, immutable original SLA và effective SLA tách biệt; không được auto apply. Giữ G0–G4, không mở G5 production. AI-4 WHY/WHAT-IF/HOW-TO giữ typed evidence, sandbox chỉ advisory applied=false, quyền resident/operator; HOW-TO qua chat theo boundary hiện hành.
- Chỉ code thay đổi thuộc phạm vi hotfix. Không đổi dataset labels, frozen holdout, hash, expectation scientific metric, solver tolerances, production timeout hoặc test bỏ qua để làm đẹp kết quả. Nếu có một test legacy mâu thuẫn với contract throttle mới, ghi rõ thay đổi contract rồi sửa test để assert cả trường hợp reject và accept; không xóa coverage.
- Thay API/schema khi thật sự cần thiết, cập nhật cùng OpenAPI / generated client / FE consumer thực tế; không tạo breaking change ngoài phạm vi. Giữ app web người dùng và tránh sửa kiến trúc UI/3D showcase. Không đụng branch demo-3d của thành viên khác.

## Gate A — P0: FR2/HITL và idempotency (bắt buộc đóng trước các Gate còn lại)

### A1. Ràng buộc consent end-to-end với đúng quote

Review src/llm_chat/nodes/act_node.py, human_review_node.py, graph/state/tools/charging.py, src/api/routes.py, src/models/schemas.py, FE chat client/components/types và charging_service. Tái sử dụng request normalization/hash và state proposal_quote đã có, tránh duplicate hashing scheme nếu có thể dùng helper chung.

Hiện tại server tạo quote_id trong interrupt nhưng ChatResponse bỏ ID thành pending={tool,args}; PATCH chat/sessions/{session_id} chỉ nhận resume, nên approve đến trễ từ card cũ có thể execute interrupt mới cùng thread. Probe AC80 → reject → DC95 → delayed approve AC vẫn book DC95 (DB thật).

Yêu cầu:
- Trả opaque quote_id (hoặc interrupt/confirmation ID có semantics tương đương rõ ràng) cùng card/pending trong **cả non-stream và SSE**. FE lưu ID thuộc chính card đang hiển thị/lần bấm; không lấy ID từ global mutable "last proposal" trong thời điểm gửi.
- API resume cho confirm_booking bắt buộc nhận và so sánh ID với interrupt đang chờ phía server, owner/session/action và expiry. Missing/mismatch/stale từ tab cũ -> typed 409 hoặc 422 đúng convention, không gọi Command(resume...), không mutate DB, không consume interrupt mới. Cả approve/reject stale phải bị từ chối. Giữ concurrency reservation hiện có. Risky tool khác nếu vẫn tồn tại tuân thủ contract riêng; không phá luồng chỉ vì thiếu quote booking.
- Pending/action chỉ lấy normalized request server-side, kiểm request hash; LLM không được tự thay args request. Không dựa vào client gửi request/hash để xác nhận sự đồng ý. Xóa/vô hiệu quote cũ nếu proposal mới lỗi/không parse được hoặc không khả thi; không để confirm bị bypass khi quote_id thiếu trong human_review; expiry kiểm cả từ act tới resume. Hiển thị đầy đủ trường ảnh hưởng booking: vehicle, current/target SOC, zone/mode, arrival/deadline, connector/time, energy/cost estimates phù hợp. Không lộ booking xe khác.
- Nếu fresh admission sau approval làm thay đổi proposal trọng yếu (ví dụ connector/zone, SOC/deadline, khung giờ cam kết và chi phí nếu thay đổi đáng kể so estimate do code trả), fail-closed/requote và xác nhận lại. Định nghĩa material drift cụ thể, nhất quán contract quote là estimate, không biến sai số ước lượng không trọng yếu thành vòng lặp xác nhận vô hạn. Kiểm tra tại ranh giới admission/commit dùng chung, không tạo engine mới và không duplicate expensive rollout nếu có thể so sánh proposal vừa tính. Giữ booking trực tiếp qua form và consent parity.
- Đồng bộ FE, API models, OpenAPI và generated contract nếu repo sử dụng; UI xử lý quote expired/mismatch bằng yêu cầu lấy thẻ mới, không tự gửi lại approve.

Regression bắt buộc (test thật ở API + SQLite/PG integration, scripted/mock LLM):
1. AC80 quote → LLM gọi confirm DC95 hoặc đổi soc_now/vehicle/hidden fields => không interrupt sai/không ghi DB, yêu cầu quote lại.
2. Valid AC80 confirm cùng ID => booking đúng các trường đã chấp thuận; reject => không ghi booking.
3. AC80 old card reject, DC95 new card cùng phiên, delayed approve/reject old ID => 409/no write, DC95 vẫn pending; đúng new ID mới được phép.
4. Missing ID trong booking resume, TTL hết, owner/session khác, quote infeasible/parse fail, hai tab/parallel resume, double click => không mutate ngoài đúng consent.
5. Nếu admission không còn phù hợp proposal thì báo requote, không tự commit thay đổi đáng kể. Verify API/SSE/FE client có truyền ID và các trường F1/S3 hiện hành vẫn chạy.

### A2. Idempotency không hồi sinh booking đã hủy

Review repository.find_idempotent, charging_service.book, chat idempotency key, API/ADR. Hotfix V1 delete row khi booking CANCELLED, khiến same old key + same request tạo booking mới (tái hiện DB thật).

- Không xóa idempotency tombstone để tái sử dụng key của hành động đã hoàn tất, kể cả booking đã bị hủy. Replay same key + same request trả historical cancelled receipt rõ trạng thái hoặc typed conflict (chọn theo ADR/response contract), không báo active success, không re-execute. Same key + different request vẫn mismatch. Nếu booking row thiếu: fail closed/typed historical conflict, không silently rebook.
- Booking mới hợp lệ dùng proposal/quote_id/idempotency key mới; không dùng idempotency theo toàn thread. Reuse existing persistence/transaction; tránh thêm migration nếu không cần. Mutation concurrency giữ invariant exactly-one, check trước commit và trong lock.
- Test cả form và chat path: create → cancel → replay same key = không row mới/event mới; fresh key được xét admission và đặt mới nếu hợp lệ; same key concurrent chỉ một; cancelled receipt không được hiển thị như booking đang active. Kiểm tra PostgreSQL nếu môi trường có DB test riêng; nếu không, ghi PENDING.

**Gate A PASS** chỉ khi test end-to-end P0 (bao gồm stale quote API và actual DB replay) xanh. Không chuyển sang thay đổi lớn khác khi P0 còn đỏ; giữ bản sửa H1/H2 nguyên vẹn.

## Gate B — P1: AI-1 lifecycle và NL

### B1. TTL tại thời điểm thực sự commit, không chỉ đầu request

Review src/services/copilot/negotiation_lifecycle.py (_sync_runtime_clock, approve_proposal, reject/list/get), negotiation_nl.py (submit_counter_offer), runtime.py decision_lock/capture_atomic_snapshot. Hiện sync đầu approve đúng nhưng trong T2 runtime clock vẫn chạy trong khi simulator ở phút cũ; probe T2 kết thúc khi hết TTL (clock 20:16, expire 20:15) vẫn APPLIED.

- Dùng timebase authoritative của runtime/station, cùng timezone và simulation minute semantics; không dùng wall UTC trực tiếp thay simulated time. Sync ngoài vùng read-clock-paused/decision lock, trước mỗi fresh snapshot và sau async rollout trước commit; trong lock recheck actual expiry, version, current commitment, safety status, freshness và pending/outbox state. Xử lý thời gian đã tiến trong lúc chờ lock. Nếu không sync thật được/read-clock paused/pending safety thì fail closed, không coi sync_clock() trả [] nghĩa là đã bắt kịp. Không sync dưới lock gây deadlock hoặc làm snapshot cũ được coi như mới; bounded retry hoặc expire phù hợp.
- Recheck cùng nguyên tắc đối với reject/counteroffer có await LLM/rollout, và không persist option/proposal stale. Preserve rollback/reconciliation, proposal_version, immutable original/effective SLA, B01–B04 invariants.
- Test expiry trước approve, expiry DURING T2 với fake clock/barrier (probe báo cáo), expiry trong lúc chờ lock, clock lag & pending safety, version/FR8 drift, valid approval và peer/safety reverify vẫn thực thi đúng; không cần delay thật.

### B2. Parser phủ định theo phạm vi mệnh đề

Review deterministic_parse_counter_offer, _extract_raw_evidence, _derive_grounded_constraints và grounding LLM chung; giữ cơ chế source-of-truth hiện tại.

- Những câu cũ đã không allow; hai biến thể còn sai: "Tôi không đồng ý cho lùi tới 07:30", "Không được phép lùi tới 07:30" vẫn allow_deadline_extension=True. Xử lý từ phủ định + trợ từ/quan hệ "cho", "phép", "với", từ chối trong mệnh đề, giá trị SOC và giờ; nếu conflicting/multi-bound hoặc ambiguous thì hỏi lại, không suy diễn consent. Explicit refusal thắng. Không blanket chặn "không": "có thể trễ không quá 15 phút" là bound hợp lệ; "không dưới 75%" là SOC floor.
- Áp dụng cùng rule cho deterministic và grounding LLM; tránh regex patch case-by-case không có invariant hoặc duplication pipeline. Không đổi prompt/provider nếu không cần; không auto apply.
- Thêm adversarial regression tập riêng, Việt/Anh/mixed, negative/positive và LLM mock sai; test no unauthorized concession, không tốn rollout khi ambiguity/refusal; giữ 40-case frozen holdout byte-for-byte.

**Gate B PASS:** tất cả G2/G3 targeted + new regression đạt; no expired apply, no false allow trong bộ adverse, G4 phương pháp và original SLA invariant không đổi.

## Gate C — P1: Shared Chat, AI-4/BE seam, CI portability

### C1. Typed error và receipt đúng trong cả 3 đường chat
- src/api/routes.py nonstream bắt ValueError rồi tạo ChatResponse(status="completed") sai Literal hiện có; GuardrailViolation không phải ValueError. /chat và /chat/sessions resume có thể 500, SSE thêm error/done đã đúng hướng.
- Thống nhất error path tại shared boundary: typed DomainError/error envelope theo ADR, hoặc safe answer status hợp lệ; SSE luôn error + terminal done, release thread, abort/cleanup state hợp lệ. Không catch broad rồi che mọi programmer error, không trả raw exception. Test invalid tool/schema/value, guardrail violation và timeout cho nonstream/SSE/resume. Nếu booking đã commit nhưng finalize/LLM lỗi, truy vết actual receipt chính xác; không re-execute hay báo thành công sai.

### C2. Grounding theo typed evidence/đơn vị
- src/llm_chat/guardrails.py đã bỏ args nhưng stringify output rồi extract mọi số; sai 95 kW→95 kWh và substring DC-01-2 từ DC-01-20. TOOL_ERROR/LLM-derived text không phải nguồn số liệu. Kiểm đúng trường output schema và đơn vị của tool vừa chạy; exact connector membership trong output evidence/registry, không substring. Typed claims hoặc reuse existing render/evidence helper; deterministic AI-4 render không bị đổi sang LLM. Không gắn toàn bộ lời FAQ chung vào optimizer; operational facts cần evidence đúng scope. Test false unit/ID, invalid error output, valid same-unit energy/connector, privacy và WHY/WHAT-IF/HOW-TO regression.
- WHY missing projections và zone filter đã sửa ca ban đầu. Chỉ bổ sung nếu cần và có test rõ: partial coverage không khẳng định station-wide no risk, phân biệt direct fault/indirect site context có evidence. Không refactor WHY hàng loạt, không thay đổi định nghĩa AI-4.

### C3. Actuator receipt contract ở Shared Core
- src/models/station_protocols.py StationActuator.apply_commands vẫn -> None, HybridStation trả list[bool], dispatcher fallback True khi thiếu/sai receipt. Chuẩn hóa typed return (list[bool] hoặc equivalent) ở Protocol và mọi implementation/test double/caller. Không mặc định executed=True nếu thiếu receipt; fail closed/unknown/not-executed phù hợp trace, log anomaly. Preserve per-command mapping, actual occupant/booking and dependency revalidation, existing Guard. Test skipped/malformed receipt, partial batch ASSIGN chờ duyệt + SET_POWER, wrong occupant approved command, execution trace đúng và emergency/ordinary safety unchanged.
- Không đổi tối ưu LP/physical engine ngoài phạm vi receipt contract nhỏ cần thiết; không giả lập receipt ở AI-4.

### C4. Quota/throttle và bộ test CI
- Login limiter reset_login_rate_limits() có nhưng chưa dùng fixture: thêm test-only autouse/bounded isolation reset trước/sau, test riêng rate limit reject với fake monotonic. Không nâng/hủy production limits để CI xanh. Xem bounded key eviction và semaphore; public load/hạ tầng ghi follow-up, không stress production.
- WHAT-IF REST throttle 5s mới làm 4 test fail, gồm test mới submit/cancel 3 lần ngay trong window và 3 legacy. Xác định rõ contract: first valid job accepted, immediate same actor rejected 429, actor khác vẫn được phục vụ, fake time vượt cooldown accepted; terminal/cancel eviction không vô hiệu cooldown; per-actor/global active & bounded retention. Dùng fake clock, không sleep thật, không disable throttle. Giữ validation/auth/ownership đúng thứ tự: invalid patch cần typed error phù hợp, không mask lỗi auth/validation bằng quota nếu có thể validate rẻ trước admission; không chụp snapshot đắt vô ích. Existing service dùng chung chat/REST; không nhân bản queue. Thêm 2-actor fairness, cancel, terminal retention, exact owner, timeout/expiry.
- Fix CRLF: thêm .gitattributes cho frozen datasets, ví dụ eval/datasets/*.jsonl text eol=lf. Không thay content/hash ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47; kiểm clean checkout/Windows bằng test mô phỏng CRLF hoặc git check-attr. Không đổi frozen dataset để pass. Flaky safety scan có barrier mới; giữ contract timeout thực, không nới production timeout.
- Public hardening các low-risk tồn đọng (counteroffer rate cap/voice quota, memory bucket, proxy/body limit/load/PG) ghi residual backlog nếu không trực tiếp chặn demo hoặc regression; không tự mở security/refactor scope lớn.

**Gate C PASS:** targeted API/LLM/Guard/WHY và 4 test quota legacy + test mới xanh trên full run không có login setup 429. Kiểm thử lỗi xảy ra đúng status, không bỏ qua tests.

## Gate D — Showcase integration & final checks

### D1. Chọn cấu hình demo một cách rõ ràng
- config/negotiation.demo.yaml đã tồn tại, default negotiation.yaml false. catalog.load_negotiation_config() vẫn chỉ load default. Thêm selector validated theo cấu hình repo (ví dụ NEGOTIATION_PROFILE=demo/default với .env.example/docs phù hợp); cache và mọi nơi load dùng cùng profile; invalid profile fail closed, default ALWAYS false, chỉ bật trong demo isolated. Không copy đè file mặc định, không bật G5 production.
- Dùng CONTROL_LOOP_ENABLED=true, SIM_TIME_SCALE=1 cho showcase isolated. Kiểm E2E thật qua runtime app startup + actual hook/control loop, power drop → WHY evidence → AI-1 tự sinh proposal bằng coordinator hiện hữu → resident list/inspect → accept đúng proposal/version → fresh T2 → revision/applied, original/effective SLA tách biệt, safety/peer/privacy zero. UI dùng API thật, không hardcode proposal/fake KPI; nếu chưa thể chạy FE browser, kiểm thực API + smoke FE và ghi rõ browser PENDING.
- Khi demo profile không chọn hoặc control loop off: không tự trigger; startup recovery fail => hook bị khóa; no auto apply. Không mở G5, không thêm trigger thứ hai nếu không có yêu cầu cụ thể.
- Không đụng thiết kế 3D/FE ngoài thay API consent, lỗi display cần thiết hoặc demo config; UI showcase do thành viên khác sở hữu.

### D2. Final gates — chạy thật, ghi command + actual output

1. Regression P0–P1 mới + old tests: 
   python -m pytest tests/test_guard tests/test_llm_chat tests/test_api/test_routes.py tests/test_api/test_copilot.py tests/test_api/test_unified_copilot.py tests/test_services/test_failsafe_after_apply.py tests/test_services/test_safety_event_delivery.py tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py tests/test_services/test_why_engine.py -q -rs
2. Full Python + simulator: python -m pytest tests src/simulator/tests -q -rs. Giữ forecast 8 skipped như scope đã biết nếu còn đúng baseline. Không chấp nhận lỗi setup, không tự xfail hoặc skip lỗi mới. Test H1/H2 phải PASS.
3. Ruff check + format check theo Makefile/CI. OpenAPI regenerate/check bằng scripts/export_openapi.py; nếu frontend/openapi.json thay đổi chỉ do contract cần thiết, cập nhật đúng generated artifact. scripts/check_docs.py và architecture tests.
4. Full G4 harness: python eval/ai1/run_g4_eval.py --out eval/results/ai1/g4_hotfix_v2 (raw outputs gitignored). 48/48, 0 dropped, frozen SHA đúng, offline holdout >=90% (không giảm so baseline 40/40 mà không có căn cứ), B0/B1/B1+/B2 như baseline scientific methodology, original SLA 16/25, effective SLA tương ứng 16/25, 18/25, 22/25, 22/25, safety/peer/privacy 0. Nếu metrics khác, điều tra, không cập nhật baseline tự động. Báo latency và live loop overhead thực đo; không tuyên bố live LLM PASS khi không có key.
5. Frontend: npm run lint, npm run typecheck, npm test, npm run build (đọc package.json và Node version phù hợp; dùng lockfile/npm ci nếu cần). Thêm FE test approval ID/stale and error/requote.
6. PostgreSQL CI/staging nếu môi trường test sẵn có cho mutation/idempotency. Live configured LLM smoke nếu được cấu hình và cho phép; nếu không ghi NOT_RUN; không dùng mock giả làm live proof. Không gọi production DB hoặc load test public.
7. Tóm tắt diff/locks/architectural boundaries; check no unrelated changes và no credentials/raw eval artifacts.

## 2. Handoff và điều kiện dừng
- Tạo docs/handoff hoặc docs/ai1 theo conventions repo một báo cáo HOTFIX_V2_IMPLEMENTATION_REPORT.md, cập nhật HANDOFF.md/WORKLOG nếu rule yêu cầu. Ghi base/final candidate SHA (nếu chưa commit, base SHA + git diff summary), module/file paths, nguyên nhân từng blocker, cách sửa tối thiểu, test red-before/green-after, actual results/counts/elapsed, benchmark table, limitations, config demo instructions, remaining PENDING/public risks. Release lock đúng quy trình.
- Checklist A1/A2/B1/B2/C1–C4/D1/D2 có PASS/FAIL/NOT_RUN tường minh và đường dẫn test tương ứng; không dùng "fixed" khi chỉ đọc code hoặc test mock chưa chứng minh mutation.
- Nếu phát sinh vấn đề thuộc phạm vi thì sửa/regression và kiểm tra lại đến khi các gate bắt buộc đạt. Nếu một phần ngoài scope/quota/môi trường không thể hoàn tất, ghi cụ thể và bàn giao phần đã kiểm chứng. Không tự commit/push, không merge develop/main, không xóa branch, không tự mở G5 hoặc tuyên bố production-ready.
- Dừng ở HANDOFF_READY FOR TECH LEAD REVIEW hoặc BLOCKED nếu còn P0/P1 blocking, gửi báo cáo ngắn trong chat: (1) kết quả nghiệm thu thực; (2) thay đổi chính; (3) các lỗi còn lại; (4) file report; (5) hướng dẫn chạy demo; (6) giới hạn và đề nghị Tech Lead quyết định. Không tự đánh dấu ACCEPTED final thay Tech Lead.

**Bắt đầu thực hiện ngay từ P-019. Ưu tiên Gate A/B; giữ bản sửa H1/H2 và AI Value đã xác minh; chỉ sửa đến khi toàn bộ phạm vi Gate A–D đã được kiểm chứng hoặc có blocker khách quan.**
