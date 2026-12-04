# G7.5B v2 — Chuyển baseline và quản trị repository

**PATCH_READY / LOCAL_MATRIX_PENDING** · Human giao ChatGPT tiếp quản vì Codex hết quota. Baseline mirror 7c9754ad2fa9833ed2f21c57c84557c2948ae4df (G7.5B v1 + station YAML), detached copy sạch lúc nhận. G7.4 accepted; G7.5 v2 local PASS ở máy Human. Bản v1 local PASS là tự kiểm Codex; review phát hiện link hỏng, Git index chia sẻ và verifier phụ thuộc file ngoài repo.

## Thay đổi

- CP-01, một profile sản phẩm hybrid_9port, 248,21052631578948 kW lưới / 235,8 kW đầu ra; ngân sách AC 19,8 và DC 216 kW, giữ 9 cổng, 6 tủ, Guard và VinFast provider. Ba scenario và mốc khôi phục nguồn đồng bộ. G7.5 260 kW giữ nguyên trong fixture explicit, không là station sản phẩm thứ hai; G0 snapshot chuyển nguyên byte sang test fixtures.
- Handoff chỉ còn 4 tệp, lịch sử gốc lưu ZIP nguyên byte theo [manifest](../history-manifest.json) và [index](README.md). Áp patch có điều kiện verify bản archive/durable backup. 217 log và bundles local từ G7.5B v1 giữ tại chỗ theo quyết định Human; chưa duyệt di dời legacy AI-4. Không sửa AI log, hồ sơ BTC hoặc kết quả frozen.
- Verifier tự chứa trong repo, clone Git độc lập, kiểm toàn vẹn/restore, static trên candidate đầy đủ và behavioral tree riêng. Giữ full suites, 16 lượt benchmark lịch sử đúng input/expected KPI cũ, thêm 12 lượt product baseline mới (không ép KPI cũ). Remote CI trigger/deploy không đổi.
- Check-fast kiểm tĩnh + test tooling độc lập; full backend/eval vẫn bắt buộc. Không xóa regression tests. Không thay runtime, migration, simulator kernel, optimizer hoặc frontend source.

## Ma trận nghiệm thu

| Hạng mục | Trạng thái |
|---|---|
| Codebase local snapshot, docs/index, archive, tooling | Xem kết quả tự kiểm trong gói bàn giao; local full verifier vẫn bắt buộc. |
| PostgreSQL, actual Docker, full backend/eval/simulator/FE, 28 benchmark | NOT_RUN ở môi trường ChatGPT; cần Human chạy. |
| Remote CI, live LLM, public deployment, G7.6/G8 | NOT_RUN; phê duyệt riêng. |

Chạy từ root, sau khi áp patch:

```bash
python scripts/verify_g75b.py \
  --backend .local/g72-backend/bin/python \
  --simulator .local/phase01-simulator/bin/python \
  --archive ../ChargePilot-G7.5B-v2-handoff-archive.zip
```

File ZIP ở ngoài repo. Verifier ghi run-status, terminal output, candidate manifest, logs và các đầu ra mới trong thư mục tạm riêng. Chỉ tuyên bố full PASS khi exit 0 và teardown đạt. Không có Docker/PG hay full dependencies trong môi trường review hiện tại. Sau khi Human gửi output và mirror, review độc lập rồi mới duyệt G7.5. [G7.6](G7_RELEASE_PLAN.md).
