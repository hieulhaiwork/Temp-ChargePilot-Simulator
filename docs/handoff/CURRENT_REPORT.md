# G7.6 — Nghiệm thu tích hợp cuối

**PATCH_READY / LOCAL_MATRIX_PENDING** · Human giao ChatGPT hoàn tất G7.6; candidate dựa trên mirror `20d7fc8b2cc4a609afe18c6b4ce55d2334ba4e51`. G7.5B v2: Human cung cấp verifier exit 0 (1.216 backend, 37 eval, 183 simulator, 111 FE, 3 tooling, 28 benchmark, archive/231 checksum, Docker), cho phép chuyển gate. Các số trên là lịch sử, không thay thế test mới.

## Phạm vi triển khai

- Sửa thiếu provenance khi chạy Battle trong Docker không chứa Git: commit nếu biết, dirty fingerprint nếu có, hash trực tiếp nội dung đóng gói; contract bổ sung trường optional. Giữ một worker/Primary Runtime, PostgreSQL/run fence, station CP-01 248,21 kW, AI-1/AI-4, kernel, optimizer và Guard.
- Verifier G7.5B được mở rộng, không chạy trùng full test. Migrate fresh và upgrade 0010→0011, image thực hai run nối tiếp trên DB test, backup/restore theo schema với hash dữ liệu + constraints, auth và booking scope, Battle provenance và isolation.
- Chromium thật qua credential form, WS authenticated, xe sở hữu, AI-1 SSE mock + từ chối injection, xác nhận booking, hold/release, WHY AI-4 và Battle đồng đầu vào. Không thay UI, không gọi LLM thật.
- Đo PostgreSQL p50/p95/max, ít nhất 30 mẫu endpoint chính, 5 start/Battle, SQL catalog/pool và pure step. Đối chứng offline mã 86d10ab trên 260 kW synthetic, overlay đúng tariff/catalog lịch sử vào bản sao tạm; cùng pins/scenario/seed, kiểm cả hash và KPI trước khi nhận ratio. Điều tra >20% drift, không coi threshold đề xuất là SLA.

## Ma trận

| Hạng mục | Trạng thái |
|---|---|
| Import/compile tooling, JS/Bash syntax, kiểm hash baseline, docs/index, test tooling DB-free | Tự kiểm trong gói bàn giao; không phải full acceptance. |
| Full backend/eval/simulator/FE, OpenAPI generator, actual Chromium/Docker/PG, 28 regression benchmark và đối chứng lặp | LOCAL_MATRIX_PENDING. |
| Hiệu năng API cũ SQLite vs PG mới, hiệu năng 4-port và stress tải production | NOT_COMPARABLE/NOT_RUN; không suy diễn từ offline benchmark; cần reviewer/Human disposition. |
| Remote CI, live LLM, public deployment, độc lập review | NOT_RUN; phê duyệt riêng. |

Chạy từ repo root sau khi áp patch, format/generate contract và chuẩn bị Playwright bên ngoài repo:

```bash
python scripts/verify_g75b.py --g76 \
  --backend .local/g72-backend/bin/python \
  --simulator .local/phase01-simulator/bin/python \
  --archive ../ChargePilot-G7.5B-v2/ChargePilot-G7.5B-v2-handoff-archive.zip \
  --pre-g7-baseline ../ChargePilot-G7.6/ChargePilot-G7.6-pre-g7-source.tar.gz \
  --playwright-dir "$HOME/.local/chargepilot-playwright"
```

Verifier chỉ tạo `g76-evidence.zip` ngoài repo sau exit 0, zero schemas, cleanup PASS, kiểm evidence và source invariant. Gửi ZIP/log cho reviewer; giữ raw log local và không lưu credentials. Archive lịch sử/217 log không đổi. G8 chỉ sau independent review và Human duyệt G7.6. [Tiêu chí](G7_RELEASE_PLAN.md).
