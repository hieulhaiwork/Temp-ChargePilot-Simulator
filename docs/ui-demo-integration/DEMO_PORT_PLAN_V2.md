# ChargePilot P-019 — Kế hoạch port UI Demo 3D vào Develop (V2 — branch-based integration)

**Ngày:** 02/12/2026 (UTC+7)  
**Vai trò:** Tech Lead — kế hoạch triển khai cho Codex Implementation Engineer  
**Quyết định:** GO triển khai trên branch feature mới trong repo P-019 hiện tại; chưa duyệt commit, push, PR merge hoặc deploy.  
**Nguồn tham khảo (đóng băng):** [Temp-ChargePilot-Simulator @ 1430b71](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/tree/1430b71a010e3304e276c2ca8d8a2032fa2723f2).  
**Target:** branch mới từ `origin/develop` của `AI20K-Build-Phase-Cohort-5/P-019`, đã merge Hotfix AI-1 V4 theo xác nhận của người dùng. SHA thực tế phải xác nhận tại G0. Working directory: `~/Projects/P-019`; reference: `~/Projects/P-019/demo-integration/`. Không tạo worktree mới.  
**Thay đổi so với V1:** branch thường trong P-019, thư mục reference `demo-integration/`, khóa BASE theo branch; 20 file whitelist không đổi.  
**Tài liệu gốc:** `demo-integration/docs/demo-3d-implementation-plan_v3.md` (phụ lục §A.3 là hợp đồng Gate cuối cùng).  
**Bằng chứng review:** `demo-integration/DEMO_3D_ACCEPTANCE_REVIEW.md` nếu được cung cấp; nội dung cần thiết đã được tóm tắt trong tài liệu này.  
**Tài liệu đồng hành:** `DEMO_REFERENCE_MANIFEST.txt` (whitelist chính xác 20 file nguồn), `CODEX_DEMO_PORT_PROMPT_V2.md` (prompt khởi động thực thi).

## 0. Mục tiêu và quyết định kỹ thuật

### 0.1. Không merge snapshot cũ; port có kiểm soát lên codebase mới

Snapshot demo có giao diện 3D tốt nhưng dựa trên nền cũ hơn Hotfix V4. Diff snapshot so với candidate V4 (`69dcb1d`) có hàng trăm dòng code/test AI-1 và Guard bị mất, kể cả ở negotiation, HITL, copilot jobs và chat-resume. Đây không phải bằng chứng một merge chuẩn của repo team chắc chắn xóa các file; diff nhánh team chưa xác minh được vì repo trả 404. Rủi ro thực sự là overwrite snapshot hoặc dùng các file dùng chung từ source làm nguồn sự thật.

- **develop là source of truth duy nhất** về backend, API/schema, auth, cấu hình, AI-1/AI-4, Guard, Optimizer, Simulator và CI.
- UI cũ là nguồn tham khảo thiết kế hình ảnh và kỹ thuật dựng cảnh, không phải branch cần cherry-pick/merge/rebase.
- Port theo feature slice: tạo module demo mới; chỉ patch bổ sung ở file chung hiện hành khi thật sự bắt buộc; loại bỏ phần hạ cấp.
- Không sửa hotfix V4, không mở rộng NLP ngoài scope, không đổi policy/optimizer để đạt KPI đẹp, không sửa/bỏ test hoặc làm yếu safety gate.

### 0.2. Chốt mặc định để tránh scope creep

| Mục | Mặc định triển khai |
|---|---|
| Topology | Theo profile đã chốt tại G0; baseline V3 là Standard ADR-010: AC-01-1, AC-02-1, DC-01-1, DC-01-2; 106 kW. Đọc config thật và lưu ý quyết định 9 cổng mới bên dưới. |
| Layout | Giữ bối cảnh 3D đẹp của source; các ô nằm ngoài topology được cấu hình là đỗ xe/bối cảnh tĩnh, không phải cổng sạc hoạt động. |
| Battle | B0 vs M3a theo V3. Đọc policy registry, label động; M3b có thể thử nếu registry cho phép nhưng không đổi mặc định khi chưa duyệt. |
| S9 | 9 cổng đã được ghi nhận trong báo cáo tiến độ; 260 kW của source vẫn chỉ là tham khảo. Chốt profile/giới hạn nguồn tại G0; nếu cần profile riêng, không thay station.yaml canonical. |
| Data | Offline replay do Python xuất; on-demand re-simulation từ backend biệt lập; live station là chế độ riêng chỉ khi có REST/WS thật. |
| Persona | Nguyễn Minh Anh, VF8, SOC 52% → 85%, deadline 06:30, thời gian trong kịch bản rõ ràng. Chọn giờ bắt đầu/arrival hợp lệ để có thể quan sát đủ trước deadline; bảo toàn SOC/deadline, không tạo lời hứa nếu không khả thi. |
| AI | Nhúng ChatPanel thật từ develop; sử dụng booking/HITL AI-1, WHY/WHAT-IF/HOW-TO AI-4 hiện hữu; không thêm LLM hoặc agent giả. |
| Deploy | Local demo, backend/database demo biệt lập. Không deploy hoặc kết nối môi trường production. |

