# ChargePilot P-019 — Nghiệm thu độc lập UI integration Fix 3 (Gemini)

**Ngày:** 02/12/2026 (UTC+7). **Candidate:** [c5db3d2999cc764a10ac62de17cd197c6bcaca33](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/commit/c5db3d2999cc764a10ac62de17cd197c6bcaca33). Target: branch `demo-3d-integration` của P-019, BASE `4d57836933626d812ace5598215519022751f953`.

**Verdict: RETAIN FIX3 / PARTIAL — GO offline demo; NO-GO merge hoàn toàn cho đến khi đóng hai lỗi stale Live và chạy các gate còn lại.** Không rewrite UI, backend hoặc thuật toán. F2 PASS độc lập; F3 có bằng chứng báo cáo tốt; F1 phần lớn đúng nhưng còn hai nhánh xử lý stale sai. WebGL/FPS và provider LLM thật chưa được nghiệm thu.

## 1. Scope và định hướng

- So sánh trực tiếp mirror `71527bf...c5db3d2`: đúng 9 file thay đổi, 3 file production frontend (Live adapter, DemoWorkspace, Replay adapter), 3 frontend tests, 1 backend E2E test, 2 docs. Không đổi Python production, schema, gzip hoặc engine 3D ở lượt cuối.
- So với V4 mirror `69dcb1d...c5db3d2`: 56 file; protected regions config, optimizer, guard, simulator, copilot, llm_chat, prompts và migrations không diff. Bốn file .github có chủ ý vắng ở mirror. Đây KHÔNG phải xác nhận .github trên branch target: kiểm thật tại target trước push/PR. Không merge từ mirror. test_what_if.py khác V4 mirror do cập nhật PR31 đã thuộc BASE (theo G0 và review trước).
- Giữ nguyên kiến trúc engine port từ demo-3d-test; S9 replay thuần đọc trace từ Python runner thật, 3 AC + 6 DC, 260 kW, không thay canonical LIVE 4 cổng / 106 kW. Resident, Operator, HITL, clone booking/consent và AI-4 trên trạm LIVE biệt lập. Không fake SOC/KPI. Core optimizer/guard/sim/AI-1 V4/AI-4 không bị sửa bởi Fix3.

## 2. Các mục đã đạt

| Gate | Kết luận reviewer |
|---|---|
| F1 initial REST, delayed WS, invalid topology, reconnect, role transition | PASS phần lớn: tách hiển thị/quyền thao tác, commit sau mapping, 4 nút + handler gated, generation/attempt, cleanup. |
| F1 stale sau ready | FAIL (mục 3). |
| F2 replay validator | PASS độc lập: cả hai gzip thật (5.764 frames), 8 mutation cũ, 6 F2 mutations, base SHA hợp lệ nhưng không đồng nhất đều reject. Synthetic hard violation có evidence và KPI nonzero hợp lệ được accept, KPI zero mâu thuẫn và unknown kinds reject. |
| F3 E2E, test scope, docs | PASS về nội dung code và checkpoint: demo capability/login/incidents, 403/422/202, WS event, clone, isolated runtime/DB, WHY grounding, request-driven runbook. |
| Automated full regression | PASS **theo báo cáo Gemini**; chưa chạy lại full suite độc lập ở reviewer. |
| Browser WebGL / UHD620 / LLM provider thật | NOT_RUN. |

Trace gzip bytes được đối chiếu Git blob SHA với candidate, SHA-256 khớp báo cáo:
- `hybrid_evening.battle.json.gz`: f0a7848043404b70d4f2220de069d4e780e439727b66e3fd5687e99f4e22cbdd
- `hybrid_power_drop.battle.json.gz`: 1472ed629f169e9df96afa5fad60b34404120377b5b80d5150c8aa5a434bc607

| S9 | B0 cost | M3a cost | B0 on-time | M3a on-time |
|---|---:|---:|---:|---:|
| Evening | 1.018.933 đ | 955.040 đ (-6,27%) | 62,50% | 62,50% |
| Power drop | 993.037 đ | 953.803 đ (-3,95%) | 62,50% | 56,25% |

Hai run có 0 sampled power limit violations + 0 applied constraint violations; không suy rộng mọi workload đều zero. Hero 52% → 57,975941% ở phút 1109, mục tiêu 85% chưa đạt. Không diễn giải tiết kiệm chi phí như cải thiện đồng thời mọi KPI.

Bằng chứng độc lập: Node 24 chạy validator + sceneLayout thực, stub static geometry/import boundary không chạy WebGL; Python đối chiếu frame/KPI/provenance/cost; adapter thực + ReconnectingSocket thực với mocked REST/auth và FakeSocket. Không phải lần chạy lại Vitest toàn bộ, Python backend, GPU hoặc provider thật.

## 3. Residual F1 — đúng hai lỗi cần sửa

