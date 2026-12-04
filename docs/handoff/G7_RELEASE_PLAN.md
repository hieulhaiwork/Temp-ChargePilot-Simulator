# G7.6 — Nghiệm thu tích hợp cuối

Human đã mở gate trên mirror 20d7fc8 sau G7.5B v2 local PASS. Implementation candidate sẵn sàng; ma trận local, performance review và Human acceptance còn pending. G7.5B đổi baseline trạm CP-01, 248,21 kW; đối chứng 260 kW vẫn dùng fixture lịch sử. Sau đây là yêu cầu G7.6 từ thiết kế G7.0. Xem [ADR-023](../adr/ADR-023-postgresql-data-foundation.md) và [bản lưu thiết kế](README.md#archive-product_finalization_g7_design).

### G7.6 — Final integration & performance acceptance (includes deferred G6-C.4)

1. **Goal:** release-ready proof of PostgreSQL product and unchanged safety/AI/optimizer, real integration and measured latency.
2. **Prereqs:** G7.5 accepted, real Docker daemon + PG test access, Node>=20.9 per FE, local/managed profile secrets provided securely only if authorized; baseline comparisons §12, review provenance.
3. **Scope:** clean checkout install/migrate/seed/smoke; full backend once, eval, minimal simulator, FE lint/typecheck/vitest/default Turbopack build; export schema; real Docker build & runtime PG persistence/restart/ready + Battle provenance + browser flow with true resident/login owned car/AI-1/AI-4/Guard/clock/Battle; security/local vs public auth tests and no leakage; perf suite and frozen evidence check. Real LLM eval and public deployment separate authorized checks, report unavailable NOT_RUN, no substitute claims.
4. **Modify:** only justified integration defect fixes within accepted architecture after explicit gate review; `scripts/measure_showcase.py`, focused smoke/eval harness, HANDOFF/status docs; no broad redesign at final.
5. **New:** current G7.6 report, versioned G7 evidence manifest, reproducible anonymized test/perf artifacts (no credentials), Docker smoke script if needed.
6. **Remove:** temporary smoke containers/schema/outputs only named disposable resources; no user DB/history/frozen evidence.
7. **Migrations:** test fresh head, controlled upgrade sequence and backup/restore on disposable PG; no production migrate/deploy without separate approval; inspect all constraints plus revision pin.
8. **Invariants:** one worker/single runtime, DB-free hot loops, frozen math and Guard, binding consent/read-only sandboxes, real auth, no public auto-privilege, evidence honesty.
9. **Tests:** full suites noted §15, Docker compose/real image, restart two runs same DB, crash/fence/async race, browser WS/SSE role/time/hold, Battle isolation and provenance, PG vs baseline/perf, LLM live smoke if authorized; mark PASS/FAIL/NOT_RUN per metric.
10. **Acceptance:** independently reviewed artifacts and regression counts; real PG migrations/Docker smoke + auth & startup + browser & measured performance evidence required for final readiness, no false green from mock; known exceptions explicit Human disposition. Deployment is not synonymous with acceptance.
11. **Rollback:** release candidate previous gated snapshot, compatibility/backup restore plan only on authorized environment, maintain historical records; don't alter original Git baseline.
12. **Agent:** integration/test owner with actual Docker/PG/browser, independent reviewer and Human. Complexity high / risk high (environment and completeness).


## Bằng chứng và quyết định còn mở

Xem [báo cáo hiện hành](CURRENT_REPORT.md). Verifier G7.6 tạo manifest và evidence ZIP ở ngoài repository khi full matrix và teardown PASS. Đối chứng offline 260 kW dùng cùng tariff/catalog lịch sử (overlay chỉ dữ liệu vào bản sao tạm 86d10ab, có hash), không suy diễn latency PostgreSQL từ latency của mô phỏng. So sánh API SQLite trước G7 với API PostgreSQL, 4-port performance và stress test tải đồng thời nhiều actor ở quy mô triển khai thật chưa có đối chứng tương đương; cần ghi ngoại lệ trong review. Không giả lập kết quả đo.

Không deploy/public DB, không import dữ liệu cũ, không live LLM nếu chưa được Human duyệt. R08 public replay, E09 raw bundle và hồ sơ BTC vẫn pending. G8 UI chỉ tiếp sau G7.6 accepted. So sánh hiệu năng trên cùng workload, topology/seed/catalog/tariff/provider, tách baseline cũ và sản phẩm mới; lưu command, input/hash, kết quả/exit code thật, không ghi lại lịch sử.
