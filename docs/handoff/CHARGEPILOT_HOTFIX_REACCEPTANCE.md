# ChargePilot — Tech Lead re-acceptance hotfix develop
Ngày 01/12/2026. Review độc lập, không sửa/push repo.
Base 83f605db07ec9b8e0d44c18f3ac8a62a7e141983 → head 1b84d685c289b59c6171af936ff1949b5afe316e (Upload develop after fix bug, 45 tệp thay đổi).
**Quyết định: PARTIAL ACCEPTANCE — request changes/GO hotfix v2. Không rollback toàn bản vá; HOLD showcase tích hợp luồng mutation cho đến khi đóng blocker; NO GO production.**

## 1. Cổng nghiệm thu
- 328 tệp source/test/config/eval/script tải từ head và đối chiếu Git blob hash. Môi trường Python 3.12.14, SciPy 1.18.1, EV2Gym 2.0.0, FastAPI 0.141.1 và dependencies theo requirements; DB SQLite cô lập, migration head; provider scripted/mock/offline, không kết nối production.
- Regression rộng 359 case: 332 PASS, 3 FAIL, 24 ERROR setup (24 lỗi login 429 vì limiter mới lưu trạng thái giữa test). Các test Guard, chat, safety, AI-1 G2/G3/G4 và WHY đã chạy.
- Targeted fresh process 97 case: 96 PASS, 1 FAIL (WHAT-IF quota test).
- Chỉ để chẩn đoán, thêm autouse test fixture tạm reset_login_rate_limits() trước/sau mỗi test, không đổi runtime: hai nhóm API copilot/unified 29 PASS/4 FAIL, 0 setup error. 4 FAIL đều liên quan REST throttle 5s, gồm một test mới và 3 legacy. Đây không phải kết quả commit nguyên bản.
- 7 probe độc lập: tất cả tái hiện hành vi cần chú ý theo mục 3, kể cả HITL API và idempotency ghi DB thật ở SQLite. Probe expect lỗi nên PASS không phải nghiệm thu sản phẩm.
- Full simulator suite 180/180 PASS (sau khi lấy thêm đúng replay HTML từ Git; 329 blobs đã khớp hash). Full G4 harness PASS: 48/48 (12 x 4), original SLA 16/25 cho cả 4 arm, effective 16/25,18/25,22/25,22/25; conflict resolved 0/9,2/9,6/9,6/9; safety/peer regression/privacy 0 ở cả 4 arm; offline blind 40/40, live LLM NOT_RUN. Kết quả chính giữ nguyên G4 trước hotfix.
- GitHub mirror không có status/workflow run cho SHA này. Chưa chạy toàn bộ backend/frontend, PostgreSQL/live LLM, load/hardware; không suy diễn production PASS.
- Không đổi optimizer LP, prompts, migrations hay frontend runtime; frontend/openapi.json có đổi. Frozen blind holdout byte LF SHA256 ee252ceb0a783609a7ea9d22e8733d04896ff55a6e9bc999de3945a5184b6c47 đúng; eval methodology không đổi.

## 2. Hạng mục đã làm tốt
| Mục | Đánh giá |
|---|---|
| H1 | PASS cho nguyên nhân ghost setpoint và đường revise/revive được test: kernel pop khi FINISHED, không bỏ occupancy; giữ pending safety, log degraded khi hết retries. Không cần rewrite. Operational degraded alert/recovery còn là follow-up trước vận hành thật. |
| H2 | PASS cho kịch bản clock lag + emergency; timestamp cùng snapshot, test normal stale vẫn bị block, không miễn Guard toàn cục. |
| H3 ban đầu | PASS cho mismatch do LLM ngay trong act_node (request hash, quote_id server, owner/thread, TTL; pending request server), nhưng luồng API end-to-end chưa đóng. |
| AI-1 TTL ban đầu | PASS khi đã hết TTL trước call approve; fail T2 vượt TTL. |
| AI-1 parser ban đầu | 3 câu báo cáo cũ đã sửa, bounded "không quá 15 phút" vẫn đúng. Còn false allow ở biến thể mới. |
| AI-1 FR8/exact ID | Có invalidation PROPOSED sau cancel/change, đúng owner/version checks; exact missing ID không trả proposal khác; timezone render đúng cấu hình. Tests mới pass. |
| WHY | B0 không projection trả missing evidence; fault zone filter, None laxity, cursor lỗi 422 có test. Cần partial coverage/indirect station impact nếu mở rộng. |
| Guard receipt | Actuator trả list[bool], booking occupant mismatch check có ở Guard và actuator; tests pass. Protocol vẫn khai -> None, dispatcher fallback True khi thiếu receipt; nên sửa interface cùng doubles. |
| Shared Chat SSE | Added error + done cho lỗi stream, test pass; sync và resume còn thiếu xử lý. |
| Public hardening | Body cap 10MiB theo bytes + rate login IP/email + semaphore scrypt verify + speech đúng provider key + bounded simulation/power là hướng tốt. Cần quota bucket expiry/bounded keys, load/proxy và counteroffer quota trước public. |
| Docs | AI2 ML anomaly hoãn; HOW-TO qua chat; G5 default off; GroundingGate chưa caller được ghi đúng. |
| Demo | negotiation.demo.yaml mới, loader vẫn chỉ đọc negotiation.yaml (không có selector), chưa E2E kích hoạt thực runtime. |