Các mặc định trên là **baseline kỹ thuật V1/V3**, không phải lý do để ghi đè quyết định mới của nhóm. **Lưu ý G0:** báo cáo tiến độ mới nhất của người dùng ghi nhóm đã thống nhất 3 trụ AC (3 vòi) + 3 trụ DC (6 vòi), tức 9 cổng. Codex phải đối chiếu ADR/config/scenario/policy hiện tại của develop và xác nhận topology demo thực tế, không tự hạ 9 về 4 hoặc giả định trần 260 kW chỉ vì source S9 dùng mức đó. Nếu cấu hình 9 cổng đã được chốt đầy đủ, dùng cấu hình đó cho demo và điều chỉnh mapping/expected số cổng ở các Gate theo bằng chứng; nếu canonical develop còn 4 cổng, chỉ dùng profile 9 cổng biệt lập khi thông số được owner chốt, không sửa canonical station.yaml. Khi thiếu giới hạn nguồn/cabinet hoặc mâu thuẫn tài liệu, báo rõ tại G0 trước khi chốt mapping/trace, tiếp tục các phần độc lập. Các tiêu chí 4/106 dưới đây áp dụng khi chạy profile Standard V3; tiêu chí cho profile 9 cổng dựa vào config đã xác nhận. M3a mặc định theo V3, không tự chuyển M3b. Bản V2 chỉ cập nhật quy trình branch/reference và ghi nhận điểm cần reconcile này; không tự duyệt thay đổi core.

### 0.3. Giá trị cần đạt

Một người trình diễn phải có thể đi theo câu chuyện 3–5 phút:

1. **Resident**: giới thiệu Hero Persona, đặt lịch/hỏi AI thật, xử lý yêu cầu và phê duyệt nếu có, xem trạng thái xe; có fallback offline mang nhãn sample/replay.
2. **Operator**: nhìn các cổng theo profile đã xác nhận, queue, SOC, tải lưới/giới hạn, sự kiện; giải thích/what-if/how-to qua Copilot thật (không khẳng định Copilot biết scenario replay khi nó chỉ đọc live station).
3. **Battle**: cùng workload, seed, cấu hình, biểu giá, khoảng thời gian, sự cố; B0 vs ChargePilot; KPI MT1–MT6, kết luận trade-off thật, không che KPI bất lợi; reset sạch.

## 1. Chuẩn bị branch và reference pack

### 1.1. Tạo branch trong chính repository P-019

Lệnh do người dùng chạy trên WSL, từ repo gốc `~/Projects/P-019`. Không tạo worktree mới, không clone repo chính lần nữa, không đổi remote.

```bash
cd ~/Projects/P-019
git remote -v
git status --short --untracked-files=all
git branch --show-current
git worktree list

git fetch origin develop
git log origin/develop --first-parent --oneline -15
```

Chỉ tiếp tục khi working tree sạch và không có công việc chưa commit của người dùng/agent khác. Tạo branch từ remote develop đã cập nhật, không cần pull hay sửa local develop. Dùng --no-track để branch mới không có upstream là origin/develop:

```bash
git switch --no-track -c feature/demo-3d-integration origin/develop

git branch --show-current
git rev-parse HEAD
git rev-parse origin/develop
git status --short --untracked-files=all
git ls-tree -r HEAD -- .github/
```

- Nếu branch đã tồn tại, không dùng `-C`, reset hay xóa branch. Sau khi kiểm tra working tree sạch, có thể `git switch feature/demo-3d-integration` và xác minh base. Nếu đã có commit riêng, ghi rõ lịch sử và không ghi đè BASE_COMMIT cũ.
- Xác nhận merge Hotfix V4 và restore `.github` từ lịch sử nguồn team, kiểm tra parser/test V4 bằng G0. Không dùng SHA commit mirror làm yêu cầu ancestor trong repo team; lịch sử hai repo độc lập.
- Nếu `.github` vẫn thiếu, branch không có V4 hoặc working tree chưa sạch: G0 BLOCKED, không bắt đầu port. Không tự sửa các vấn đề đó bằng source demo.
- Khi làm trên branch cùng working directory, Codex chỉ sửa file tại root P-019 đang checkout feature branch; tuyệt đối không switch sang develop trong lúc triển khai. Không chạy một agent khác hoặc chuyển branch khi có local changes chưa xử lý.

### 1.2. Reference nằm trong P-019/demo-integration/ (không phải repo/worktree thứ hai)

Sau khi tải `DEMO_PORT_PLAN_V2.md`, `CODEX_DEMO_PORT_PROMPT_V2.md`, `DEMO_REFERENCE_MANIFEST.txt`, lưu tại `~/Projects/demo-port-kit/` (hoặc chỉnh KIT thành nơi lưu thực tế trong WSL). Manifest không thay đổi từ V1. Có thể thêm review trước đó vào KIT. Dùng clone riêng **chỉ để đọc source** nếu chưa có clone mirror:

```bash
cd ~/Projects
git clone --no-checkout \
  https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator.git \
  P-019-demo-source
```

Ngay tại branch triển khai, xuất 20 file đúng commit. Lệnh hỗ trợ folder demo-integration đã được mkdir nhưng đang rỗng, không ghi đè folder có tài liệu:

```bash
cd ~/Projects/P-019
(
  set -euo pipefail

  KIT="$HOME/Projects/demo-port-kit"
  SOURCE="$HOME/Projects/P-019-demo-source"
  REF_SHA=1430b71a010e3304e276c2ca8d8a2032fa2723f2
  REF_DIR="$PWD/demo-integration"

  test "$(git branch --show-current)" = feature/demo-3d-integration
  git -C "$SOURCE" cat-file -e "${REF_SHA}^{commit}"
  mapfile -t FILES < "$KIT/DEMO_REFERENCE_MANIFEST.txt"
  test "${#FILES[@]}" -eq 20
  for f in "${FILES[@]}"; do
    git -C "$SOURCE" cat-file -e "$REF_SHA:$f"
  done
  for f in DEMO_PORT_PLAN_V2.md CODEX_DEMO_PORT_PROMPT_V2.md DEMO_REFERENCE_MANIFEST.txt; do
    test -f "$KIT/$f"
  done

  # Không bỏ qua hoặc ghi đè file đã tracked/có dữ liệu.
  test -z "$(git ls-files -- demo-integration/)"
  mkdir -p "$REF_DIR"
  test -z "$(find "$REF_DIR" -mindepth 1 -print -quit)" || {
    echo "demo-integration/ không rỗng; hãy kiểm tra nội dung, không xóa hoặc ghi đè tự động."
    exit 1
  }

  # Local exclude, chỉ áp dụng trên máy hiện tại.
  EXCLUDE="$(git rev-parse --path-format=absolute --git-path info/exclude)"
  mkdir -p "$(dirname "$EXCLUDE")"
  touch "$EXCLUDE"
  grep -Fxq '/demo-integration/' "$EXCLUDE" || printf '\n/demo-integration/\n' >> "$EXCLUDE"

  git -C "$SOURCE" archive --format=tar "$REF_SHA" -- "${FILES[@]}" \
    | tar -xf - -C "$REF_DIR"

  cp "$KIT/DEMO_PORT_PLAN_V2.md" "$KIT/CODEX_DEMO_PORT_PROMPT_V2.md" \
    "$KIT/DEMO_REFERENCE_MANIFEST.txt" "$REF_DIR/"
  printf '%s\n' "$REF_SHA" > "$REF_DIR/SOURCE_COMMIT.txt"
  git rev-parse HEAD > "$REF_DIR/BASE_COMMIT.txt"
  for f in DEMO_3D_ACCEPTANCE_REVIEW.md AI1_HOTFIX_V4_ACCEPTANCE_REVIEW.md; do
    if [ -f "$KIT/$f" ]; then cp "$KIT/$f" "$REF_DIR/"; fi
  done

  git check-ignore "$REF_DIR/DEMO_PORT_PLAN_V2.md"
  git status --short --untracked-files=all
)
```

Nếu clone source đã có, dùng đường dẫn clone đó trong SOURCE, không clone đè. Nếu folder reference đã được chuẩn bị, kiểm tra manifest + SHA và cập nhật chính hai tài liệu V2 có chủ đích, không chạy lại lệnh archive vào folder có dữ liệu. Nếu đã bắt đầu code, giữ BASE_COMMIT gốc; chỉ re-baseline sau khi owner duyệt. Thư mục demo-integration là **read-only đối với Codex**, local ignore không đồng nghĩa Git bảo vệ khỏi `git add -f`; không force add. Rule `/demo-integration/` không sửa .gitignore team, áp dụng cho repo local và các branch/worktree dùng chung Git metadata.

Cấu trúc khi hoàn tất:

```text
P-019/                       # Git branch feature/demo-3d-integration
├── demo-integration/        # reference only, local ignored
│   ├── DEMO_PORT_PLAN_V2.md
│   ├── CODEX_DEMO_PORT_PROMPT_V2.md
│   ├── DEMO_REFERENCE_MANIFEST.txt
│   ├── SOURCE_COMMIT.txt
│   ├── BASE_COMMIT.txt
│   ├── docs/
│   ├── frontend/
│   ├── src/
│   ├── scripts/
│   └── tests/
├── frontend/               # actual target
├── src/                    # actual target
├── tests/
└── docs/
```