Source: [liveAdapter.ts L237–251, L286–311](https://github.com/hieulhaiwork/Temp-ChargePilot-Simulator/blob/c5db3d2999cc764a10ac62de17cd197c6bcaca33/frontend/src/lib/demo/liveAdapter.ts#L237-L311).

**R1 — stale WS đến sau khi sẵn sàng:** nhánh dòng 245 `if (this.isStaleOverview(msg.payload)) return;` chỉ bỏ bản tin, KHÔNG hạ actionReady. Regression test Gemini chỉ gửi stale trước khi fresh (dòng 432–441). Reviewer chạy chuỗi REST v7 (106 kW) → WS v8 (88 kW) → WS v6 cũ (55 kW). Thực tế: actionReady=true, label LIVE, giữ 88 kW, readiness history [false,true]; không khóa thao tác theo contract F1. Hạ ready và giữ last valid display qua helper có sẵn. Không sửa WS client shared.

**R2 — REST rollback khi overview không thay đổi trong chính request:** dòng 309 `this.overview !== previous && this.isStaleOverview(station)`. Sau WS v8, REST mới bắt đầu trả v7; vì previous === this.overview, điều kiện sai và overview bị lùi 8→7, 88→106 kW trong khi ready vẫn true (tái hiện độc lập). Luôn so sánh độ mới với overview hiện tại trước khi commit, không phụ thuộc identity trong request. Giữ booking/events merge, generation, sequence và abort logic.

Bản vá đã chạy đỏ/xanh trên bản sao kiểm chứng, không sửa repo:

```ts
// onMessage, station_snapshot:
if (this.isStaleOverview(msg.payload)) {
  this.handleInvalidWsSnapshot("Snapshot LIVE từ WebSocket đã cũ.");
  return;
}

// refreshRest: bỏ const previous = this.overview;
const keepExisting = this.isStaleOverview(station);
const candidate = keepExisting && this.overview ? this.overview : station;
```

Sau patch: ready=false, label reconnecting, snapshot v8/88 kW vẫn giữ sau WS cũ và REST v7; WS hợp lệ phục hồi ready; invalid topology/close vẫn hạ ready. Snapshot cùng timestamp và schedule_version có thể hợp lệ với request-driven station, không bắt buộc tăng tuyệt đối nếu backend xác nhận snapshot trên kết nối mới. Không tự reconnect cưỡng bức khi có stale message nếu chưa cần.

## 4. Prompt final micro-fix (giao một agent duy nhất)

> Tiếp tục branch demo-3d-integration, BASE 4d57836933626d812ace5598215519022751f953, candidate mirror c5db3d2. Chỉ đóng R1/R2 trong §3 báo cáo. Tái hiện test đỏ với WS fresh rồi stale khi actionReady=true (cả timestamp cũ và cùng timestamp/version thấp hơn), REST bắt đầu sau fresh WS nhưng trả overview cũ, UI 4 nút disabled/0 POST sau stale và recover khi fresh WS. Áp patch nhỏ đã kiểm chứng; giữ last valid snapshot và không bật ready từ REST. Không sửa shared WS/auth/AI core, schema, trace, CI/legacy tests. Chạy focused demo-live-adapter + demo-page-ui rồi make web-check; chạy git diff --check, protected diff vs BASE, báo counts thực và cập nhật checkpoint. Không regenerate gzip hay rerun Python full độc lập chỉ vì patch frontend; CI trên PR thực vẫn phải chạy toàn bộ. Không commit/push/reset/merge tự động. Không đọc lại toàn bộ codebase hoặc làm feature mới.

## 5. Tech Lead: bước cuối

1. Sau micro-fix, chạy `make web-check`, đảm bảo targeted test PASS.
2. Chạy replay offline theo `docs/handoff/DEMO_INTEGRATION_TEST_RUNBOOK.md`: Node 22, `cd frontend && npm ci && npm run dev -- --hostname 127.0.0.1 --port 3001`. Mở /demo khi backend chưa chạy. Chạy hai scenario, Single/Battle, pick/resize, presentation, 10 reset, console sạch. FPS mục tiêu ≥30 Battle, ≥45 Single trên Intel UHD 620. Có thể demo offline ngay trước khi fix LIVE; không thao tác Live chưa đạt gate.
3. Khởi động backend SQLite cô lập đúng khối lệnh runbook (demo flag, loopback 8001, JWT riêng, seed user riêng, provider mock cho wiring; CONTROL_LOOP_ENABLED=false là request-driven). Frontend dùng đúng REST/WS loopback cùng cổng backend. Thử AI-1 booking + HITL → clone S9 → Operator apply, urgent/fault; Live canonical 106 kW → 40 kW/restore, fault/restore DC-01-2, rớt WS và đổi Resident. Sau đó dùng provider thật/key local, không commit secrets, test AI-1 V4 và AI-4 WHY/WHAT-IF/HOW-TO. Phân biệt thị giác/render với build success.
4. Trên target (KHÔNG mirror): `git fetch origin`; audit `git diff --exit-code 4d57836933626d812ace5598215519022751f953 -- .github config src/optimizer src/guard src/simulator src/services/copilot src/llm_chat prompts migrations`; `git diff --check`; `git status --short`; kiểm `.github` còn nguyên và `demo-integration/` không staged/tracked; kiểm untracked/secrets. Sau khi đã commit dùng `git diff --check BASE HEAD` với BASE thực; mở PR target → develop và đợi CI đầy đủ xanh. Không force-push/merge mirror.

Kết quả Gemini ghi trong DEMO_PORT_PROGRESS.md: web-check 25 files/101 tests, 18 routes build; full Python 1.281 passed/8 skipped; focused demo 18; AI-1/AI-4/WHAT-IF/flows 245; simulator 180 (đã nằm trong full, không cộng trùng); Ruff/OpenAPI/docs/eval 55, isolated HTTP smoke, cross-stack real replay PASS. Không claim đây là phép đo reviewer trực tiếp. Nếu hai lỗi F1 đã fix, CI xanh và manual browser/live LLM pass, có thể chốt nghiệm thu; nếu thiếu GPU/LLM thì nghiệm thu có điều kiện, ghi rõ NOT_RUN.