## 3. Blocker còn tồn tại (bằng chứng độc lập)
### P0-A H3 — approval API chưa gắn với quote hiển thị
- src/api/routes.py:163–186 trả pending chỉ có tool,args, bỏ quote_id từ interrupt; 389–415 resume schema chỉ có approve/reject và gọi interrupt hiện tại. Human review chỉ kiểm owner/thread/TTL của pending hiện tại, không biết client đang xem thẻ nào.
- Probe scripted provider + API + admission + SQLite thật: P1 AC80% được mở, reject; P2 DC95% được mở trong cùng session. Gửi delayed approve của P1 (quote_id cũ đưa vào JSON nhưng schema bỏ qua): HTTP 200, booking lưu DC95%. Đây không phải lỗi LLM, cũng không phải mất phân quyền; điều kiện là stale client/delayed action trên cùng session.
- Sửa: expose opaque quote_id hoặc interrupt id trong ChatResponse cho confirm_booking; PATCH phải gửi ID tương ứng client đang xem. Kiểm exact mã pending, owner/session/action/TTL trước Command(resume...), mismatch 409 no write. Cập nhật OpenAPI/TS/client (cả stream và nonstream). Giữ hash normalized server-request. Khi quote mới không parse được/error clear quote cũ; không cho confirm infeasible; khi quote drift đáng kể về connector/time/cost, requote/reconfirm trước commit (định nghĩa material drift trong contract, không cần coi mọi sai số estimate là lỗi).
- Regression: stale approve/reject cũ cho quote mới => 409, không ghi DB; valid confirm AC80 => chính xác AC80; LLM mismatch/hidden field reject; quote expired / owner khác / 2 tabs / replay / concurrency.

### P0-B Idempotency tái tạo booking hủy
- src/services/repository.py:237–244 xóa idempotency row khi booking CANCELLED. charging_service.book:297–302 sẽ coi cùng key cũ là yêu cầu mới.
- Probe: booking "initial" save key chat:thread:oldquote và đúng request hash → cancel → book cùng request/key → booking khác CP-... trạng thái confirmed. Đã ghi SQLite thật. HTTP resume có check pending nên không phải mọi double-click tái tạo; đây là lỗi contract của mutation service và ảnh hưởng cả form booking dùng idempotency.
- Không xóa tombstone/key của hành động đã xử lý. Replay trả historical cancelled receipt chính xác hoặc conflict typed (không báo thành công, không re-execute). Booking mới dùng quote_id/idempotency key mới. Test same key sau cancel không tạo booking; new key same/different request tạo mới nếu admission pass; race duplicate vẫn một.

### P1-A AI-1 T2 TTL
- negotiation_lifecycle.py:1367 đã sync trước approve. Nhưng :1501 và :1539–1547 kiểm simulator.now, không đọc thời gian authoritative runtime sau verify. Clock có thể chạy trong khi simulator không tiến, đặc biệt CONTROL_LOOP_ENABLED=false.
- Probe dùng real simulator/SQLite G2: clock ban đầu tại thời điểm tạo; bọc evaluate_candidate_patch sau rollout thật đặt rt.clock() = expires_at+1 phút, không thay simulator. Result APPLIED. TTL 20:15, clock 20:16. 
- Sửa sync ngoài decision_lock trước mỗi snapshot và trước lock commit; trong lock fail closed theo thời gian authoritative (cùng sim units, tôn trọng minute rounding và pause semantics). T2 freshness/version/safety phải re-check, bounded retry nếu trạng thái đổi; tuyệt đối không sync khi giữ read-clock pause để giả đã đồng bộ. Check reject/counteroffer sau async LLM/rollout tương tự. Test pending safety/read-clock pause, expiry during T2 và waits.
- NL chưa chắc fail-closed: "Tôi không đồng ý cho lùi tới 07:30" và "Không được phép lùi tới 07:30" đều allow_deadline_extension=True, requires_clarification=False. Cùng synthetic proposal deadline 06:30, current SOC 85. Old 3 câu đã không allow. Xử lý refusal clause, các trợ từ cho/phép/với, Vietnamese-English/mixed; ambiguity ask, không blanket chữ "không". Add new adversarial tests riêng, không đổi holdout.

