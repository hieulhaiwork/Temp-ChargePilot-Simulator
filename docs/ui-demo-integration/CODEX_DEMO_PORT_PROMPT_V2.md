# PROMPT GỬI CODEX — Port ChargePilot Demo 3D lên Develop V4 — V2 (branch-based)

Bạn là Codex Implementation Engineer/Research Engineer của ChargePilot (SC-16, T019). Hãy **thực hiện port và kiểm thử code**, không chỉ đề xuất kiến trúc.

## 1. Context bắt buộc

Tôi (người dùng, Tech Lead dự án phối hợp với independent reviewer) đã tạo branch triển khai mới từ `origin/develop` của repository chính `AI20K-Build-Phase-Cohort-5/P-019`, sau khi branch develop-fix-bug-ai đã merge Hotfix AI-1 V4. Working directory bắt buộc: `~/Projects/P-019` (repo hiện tại, không worktree mới), branch `feature/demo-3d-integration` (tên thực phải verify). Source mirror **không** phải target.

Tại root P-019 có thư mục `demo-integration/`, chứa 20 file whitelist xuất từ source demo đúng SHA **1430b71a010e3304e276c2ca8d8a2032fa2723f2**, `SOURCE_COMMIT.txt`, `BASE_COMMIT.txt` và:
- `demo-integration/DEMO_PORT_PLAN_V2.md` — **đọc toàn bộ, là task specification**.
- `demo-integration/docs/demo-3d-implementation-plan_v3.md` — plan gốc, §A.3 chốt 5 Gate.
- `demo-integration/DEMO_REFERENCE_MANIFEST.txt` — danh sách source chính xác.
- `demo-integration/DEMO_3D_ACCEPTANCE_REVIEW.md` và `AI1_HOTFIX_V4_ACCEPTANCE_REVIEW.md` nếu có — bằng chứng/giới hạn của review độc lập.

Lưu ý: snapshot demo có nền code cũ hơn AI-1 V4, thiếu nhiều regression tests, negotiation fix, safety/approval guard và thay đổi ChatPanel. Review chỉ kiểm source + artifact, chưa chứng minh full runtime/CI pass. **Không merge, cherry-pick, checkout file hoặc rsync toàn bộ snapshot.** Reference demo-integration/ read-only, local ignored; không execute code tại đó, không commit/force-add nó. Working directory là root P-019; sửa code tại frontend/, src/, tests/ thật, không sửa bản tham khảo. Dùng **develop hiện tại là nguồn sự thật**. UI reference là tài liệu cho layout/engine, không là nguồn sự thật cho logic hệ thống.

## 2. Nhiệm vụ và ràng buộc được duyệt

Port 3D engine (Three.js, single renderer setScissor, shared assets, camera, waypoint, labels, graphics, reset/dispose), trang /demo, Resident → Operator → Battle, real trace backend, KPI và các adapter vào target hiện hành. Tuân thủ đầy đủ G0–G5 trong plan. Chạy phần độc lập ngay cả khi live/hardware chưa khả dụng, ghi blocker rõ.

- **Topology:** baseline V3 là 4 cổng ADR-010 (106 kW), nhưng báo cáo tiến độ mới nhất của người dùng ghi đã thống nhất 3 AC + 6 DC = 9 cổng. G0 đối chiếu quyết định thực tế với code/config, chốt profile trước mapping/trace; không tự hạ 9 về 4 hay mặc định 260 kW nếu chưa có config/giới hạn nguồn xác nhận. Nếu canonical còn 4, 9 cổng chỉ dùng profile demo biệt lập đã được chốt; không sửa canonical config. Nếu thiếu thông số, báo blocker topology và tiếp tục phần độc lập. Các gate theo profile đã xác nhận. Battle B0 vs M3a theo plan, dynamic labels từ registry; không hardcode M3b hoặc đổi policy tùy tiện.
- **Data:** trace observer optional/read-only trên scenario runner hiện tại; chỉ patch additive nếu thiếu hook. Snapshot thật trước minute step và final frame (1.441/24h), actual StationEvent, SessionOutcome/KPI. Backend tariff/cumulative cost đúng nguồn, timezone trạm, no JS simulator, no heuristic WHY. Validate seed/scenario/workload/config/tariff/time/incident parity; ghi provenance SHA/base + dirty fingerprint nếu có. Generate gzip mới từ target, không ship trace S9 cũ.
- **Replay:** pre-baked/offline khác recomputed replay từ isolated backend khác live station REST/WS. Source badge luôn nhìn thấy. Trigger on-demand có strict incidents, typed API, Operator auth, giới hạn concurrency/input, không ghi live runtime/store; giữ last good bundle khi lỗi; no fake fallback. Scenario state bất biến chứa hero, urgent, incidents, seed/revision; rerun không mất hero/incident, stable IDs, không fake lịch sử. Presentation auto speed + pause key events, sprint 3–5 phút; KPI trade-offs thật.
- **AI:** Hero Nguyễn Minh Anh VF8 52%→85% trước 06:30. Nhúng ChatPanel **của target**, dùng AI-1 V4 booking/HITL và AI-4 WHY/WHAT-IF/HOW-TO thật. Copy đúng booking do resident chọn vào simulator riêng, preserve source reference/semantics; không claim đó là live booking. Operator JWT riêng trong RAM, role-scoped API client/WS, không global setSession/sessionStorage overwrite, không NEXT_PUBLIC credentials. Khi ChatPanel cần adaptation, tối thiểu dependency injection + tests, default resident/operator flow bất biến. Không để AI-4 trả lời như biết replay nếu nó chỉ đọc live station.
- **Safety:** không sửa `.github`, CI/config/migrations/deploy, canonical Simulator/kernel/Optimizer/Guard, AI-1/V4/AI-4 core, llm_chat, copilot jobs, existing regression tests; không hạ mức auth/guard/HITL, không xóa tests hay sửa KPI để làm đẹp. Không copy package-lock/OpenAPI/generated schema từ reference. Install thêm only compatible three/@types/three; regenerate lock, OpenAPI/TS schema từ target. Không gửi secret, dùng DB/backend demo biệt lập, không chạm production.