Mở Codex tại `~/Projects/P-019`, **không mở terminal/IDE root ở demo-integration/** hay source mirror. Paste nội dung prompt V2. Agent phải xác nhận branch feature và BASE SHA trước khi sửa code. Khi chuyển branch sau khi code xong, folder reference vẫn tồn tại cùng working directory; không nhầm nó là code sản phẩm hoặc BASE mới.

### 1.3. Whitelist file chính xác và mức độ tái sử dụng

| Nhóm / File trong source 1430b71 | Xử lý ở target |
|---|---|
| `frontend/src/components/demo/engine/sharedAssets.ts` | Reuse cao: mesh xe, cảnh quan, vật liệu, shared assets; chỉnh mapping theo topology G0, ownership/disposal. Các tên ADR010 trong source thực tế đang ánh xạ 9 cổng, không tin chỉ vì tên. |
| `frontend/src/components/demo/engine/StationScene3D.ts` | Reuse cao: waypoint, animation, pick, LED/cable, day/night, hero/graphics. Thay contract/IDs; snapshot là nguồn duy nhất; không thêm logic sạc. |
| `frontend/src/components/demo/engine/DualCanvasRenderer.ts` | Reuse cao: single renderer/scissor, CSS2D label, camera, stats, resize/reset/dispose; test lifecycle. |
| `frontend/src/components/demo/DemoSpotlightTour.tsx` | Reuse cao về UI; update tour text theo Standard/source mode. |
| `frontend/src/components/demo/BattleKpiModal.tsx` | Reuse layout; rewrite dữ liệu, provenance, label policy, số frame, trade-off; không hardcode thắng, điện năng bằng nhau hoặc incident counts. |
| `frontend/src/components/demo/DemoAssistantDrawer.tsx` | Reuse layout; rewrite auth, selected booking, state continuity, source labels; nhúng ChatPanel của target. |
| `frontend/src/app/demo/page.tsx` | Reuse UX và flow; refactor thành controller/state thích hợp; không copy logic thay phiên chung, hardcode 9/260/M3b, hoặc trigger reset mất hero. |
| `frontend/src/lib/demo/contract.ts` | Reuse naming trạng thái/KPI; thiết kế topology/trace version theo target. |
| `frontend/src/lib/demo/replayAdapter.ts` | Reuse parser gzip, seek/timeline, persona discovery, presentation; rewrite validation, pricing, event truth, API. |
| `frontend/src/lib/demo/demoAuth.ts` | **Tham khảo lỗi, không copy nguyên**. Viết lại cơ chế auth biệt lập. Không NEXT_PUBLIC password. |
| `frontend/src/components/resident/ChatPanel.tsx` | **Chỉ đối chiếu** vị trí nhúng/props; không thay bản target. |
| `frontend/package.json` | **Chỉ đối chiếu** dependency Three.js. Cài thêm package cần bằng npm tại target; không copy toàn file cũ. |
| `src/services/demo_trace_service.py` | Reuse cấu trúc collector/export/KPI; rewrite config canonical, workload/hero, tariff, auth/state; call runner hiện tại. |
| `src/services/simulation_service.py` | **Chỉ đối chiếu observer + state timing**; patch additive tối thiểu vào file target nếu chưa có hook. Tuyệt đối không thay cả file. |
| `src/api/simulation.py` | **Chỉ đối chiếu endpoint**; dùng API conventions/auth target, thêm demo route riêng hoặc endpoint additive. Không thay handler cũ. |
| `scripts/export_demo_traces.py` | Reuse ý tưởng export gzip, regenerate data từ target theo profile G0, seed, provenance. |
| `tests/test_services/test_trace_observer.py` | Reuse ý tưởng observer isolation, auth và frame cuối. Rewrite tests theo profile target đã xác nhận, không hardcode expected từ snapshot cũ. |
| `frontend/public/demo/traces/hybrid_evening.battle.json.gz` | Chỉ artifact tham chiếu S9 (git c3ca8c8). Không publish làm trace chính. |
| `frontend/public/demo/traces/hybrid_power_drop.battle.json.gz` | Như trên; không sử dụng làm fallback cho một trigger khác. |
| `docs/demo-3d-implementation-plan_v3.md` | Hợp đồng V3 (phụ lục §A.3 ưu tiên); plan port này bổ sung chi tiết. |

**Không xuất / không copy:** `.git`, `.github`, `.agents`, `.claude`, `AGENTS.md`, `CLAUDE.md`, `HANDOFF.md` cũ, `.env*`, credentials, `frontend/package-lock.json` cũ, `frontend/openapi.json` và `frontend/src/lib/api/schema.d.ts` cũ, `frontend/src/test/chat-resume.test.tsx` cũ, cả `src` hoặc `tests`, `config`, toàn bộ AI-1/AI-4/LLM/Guard/Optimizer/forecast, simulator kernel, migrations, workflows, raw logs/datasets. Không kéo CI/config/test cũ theo UI.

## 2. Architecture target (additive, giữ nguyên core)

```text
P-019 develop (V4) ── canonical config / policies / Guard / Agent APIs
    │
    ├── Existing resident + operator web + ChatPanel (default paths giữ nguyên)
    │
    ├── Existing scenario runner
    │     └── optional trace observer (read-only, default None)
    │           └── demo trace service → exporter / isolated replay route
    │
    └── frontend /demo
          ├── DemoWorldSnapshot + validation (backend-owned truth)
          ├── Replay adapter: pre-baked / recomputed replay
          ├── LiveAdapter: riêng, chỉ isolated demo station REST+WS
          ├── Demo scenario controller (seed, hero, incidents, revision)
          ├── role-specific sessions/API clients + reused ChatPanel
          ├── engine (sharedAssets, StationScene3D, DualCanvasRenderer)
          └── UI (resident drawer, Operator/Battle, story, KPI, HUD)
```

Engine nhận snapshot từ adapter, không biết thuật toán scheduling, API token, billing hay booking approval. Sự thay đổi camera/animation không được thay đổi state thật. Khi tìm nguyên nhân WHY, hiển thị evidence thật hoặc mở Copilot trong đúng context; không dùng UI heuristic để gán causal reason.

### 2.1. Hợp đồng dữ liệu

Dùng hợp đồng V3 + schema version rõ ràng:
- Meta: `sourceKind` phân biệt `mock_g1`, `replay` pre-baked, `recomputed_replay` nếu on-demand, `live` khi thật sự stream; sourceLabel luôn nhìn thấy. `scenarioId`, `policyId`, `minuteIndex`, `stationNowIso` theo timezone của trạm; profile/bay IDs/config theo canonical catalog.
- Bay: connectorId thật, sceneBayId, zone, status, occupiedBookingId, actual power/max. Xe có stable bookingId (sim ID), optional authorized sourceBookingId, zone, SOC hiện/target, deadline, actual state, energy/at-risk evidence nếu backend có. Frontend không tự giải bài toán feasibility.
- `plugged_throttled` > 0 kW; `plugged_paused` = 0 kW vẫn occupied; `plugged_finished` = 0 kW vẫn occupied đến khi rời; fault, arrivals, departures, queue theo backend.
- Grid input khác output; dùng giới hạn, công suất và efficiency đúng nguồn hiện tại; không lấy sum setpoint làm công suất thực. Không đổi kernel để animation khớp.
- `DemoEventRecord` từ `StationEvent` thật (ID, type, time, connector/booking, facts). Chỉ diff snapshot để animation, không mô tả lý do optimizer không có evidence.
- `TraceProvenance`: source SHA (nếu working tree có thay đổi, ghi base SHA + fingerprint/dirty rõ ràng; không gắn SHA sạch giả), runId, schema, policy ID/version, seed, scenario/workload/config/tariff fingerprint, experiment fingerprint theo policy, incident planned/applied/skipped, time horizon/step.
- `DemoKpiSummaryV2`: lấy trực tiếp KPI runner và SessionOutcome; MT1–MT6, serviceRate, counts, kWh, cost. Replan latency có thể khác giữa run, không đòi bằng tuyệt đối; không tự tính lại KPI bằng video/JS.

### 2.2. Tính giá và thời gian

Source có normal 2.200 thay vì 2.000 đ/kWh và time-band sáng 09:00–12:00 thay vì 09:30–11:30; Date.getHours() phụ thuộc máy. Không copy. Khi port, đọc lại `config/tariff.yaml` target, không mặc định số cũ.
- Backend gửi tariff band, price, timezone và chi phí tích lũy chính xác bằng cùng accounting path như KPI. Nếu KPI dùng đại lượng không thể khôi phục từ frame rounded, cung cấp trực tiếp series backend hoặc hiển thị chỉ số final chính thức + ghi chưa có cumulative, không tự suy diễn.
- Test cumulative cuối ngày bằng cost KPI theo tolerance do backend định nghĩa và tài liệu hóa, hoặc khi chưa có series thì UI không hiển thị số tính giả. Label biểu giá giả định nếu `verified:false`. Format clock bằng timezone trạm (không timezone OS).

### 2.3. Isolation và scenario continuity

- Battle run tạo runtime/state/store riêng dựa trên runner hiện tại, không gọi mutate live runtime, không ghi vào database trạm, không gọi LLM, không bypass Guard. Operator auth theo backend hiện có. Nếu async/thread, giới hạn concurrency/workload/incident count, tránh click dồn, stale response hoặc task chạy vô hạn; xử lý timeout đúng semantics worker, không tuyên bố cancel nếu worker còn chạy. Tái sử dụng pattern đã có nếu phù hợp, không sửa AI-4 jobs.
- Mỗi lần request sử dụng một scenario spec bất biến: version/revision, profile, scenario, seed, policies, frozen workload, hero, urgent bookings với IDs khác nhau, full incidents đã chọn, horizon. Bật/tắt sự cố giữ hero & các incident khác; inject hero giữ toàn bộ state. Từ chối duplicate ID/invalid input.
- Khi tái tính cả ngày, đó là **recomputed replay**, không phải thay đổi live. Giữ hoặc đưa cursor về phút thích hợp có giải thích rõ; tránh fake history, không giả báo “đã áp dụng lúc này” nếu reload kịch bản. Phân biệt tắt sự cố tương lai với chạy lại lịch sử.
- Nếu backend lỗi, giữ bundle thành công gần nhất và báo lỗi/downgrade minh bạch. Không load trace power drop 98,1 kW tại phút 420 rồi báo trigger 150 kW tại phút tùy chọn. Offline chỉ chọn replay đóng gói đúng kịch bản.
- Live adapter dùng môi trường demo riêng. Demo API chỉ Operator; resident API đọc booking của resident đã auth, để user chọn booking cụ thể đã xác nhận; không lấy phần tử tùy tiện, không âm thầm thay booking thật/model/SOC/deadline, không chuyển PII vào static artifacts. Map booking source -> sim alias rõ ràng, clone có consent phù hợp; nếu không thể map vào horizon thì báo rõ và cho chọn lại, không tự clamp rồi claim đồng bộ.

## 3. Phases thực hiện (qua Gate tuần tự, P0 trước)

### G0 — Baseline lock và inventory (bắt buộc trước khi sửa)
1. Đọc AGENTS.md + CLAUDE.md + HANDOFF.md/PROJECT_STATE hiện hành theo routing, các module instructions; **không đọc governance cũ từ mirror**. Nếu conflict với scope, báo rõ.
2. Kiểm tra Git branch/repository root/remote, `git status --short --untracked-files=all`, `git rev-parse HEAD`, `git log --first-parent --oneline -15`. Verify source SHA & manifest; ghi BASE SHA và nguồn bằng chứng vào report. Nếu dirty/untracked bất ngờ, không xóa hay ghi đè. 
3. Xác nhận Hotfix V4 bằng content và tests (không đòi SHA mirror là ancestor), `.github` có workflows, negotiation config/AI-4 tồn tại. Tìm các đường code hiện tại tương ứng: catalog, runner, models, StationEvent, KPI, auth, ChatPanel, API, what-if jobs; nếu hook có sẵn thì tái sử dụng, không tạo duplicate.
4. Kiểm Python/node/dependencies. Có thể dùng venv riêng (Python dự án, thường 3.12) với `make install`, tránh sửa env shared. FE `npm ci` với lock của target. Chạy baseline focused V4 và booking/what-if/chat/observer có sẵn, lint/build nếu môi trường cho phép. Baseline failure đã tồn tại: ghi log và phân loại, không “fix” ngoài scope hoặc che giấu.
5. Tạo file evidence mới `docs/handoff/DEMO_PORT_PROGRESS.md` (hoặc đường dẫn phù hợp governance target, không overwrite HANDOFF). Ghi source/base SHA, steps/test status, drift/options, file dự kiến.
**Exit:** đúng workspace, V4 + CI files được bảo toàn, G0 baseline có bằng chứng hoặc điều kiện môi trường rõ. Bắt buộc xác nhận topology tại G0 theo lưu ý ở §0.2. V4 vắng hoặc core baseline regression chưa giải thích => block phần tích hợp.

### G1 — Port engine (đồ họa trước, không đụng backend)
- Chuyển reusable engine + UI tour/presets; thêm `three` / `@types/three` tương thích với version target (source dùng dòng 0.187, kiểm tra trước khi pin), regenerate package-lock bằng npm; không upgrade cả Next/React/dep tree. Không thêm react-three-fiber.
- Tạo contract/demo route theo topology đã chốt ở G0. Với Standard V3, render mô hình 9 bay như cảnh quan nếu cần nhưng chỉ 4 connector active; với profile 9 đã xác nhận, chỉ 9 cổng thật được live/pick. Test mapping one-to-one; unknown connector fail/diagnostic, không tự vẽ connector giả.
- Fixture mock nhỏ và nhãn `mock_g1` chỉ trong test/dev spike; không publish làm data mặc định. Snapshot-driven queue/arrival/finished/departure, animation cancellation, shared assets ownership, reset/dispose, one WebGLRenderer + 2 viewport, CSS labels không đè.
- Chạy lint/typecheck/build và unit/component tests; browser smoke nếu có.
**Exit:** 9 checkpoint gốc (port compiles, đúng IDs theo profile, snapshot-only, occupancy, waypoint, FINISHED, dual scene, FPS, reset ≥10). FPS mục tiêu Intel UHD 620: ≥30 FPS Battle và ≥45 FPS single, mục tiêu cao 45/60; đo thực tế laptop, không bịa. Khi chưa có thiết bị thì G1 implementation done/ hardware gate pending, tiếp tục phần độc lập.

### G2 — Trace real Python (khóa source of truth)
- Port code `DemoTraceCollector` trên model hiện tại. Nếu runner chưa hỗ trợ observer, patch keyword-only optional hook `trace_observer=None` tại runner hiện tại, minimal: after arrivals/incidents/replan and before step; frame cuối after last step; on_complete với SessionOutcome thật. Tạo snapshot đủ immutable/deep copy, cả bookings/events/outcomes. Observer không mutate engine hay future frames, khi None không thay hành vi/overhead đáng kể.
- Không bê nguyên `_run` / `run_scenario` từ source. Build runtime theo canonical target, dùng API mở rộng option cần thiết cho extra bookings nếu chưa có; không thay default callers/flow, strict incidents đúng existing contract.
- Emit traces theo profile đã chốt `hybrid_evening` + `hybrid_power_drop` từ runner hiện tại. Mỗi horizon 24h gồm 1.441 frame, monotonic timestamps, final frame thật, per-frame occupancy tương ứng queue/state, events chuẩn. Nếu cần kịch bản riêng cho persona/06:30, tạo scenario demo một cách rõ ràng, không sửa scenario chuẩn, bảo đảm cùng horizon và dữ liệu trace.
- Dùng hero parameter/fixed workload một cách minh bạch; workload frozen trước khi chạy, không chọn seed để đạt kết quả đẹp.
- Test observer on/off: KPI và SessionOutcome deterministic equality trừ timing/runId (và trường thời gian wall-clock), mutation attempts ảnh hưởng không tới runtime, frame 0/final, order events, actual per-minute load/limit và booking mapping; compare traces với snapshot và source values, not merely two JSONs.
- Backend tariff/series và provenance theo §2.1–2.2. Export gzip mới vào `frontend/public/demo/traces/` từ current target; không copy gzip cũ làm output. Gzip size hợp lý, không commit raw logs.
**Exit:** parity 100% trên trạng thái nghiệp vụ quan sát được, KPI đúng, config/giới hạn nguồn đúng profile đã chốt, cả hai trace mở offline, no kernel/optimizer changes, observer test xanh, regression runner baseline xanh.

### G3 — Battle + Presentation + trigger replay
- Validate bundle schema/version, IDs, equal seed/workload/scenario/config/tariff hashes, frame count/timestamps/horizon, policy IDs/version valid, strict incident counts giống và skipped=0. Không yêu cầu experiment fingerprint bằng nhau vì có policy trong fingerprint. Validate cả static lẫn API responses; fail closed trên malformed data.
- B0 vs policy default theo plan; dynamic labels, provenance/KPI from backend. Story, next/previous key event, timeline, single/battle, camera sync, pause/reset. Key events bao gồm arrivals/cao điểm, hero, tariff change, fault/restore, limit. Auto speed + pause at key events, dự tính và đo pitching 3–5 phút (manual pause có lý do).
- Thêm endpoint demo additive (tận dụng patterns trong target) để tạo replay on demand. Operator JWT thật, strict scenario validation; 401/403/422/200, bounded concurrency; test no mutation live station, no booking store write, identical workload. On-demand replays không gọi live incidents. DTO typed, route rõ demo; regenerate OpenAPI + TS schema từ chính backend. 
- Controller giữ seed/hero/urgent/incident revision, last good bundle, cancel/stale protection. Tắt/bật trigger không mất hero; reset có semantics rõ (reset playback ≠ reset scenario); thay seed chỉ khi bấm "Sang ngày mới".
- Test event label đúng, reject bundle sai seed/hash/incident/time, cost display không lệch timezone, API errors giữ state, no false offline fallback. KPI modal hiển thị trade-offs; source S9 cũ M3b tiết kiệm 2,94% nhưng MT1 giảm (51,16 → 48,84) và MT2 tăng. Không dùng artifact đó làm acceptance.
**Exit:** replay offline không login/network backend, battle fair, trigger recomputed replay thật, no regressions, G1–G3 demo chạy được khi chưa có live adapter.

### G4 — Resident Experience (real workflow, V4 bất biến)
- Default Hero Persona theo §0.2, input/booking card, chọn sample/replay clearly labeled (không tuyên bố sample là tài khoản thật). Nối actual login/ChatPanel từ target; tái sử dụng AI-1 negotiation/HITL; không bypass explicit confirmation.
- Bấm chọn booking đã xác nhận của tài khoản hiện tại; hiển thị source ID/time/model/SOC/deadline, mapping bất biến sang demo simulation, người dùng biết đây là bản clone để test, không gửi lệnh trong live app. Handle missing/mismatch/wrong role/cross-midnight/unsupported horizon, reject invalid SOC/zone/model; không tự chỉnh dữ liệu.
- Chuẩn bị Operator login riêng để chạy replay; nếu chưa có token hợp lệ, hiển thị yêu cầu login theo role, không fallback Resident token. Chuyển Resident → Operator → Battle mượt; hero vẫn tồn tại qua fault/restore, urgent có ID riêng.
- Auth: không copy demoAuth cũ hoặc global setSession. Dùng role-specific session provider/client in RAM (G5). Nếu ChatPanel hardwired session chung, ưu tiên scoping dependency injection nhẹ ở boundary (default prop/context tiếp tục chính xác flow cũ); không sửa negotiation/cancel/consent/voice logic. Chỉ patch file chung sau audit, test mặc định/legacy. Nếu không thể cô lập bằng patch nhỏ, block live auth/drawer, có thể link đến màn hình thật/phiên độc lập minh bạch tạm thời; không gọi đó là G4/G5 PASS.
- Test actual booking confirm/AI-1 V4 regression, role switch, copy selected booking và verify data, trigger giữ hero, sample không ghi DB. ChatPanel default behavior/hitl/voice invariants không đổi. Mock LLM test wiring; live LLM smoke với key user cung cấp thì ghi rõ.
**Exit:** resident story có yếu tố AI thật, Không gây regression V4, persona/booking continuity bằng test, role permissions đúng.

### G5 — Live Adapter & polish (không đồng nhất với on-demand trace)
- Nối API station/bookings + operator WS hiện có trong môi trường demo biệt lập, đọc contract OpenAPI thật; không hardcode endpoint không tồn tại. Chỉ live mode mới inject incident vào demo live station theo permission, không dùng production.
- Operator JWT/client/socket trong RAM riêng; resident phiên riêng được scope; no NEXT_PUBLIC credentials, no shared sessionStorage mutation; login/logout/401/403/expiry/WS reconnect/stale role response handling. Không mở route admin public.
- ChatPanel thật với role đúng, reuse AI-4 WHY/WHAT-IF/HOW-TO trên đúng runtime/context. Nếu Copilot chỉ biết live station, ghi rõ nó không giải thích replay khác; để xem replay facts, dùng chính trace/evidence, không thêm LLM giả hoặc sửa AI-4 core. 
- Polish 4 hiệu ứng gốc: plumbob, glowing path, thought bubble dựa facts, cable pulse theo công suất. Không che nhãn source, giữ performance. Có offline fallback chọn replay thông báo rõ.
- E2E browser: replay without backend/network, isolated backend 2 roles, booking/HITL and different role, battle/recomputed triggers, live WS/reconnect, logout, default resident/operator app regression. Measure 9/9 checkpoint + FPS + reset ≥10, log 3–5 phút demo.
**Exit:** live thật và e2e no session conflict; nếu không đủ thời gian hoặc không có thiết bị/key/server, ghi G5 NOT_RUN/PARTIAL cùng exact blocker, không bịa pass. Giữ offline/G3–G4 đủ dùng; không mở scope để chạy theo deadline.

## 4. File boundaries ở branch target

| Quyền | Phạm vi |
|---|---|
| Tạo/sửa demo mới | `frontend/src/app/demo/`, `frontend/src/components/demo/`, `frontend/src/lib/demo/`, `frontend/public/demo/traces/`, demo unit/integration tests, `src/services/demo_trace_service.py`, `scripts/export_demo_traces.py`, demo-only route/DTO nếu cần, docs port/runbook. |
| Patch additive có lý do + tests | `src/services/simulation_service.py` (optional observer/isolated args), `src/api/simulation.py` hoặc route registration (demo route auth), dependency files của FE, generated OpenAPI/schema, current `ChatPanel` hoặc auth boundary (chỉ minimal injection để giữ default behavior; không copy file reference). |
| Strictly protected | `.github/**`, `config/station.yaml`, `config/tariff.yaml`, canonical scenarios + negotiation config, optimizer / Guard / simulator kernel / owner models, AI-1/AI-4 core and prompts, chat backend, copilot jobs, forecast, existing test logic, migrations, CI/Docker/deploy. Không sửa để “cho qua gate”; cần scope decision nếu thật sự không triển khai được bằng additive changes. |

Không thêm stub/fake data vào core, không làm yếu validation/auth, không xóa existing test (bao gồm test ai1_g3 và what-if cancel), không tăng timeout bừa bãi để che race. Không dùng `git checkout source -- ...`, rsync source vào root, merge, rebase, reset, stash, clean, commit, push, sửa CI, deploy. Không chuyển branch, không đụng worktree khác. User sẽ duyệt và thực hiện Git actions sau nghiệm thu.

## 5. Checklist test và bàn giao

### 5.1. Command reference (xác minh Makefile/path hiện tại trước khi chạy)

```bash
# Target root, venv đã activate. Baseline và sau port.
python -m pytest tests/test_services/test_ai1_g3_negotiation_nl.py \
  tests/test_services/test_ai1_g2_lifecycle.py \
  tests/test_services/test_ai1_negotiation.py \
  tests/test_services/test_what_if.py -q

# Demo focused, file do target tạo
python -m pytest tests/test_services/test_trace_observer.py -q
# Thêm demo endpoint/auth/continuity tests do agent xác định.

# Khi thay API, chỉ generate từ target
make openapi
(cd frontend && npm run gen:api)
make openapi-check

# Khi trace service đã được port
python scripts/export_demo_traces.py

# Full CI equivalent
make check-all
make web-check
```

Dùng `python -m ruff check src/ tests/`, `python -m ruff format --check src/ tests/` nếu binary ruff không trong PATH; format chỉ file đã thay, không format toàn repo. Dùng môi trường/Makefile thực tế. Không sửa tests hoặc scripts để làm green; nếu dependency thiếu ghi log và thử cách cài được hỗ trợ. Nếu full test chạy quá thời gian, giữ bằng chứng focused và liệt kê NOT_RUN, không suy diễn. Run focused regressions: booking, AI-1 dual SLA/G3, AI-4 WHY/WHAT-IF/HOW-TO/HITL, cancellation/concurrency, FE chat-resume/auth/voice, simulator invariants, OpenAPI existing paths, new demo. Nếu test path khác tìm test tương ứng (không lờ đi).

### 5.2. Smoke test bàn giao

- Offline FE Node tương thích, `npm ci && npm run dev -- --port 3001`; `http://localhost:3001/demo`; data source badge rõ, không backend dependency.
- Demo isolate backend dùng .env local, DB SQLite/Postgres demo mới, CORS cổng FE, seed tài khoản thử server-side, JWT secret random. `python -m alembic upgrade head`, `uvicorn src.main:app --host 127.0.0.1 --port 8001`; frontend `NEXT_PUBLIC_API_URL=http://localhost:8001 NEXT_PUBLIC_WS_URL=ws://localhost:8001 npm run dev -- --port 3001`. Không đặt mật khẩu/key trong NEXT_PUBLIC. Mock LLM = wiring only; live LLM smoke cần key backend người dùng cung cấp. Không sử dụng hosting/prod DB. 
- Tạo actual runbook có lệnh seed/reset DB không phá dữ liệu, URLs, scenario chọn, expected output và hạn chế; không đưa credentials thật vào Git.
- G1 reset ≥10 cycles, single/battle FPS thực tế, console errors, memory/drawCalls. G2 sample timeline/frame/KPI parity. G3 24h pitch 3–5 phút, strict incidents, both traces. G4 resident booking and role switch, hero survives incident + urgent + reset, confirm AI-1. G5 live socket and session tests, AI-4 context đúng; guard violations xác minh 0 cho kịch bản đã test, không tuyên bố mọi kịch bản đều 0.

### 5.3. Diff audit bắt buộc trước khi báo READY

```bash
BASE="$(cat demo-integration/BASE_COMMIT.txt)"
git status --short --untracked-files=all
git diff --stat "$BASE"
git diff --name-status "$BASE"
git diff --check
git diff --diff-filter=D --name-only "$BASE"
git ls-files --others --exclude-standard
git diff --exit-code "$BASE" -- .github config src/optimizer src/guard \
  src/simulator src/services/copilot src/llm_chat
```

Lệnh cuối dự kiến không có diff ở protected areas. Nếu cần demo config mới, đặt trong demo module/namespace hoặc xin scope rõ; không sửa canonical config. Xác minh `git ls-files -- demo-integration/` không có output. Kiểm tra cả file untracked (diff không hiển thị untracked) để không bỏ sót file mới. Chứng minh không xóa file, giữ .github, base V4 code/tests, no old reference files tracked, no credentials. Kiểm generated schema API diff additive, no previous route regressions. Mọi file chung thay đổi phải có giải thích từng hunk và test tương ứng.

### 5.4. Báo cáo cuối và khả năng nối lại phiên

Sau mỗi Gate cập nhật `docs/handoff/DEMO_PORT_PROGRESS.md` (hoặc file mới theo governance) với:
- BASE SHA + source SHA, branch, repository root, source-reference checks.
- Gate status PASS / PARTIAL / BLOCKED / NOT_RUN; list files và justification; commands + test counts + duration + exact blocker, không bịa PID/log.
- Evidence trace hashes, schema/config, incident counts, provenance, exact KPI B0 vs M3a, diff audit, regression V4/AI-4; video/ảnh test nếu thực sự chạy; no raw logs/credentials.
- Changelog, runbook offline/live, những việc còn lại, checkpoint để một agent khác có thể resume đúng gate.
- Verdict `READY_FOR_INDEPENDENT_REVIEW` chỉ khi các gate yêu cầu được thực thi đủ và CI local xanh; nếu hardware, LLM, G5 hoặc full CI còn thiếu thì `PARTIAL / READY_FOR_LOCAL_DEMO_ONLY` với danh sách gate còn mở. Không tự tuyên bố merge accepted.

Tech Lead sẽ nghiệm thu độc lập diff target và test evidence; người dùng quyết định commit/PR merge. Khi cập nhật remote develop sau thời gian port, do owner kiểm tra base drift và thực hiện merge/rebase có kiểm soát riêng (không tự làm). Sau đó chạy lại regression/CI.