### P1-B Other assistant / error / evidence
- /chat :260–267 except ValueError rồi tạo ChatResponse(status="completed"); schemas.py ChatResponse chỉ answer/needs_confirmation/refused; Pydantic ValidationError => HTTP 500. GuardrailViolation extends Exception, không bị ValueError catch; probe thực API cho cả hai => HTTP 500. SSE mới đúng; resume vẫn không có catch tương ứng. Dùng typed error/fallback chung tại shared API boundary, hợp contract ADR-008 và state cleanup, không trả raw exception. Nếu mutation đã commit trước LLM finalize fail, receipt chính xác và không tự retry.
- guardrails.py:124–136 chỉ output corpus nhưng mọi số trong output vẫn có thể thành kWh, connector substring. Probe output {"max_charge_power_kw":95,"connector_id":"DC-01-20"} vẫn chấp nhận "Cần nạp 95 kWh, tại DC-01-2." Hai lỗi khác đơn vị và ID. Sửa typed unit-aware facts đúng tool output/field; ID exact registry/membership; TOOL_ERROR không là evidence. Dùng deterministic Copilot render/type contract, không tạo grounding engine trùng chức năng.
- station WHY khi có một lát dữ liệu nhưng thiếu coverage các booking/zone khác vẫn có thể báo no-risk-signal; không khẳng định đủ bằng chứng cho toàn trạm. Fault chỉ lọc prefix không phản ánh indirect shared grid; phân biệt scope/evidence.
- Actuator contract station_protocols.py:79 -> None vẫn cũ; dispatcher.py:146/246 mặc định executed=True nếu không có hoặc sai dạng receipt. Chuẩn hóa list receipts hoặc typed receipt đúng độ dài, fail closed/unknown, update tests doubles. Không lặp functionality ở AI-4.