## 3. Trình tự thực thi

1. **G0 Baseline lock**, trước mọi edit: đọc repository AGENTS.md, CLAUDE.md, HANDOFF/PROJECT_STATE current theo routing; kiểm tra git status/branch/remotes/repository root/BASE SHA, so sánh BASE_COMMIT.txt với HEAD/lịch sử; xác nhận `.github`, V4 parser/test content, current API/runner/ChatPanel/registry, source manifest. Không đòi SHA mirror là ancestor. Baseline focused V4 + what-if + chat regressions và environment. Nếu repository root/branch sai hoặc working tree dirty không rõ, V4 không có, CI files mất hoặc baseline core regression chưa giải thích thì dừng phần tích hợp và báo blocker. Không tự sửa ngoài scope.
2. **G1** port đồ họa/contract + active bays theo profile G0, test mapping / scene / reset / lifecycle, package changes tối thiểu; **G2** backend collector/optional observer, KPI/trace/parity, export 2 traces mới; **G3** replay/Battle/Presentation/isolated battle API, continuity, validation, error handling.
3. **G4** Resident persona + selected real booking + actual ChatPanel; verify V4 regression; **G5** role auth isolation, true live adapter REST/WS on demo station, Operator ChatPanel, effects, full E2E. Nếu live/hardware không thể thực thi, không claim PASS; giữ P0 replay usable, không đụng core để ép chạy.
4. Sau mỗi gate cập nhật `docs/handoff/DEMO_PORT_PROGRESS.md` (hoặc file mới theo governance target, không ghi đè HANDOFF); ghi BASE/source SHA, trạng thái từng gate, thay đổi từng file, commands/test counts, log summaries, blockers, next step. Chủ động tiếp tục các gate in-scope; không dừng chỉ vì hết phase hoặc chỉ trả proposal. Khi có thay đổi scope lớn, safety/architecture conflict hoặc cần credentials, báo tôi để quyết định. 
5. Chạy focused tests và full `make check-all` / `make web-check` theo Makefile thực tế, bao gồm observer, API/auth, demo unit/FE, AI-1 G2/G3, AI-4, what-if cancellation, chat-resume, full backend/frontend; regenerate `make openapi` + `npm run gen:api` nếu đổi API, check schema additive. Ruff check/format --check. Không disable tests, không sửa timeout vô căn cứ. Đo G1 9/9 checkpoint/reset≥10/FPS Intel UHD 620 nếu có máy, G2 parity 100%, G3 thời lượng pitch, G4 booking survival, G5 role isolation.
6. Diff audit theo §5.3 của plan, gồm untracked files. Verify protected dirs no diff, no removed tests, no demo-integration tracked/secret (git ls-files -- demo-integration/ phải rỗng), V4 giữ nguyên. Nếu cần patch chung, giải thích từng hunk, test legacy. Runbook local offline và backend demo isolate. Tách kết quả VERIFIED / NOT_RUN / BLOCKED.

## 4. Quyền và output

Bạn được sửa và tạo code/tests/docs **trên feature branch hiện tại trong root P-019** theo scope plan, cài dependencies tương thích trong env riêng, chạy local tests và local demo. Không chuyển branch/checkout develop khi triển khai, không chạm worktree khác; **không tự git reset/clean/stash/checkout file, rebase, merge, commit, push, PR, sửa CI, deploy**, không overwrite user changes. Không chuyển reference thành file sản phẩm. Tôi sẽ tự quyết định Git actions sau independent review.

Khi hoàn thành, hãy báo bằng tiếng Việt:
- BASE SHA / source SHA / branch; file list + lý do patch shared.
- Bảng G0–G5 PASS/PARTIAL/BLOCKED/NOT_RUN; kết quả test chính xác và evidence, benchmark/KPI B0 vs M3a, trace provenance, known limitations.
- Cách chạy offline /demo và full isolated demo, hướng test từng bước.
- Diff audit V4 + protected files, hồ sơ nghiệm thu và checklist còn mở.
- Verdict `READY_FOR_INDEPENDENT_REVIEW` nếu đủ gates và local CI; nếu thiếu live/hardware/CI thì `PARTIAL / READY_FOR_LOCAL_DEMO_ONLY` kèm blocker; không tự nhận đã merge accepted.

**Bắt đầu bằng G0 ngay bây giờ. Đọc plan và reference trước, sau đó implement tuần tự trên chính branch hiện tại của P-019 (không làm việc bên trong demo-integration/).**
