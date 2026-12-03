# ChargePilot — Frontend (Interactive Showcase · Next.js 16)

Ứng dụng web thống nhất của **ChargePilot Interactive Showcase** (Next.js 16 App Router + Turbopack, TypeScript, React, Three.js). Hệ thống là **mô phỏng**; dữ liệu không phải của trạm sạc thật.

> Quy tắc agent cho thư mục này: [`AGENTS.md`](AGENTS.md) và [`../AGENTS.md`](../AGENTS.md).
> Luôn mở công cụ AI ở **thư mục gốc repository**, không mở bên trong `frontend/` để giữ hook ghi AI log hoạt động đúng.

## 1. Khởi chạy

Yêu cầu Node.js **22** (`frontend/.nvmrc`). Cài đặt và khởi chạy đồng bộ với backend theo hướng dẫn duy nhất tại [`README.md` §4 Khởi chạy nhanh](../README.md#4-khởi-chạy-nhanh-quick-start).

## 2. Lệnh kiểm chứng

| Lệnh (chạy trong `frontend/`) | Mục đích |
|---|---|
| `npm run gen:api` | Sinh `frontend/src/lib/api/schema.d.ts` từ `frontend/openapi.json` |
| `npm run lint` | ESLint |
| `npm run typecheck` | `next typegen && tsc --noEmit` |
| `npm test` | Vitest (`22` tệp, `107` ca kiểm thử) |
| `npm run build` | Next.js 16 default Turbopack production build (`18/18` routes) |

Từ thư mục gốc có thể chạy gộp cả 4 bước kiểm chứng bằng `make web-check`.

## 3. Ranh giới hợp đồng với Backend (ADR-009)

Frontend chỉ nhận một hợp đồng kiểu duy nhất từ backend: `frontend/openapi.json`. Khi backend thay đổi model hoặc endpoint:

```bash
# Từ thư mục gốc
python scripts/export_openapi.py
cd frontend && npm run gen:api
```

Không gõ tay DTO backend, không import mã Python từ ngoài `frontend/`, và không đưa JWT vào URL/query string (`tests/test_architecture.py` kiểm tự động).

## 4. Cấu trúc hiện hành

```text
frontend/src/
  app/
    page.tsx                 # Route sản phẩm duy nhất: InteractiveShowcase
    demo/, login/, resident/*, operator/*  # 14 route redirect tương thích về /
  components/
    interactive/             # InteractiveShowcase, RoleLoginForm, SpotlightTour
    station/                 # StationSceneViewport (3D Three.js), engine/
    resident/                # ResidentPhonePanel, BookingForm, ChangeBookingDialog, Plan, Notifications, Profile, NegotiationCard
    operator/                # OperatorControlPanel, StationView, ApprovalsView
    battle/                  # BattleModeModal, BattleKpiModal (Operator-only)
    copilot/                 # ChatAdvisory (AI-4 & AI-1 chat)
    system/, ui/             # DataBlock, ErrorPanel, NotImplementedPanel, UI primitives
  lib/
    api/                     # schema.d.ts (generated), client, errors, queries
    interactive/             # Scoped role session store, Live WS/adapter, clock freeze hook
    ws/                      # WebSocket client tự nối lại
  test/                      # Bộ kiểm thử Vitest (22 files / 107 tests)
```