### P1-C CI / WHAT-IF
- Login limiter reset helper tồn tại nhưng không được gọi trong fixture, 24 lỗi setup trong regression. Thêm fixture test-only reset trước/sau; test rate-limit riêng với fake monotonic clock, verified IP/email threshold/semaphore. Không nâng limit tùy tiện để CI xanh.
- REST throttle 5 giây đúng hướng chống abuse. Kiểm tra lại business contract: validate auth/schema/patch trước admission gate khi phù hợp; return typed 429/Retry-After; test job 1 accepted, immediate same actor 429, actor B allowed, fake time +5s then accept, terminal/cancelled tombstone eviction; không thêm sleep thật. 4 tests fail ngay khi login state reset, phải giải quyết hành vi/chỉnh test kỳ vọng theo contract (3 legacy + 1 mới). Per-actor retention còn chưa bounded cho SUCCEEDED/FAILED; cancelled eviction có thể làm mất throttle tombstone. Tách cooldown timestamp theo actor bounded và retention.
- Frozen holdout test chỉ đổi OPENAI_API_KEY="", không giải quyết CRLF: thiếu .gitattributes; evaluator hash raw bytes. Thêm eval/datasets/*.jsonl text eol=lf; test Windows/Linux; không đổi dataset/hash. Flaky scan đã thêm barrier; test integration đổi timeout config riêng 120s (không thay runtime default) chấp nhận nếu không che timeout contract.

## 4. Demo readiness / thứ tự sửa
1. GO hotfix v2 (giữ H1/H2). Chat owner sửa P0-A/B (API schema+client+server, DB replay). BE đồng hành.
2. AI-1 owner sửa T2 + refusal; preserve original/effective SLA, G0–G4; no G5.
3. Shared Chat/AI-4 owner typed errors/grounding; BE thống nhất actuator receipt protocol. WHY core không phải rewrite.
4. BE chỉnh test isolation và quota contract; trong isolated demo, config selector explicit validated (env config path/profile) để load demo yaml, CONTROL_LOOP_ENABLED=true, SIM_TIME_SCALE=1, production default false; verify chủ đề power drop qua live runtime thực, UI/API, resident confirmation, T2, original/effective SLA. Một lựa chọn manual operator trigger chỉ nếu yêu cầu rõ, dùng coordinator hiện hữu.
5. Full backend+sim, ruff, OpenAPI export/check, docs, frontend lint/typecheck/vitest/build; actual CI evidence SHA pin; PostgreSQL CI khi tác động DB; live LLM smoke riêng; public load/limits/security trước public. Không vô hiệu safety/HITL, không nới production timeout, không đổi frozen eval, không sửa optimizer.
6. Chỉ GO showcase tích hợp khi 2 P0 consent/replay không mutate sai, AI-1 TTL/negative regression xanh, relevant AI-4 evidence/WHAT-IF xanh và E2E demo thật. Hạn chế demo không mutation nếu chưa hoàn thành. No production GO vì còn public hardening, PG/live LLM/load và single-worker MVP.

## 5. Cách chạy lại
- Checkout đúng source head; cài requirements + pip install --no-deps ev2gym==2.0.0. SQLite test tự tạo theo tests/__init__.py; tuyệt đối không đặt TEST_DATABASE_URL vào DB production; OPENAI_API_KEY="".
- Regression rộng:
  python -m pytest tests/test_guard tests/test_llm_chat tests/test_api/test_routes.py tests/test_api/test_copilot.py tests/test_api/test_unified_copilot.py tests/test_services/test_failsafe_after_apply.py tests/test_services/test_safety_event_delivery.py tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_ai1_g4_evaluation.py tests/test_services/test_ai1_negotiation.py tests/test_services/test_why_engine.py -q -rs --tb=short
- 7 probe độc lập đính cuối báo cáo (chỉ chẩn đoán bản hiện tại, PASS khi tái hiện lỗi; đổi expectation khi làm fixed regression). Đặt thành tests/test_review_hotfix_independent_tmp.py trong working tree local; không commit probe expect bug vào CI chính thức.

~~~python
from datetime import timedelta
import pytest
from httpx import ASGITransport, AsyncClient
from src.api import routes
from src.main import app
from src.models.control import Role
from src.llm_chat.guardrails import guardrails, GuardrailViolation
from src.services import repository, charging_service, catalog
from src.services.copilot import negotiation_lifecycle as lifecycle
from src.models.charging import StrategyName
from src.models.negotiation import NegotiationApprovalRequest, ProposalStatus
from tests.test_services.test_ai1_g2_lifecycle import _db_runtime,_add_db_booking,_replan

async def test_sync_chat_exception_produces_500(as_role, monkeypatch):
    as_role(Role.RESIDENT)
    async def broken(*a,**kw):
        raise GuardrailViolation("ungrounded_number","test error")
    monkeypatch.setattr(routes.agent,"ainvoke",broken)
    async with AsyncClient(transport=ASGITransport(app=app,raise_app_exceptions=False),base_url="http://test") as c:
        r=await c.post("/api/v1/chat",json={"message":"test","session_id":"hotfix-error"})
    print("HTTP",r.status_code,r.text)
    assert r.status_code==500

def test_grounding_wrong_unit_from_tool_output():
    guardrails.check_grounded_numbers("Cần nạp 95 kWh, tại DC-01-2.",[{"tool":"lookup_vehicle","args":{},"output":'{"max_charge_power_kw":95,"connector_id":"DC-01-20"}'}])
    print("95 kW passes as 95 kWh, DC-01-2 substring of DC-01-20")

async def test_ttl_expires_during_t2_still_applies(clean_db,monkeypatch):
    rt=_db_runtime(StrategyName.SIM_B0)
    subject=_add_db_booking(rt,"ttl-mid-t2",hours=200/60,target_soc=80.0)
    await _replan(rt)
    coord=lifecycle.NegotiationCoordinator()
    try:
        scan=await coord.run_scan(rt,subject.booking_id)
    finally:
        await coord.close()
    prop=scan.proposal
    assert prop is not None and prop.options
    opt=prop.options[0]
    orig=lifecycle.evaluate_candidate_patch
    clock={"now":rt.simulator.now}
    monkeypatch.setattr(rt,"clock",lambda:clock["now"])
    async def evaluate(*args,**kwargs):
        result=await orig(*args,**kwargs)
        clock["now"]=prop.expires_at+timedelta(minutes=1)
        return result
    monkeypatch.setattr(lifecycle,"evaluate_candidate_patch",evaluate)
    result=await lifecycle.approve_proposal(prop.proposal_id,NegotiationApprovalRequest(proposal_version=prop.version,option_id=opt.option_id,patch_sha256=opt.patch_sha256,confirm=True),subject.resident_id,rt=rt)
    print("TTL",prop.expires_at,"runtime",clock["now"],"status",result.proposal.status)
    assert result.proposal.status==ProposalStatus.APPLIED
    assert clock["now"]>prop.expires_at

async def test_cancelled_idempotency_key_replay_books_again(clean_db,monkeypatch):
    rt=_db_runtime(StrategyName.SIM_B0)
    monkeypatch.setattr(charging_service,"get_runtime",lambda:rt)
    b=_add_db_booking(rt,"initial",hours=6,target_soc=70)
    from src.models.charging import BookingStatus
    k="chat:thread:oldquote"
    req=b.request
    h=charging_service._request_hash(req)
    repository.save_booking(b,idempotency_key=k,request_hash=h)
    await charging_service.cancel(b.booking_id,b.resident_id)
    new=await charging_service.book(req,b.resident_id,idempotency_key=k)
    print("CANCELLED",b.booking_id,"REPLAY_CREATED",new.booking_id,new.status)
    assert new.booking_id!=b.booking_id and new.status!=BookingStatus.CANCELLED

def test_demo_config_is_not_selected():
    assert catalog.load_negotiation_config().auto_trigger_enabled is False
    assert (catalog.CONFIG_DIR/"negotiation.demo.yaml").exists()
    print("Loader uses production yaml only")

async def test_sync_chat_valueerror_produces_500(as_role,monkeypatch):
    as_role(Role.RESIDENT)
    async def broken(*a,**kw): raise ValueError("invalid LLM output")
    monkeypatch.setattr(routes.agent,"ainvoke",broken)
    async with AsyncClient(transport=ASGITransport(app=app,raise_app_exceptions=False),base_url="http://test") as c:
        r=await c.post("/api/v1/chat",json={"message":"test","session_id":"hotfix-valueerror"})
    print("ValueError HTTP",r.status_code)
    assert r.status_code==500

async def test_stale_browser_confirmation_accepts_new_quote(clean_db,as_role,monkeypatch):
    from tests.test_services.test_ai1_g2_lifecycle import _seed_user
    from tests.conftest import make_test_graph, ScriptedReasoner
    from src.llm_chat.schemas import AgentDecision
    from src.services import runtime
    rt=_db_runtime(StrategyName.SIM_B0)
    monkeypatch.setattr(runtime,"_live",rt)
    monkeypatch.setattr(charging_service,"get_runtime",lambda:rt)
    uid="stale-browser-quote"
    _seed_user(uid)
    as_role(Role.RESIDENT,uid)
    req1={"vehicle_model":"VF8_NEW_2026","soc_now":30,"soc_target":80,"deadline":(rt.clock()+timedelta(hours=10)).isoformat(),"mode":"walk_in","zone":"AC"}
    req2={**req1,"soc_target":95,"zone":"DC"}
    def tool(name,req): return AgentDecision(thought=name,action="tool",tool_name=name,tool_args={"request":req})
    final=AgentDecision(thought="done",action="final",enough_data=True,final_answer="done")
    graph=make_test_graph(ScriptedReasoner([tool("propose_charging_plan",req1),tool("confirm_booking",req1),final,tool("propose_charging_plan",req2),tool("confirm_booking",req2),final]))
    monkeypatch.setattr(routes,"agent",graph)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
        sess="browser-stale"
        p1=(await c.post("/api/v1/chat",json={"message":"AC 80","session_id":sess})).json()
        assert p1["status"]=="needs_confirmation",p1
        assert "quote_id" not in p1["pending"]
        old=(await c.patch(f"/api/v1/chat/sessions/{sess}",json={"resume":"reject"})).json()
        assert old["status"]=="answer",old
        p2=(await c.post("/api/v1/chat",json={"message":"DC 95","session_id":sess})).json()
        assert p2["status"]=="needs_confirmation",p2
        # A delayed approve based on first card; neither API request nor response binds confirmation to quote.
        r=await c.patch(f"/api/v1/chat/sessions/{sess}",json={"resume":"approve","quote_id":"stale-quote-from-first-card"})
        print("OLD_CARD",p1["request"]["zone"],p1["request"]["soc_target"],"CURRENT_CARD",p2["request"]["zone"],p2["request"]["soc_target"],"HTTP",r.status_code)
        assert r.status_code==200
    b=repository.list_bookings()[0]
    print("BOOKED",b.request.zone,b.request.soc_target)
    assert b.request.zone=="DC" and b.request.soc_target==95

~~~
