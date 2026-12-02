# ChargePilot Demo 3D — Tiến độ port

## Checkpoint cần đồng bộ

Codex nhận phạm vi kiểm tra G0 theo chỉ thị ngày 02/12/2026 trên `demo-3d-integration`. Checkpoint demo nằm tại báo cáo này theo chỉ thị port V2. `HANDOFF.md` tiếp tục ghi lịch sử Phase 1, AI-4 và Hotfix AI-1.

## G0 — Baseline Lock

| Mục | Bằng chứng |
|---|---|
| Workspace | `/home/lehieu/Projects/P-019`, branch `demo-3d-integration` theo chỉ thị trực tiếp. |
| BASE | `4d57836933626d812ace5598215519022751f953`, bằng ref `origin/develop` cục bộ lúc tiếp nhận. Gói tham khảo thiếu `BASE_COMMIT.txt`. |
| V4 và CI | First-parent chứa PR #30 (`6e5260e`) và PR #31 (`4d57836`). Parser phủ định theo mệnh đề, các ca hồi quy lựa chọn phương án, WHAT-IF cancellation, ChatPanel và ca chat-resume có mặt. Cả bốn tệp `.github/` có mặt trong HEAD. |
| Gói tham khảo | Manifest đủ 20/20 đường dẫn. Nội dung từng tệp khớp byte-for-byte với commit demo cục bộ `8ad162e6db5fbb1684e7def1fcb5f346ce624c3e`. SHA mirror khai báo `1430b71a010e3304e276c2ca8d8a2032fa2723f2` chưa kiểm trực tiếp vì thiếu object, thiếu `SOURCE_COMMIT.txt` và URL mirror không trả nội dung trong phiên. Hai báo cáo review tùy chọn vắng mặt. |
| Trạng thái Git đầu vào | Diff tracked rỗng. Toàn bộ untracked nằm trong `demo-integration/`, xác nhận người dùng cung cấp làm nguồn tham khảo. `git ls-files -- demo-integration/` rỗng. Gói lớn hơn manifest và chưa được ignore cục bộ. Bỏ qua các tệp metadata Windows và dùng whitelist. |
| Sai lệch checkpoint | RECOVERABLE vì §1.8 mô tả nhánh Hotfix cũ. Đối chiếu với Git và phạm vi port mới. Gói reference được giải thích, phân loại MINOR. |
| Topology | Owner duyệt S9 biệt lập gồm ba tủ AC 11 kW, ba tủ DC 120 kW, chín cổng thực, trần vùng 33/360 kW, ngân sách 33/214 kW và trần lưới 260 kW với hiệu suất 0,95. Nguồn giảm 150 kW lúc 19:00 và phục hồi 21:00. Cổng DC-01-2 lỗi 20:00–22:00. Canonical vẫn dùng bốn cổng, 106 kW. |
| Điểm tích hợp | Catalog nạp cấu hình, biểu giá và kịch bản. Runner `run_scenario` dùng `build_sim_runtime`, `control_loop.on_minute` và `compute_kpis`. Runner hiện thiếu observer. Có `StationEvent`, `SessionOutcome`, registry B0/M3a, `require_operator`, API hiện hành, job WHAT-IF và `ChatPanel` V4. |
| Môi trường | Python 3.12.3 từ `.simulator`, Node 22.23.5, npm 10.9.9, Next.js 16.4.6. Registry xác nhận `three` và `@types/three` 0.187.0. |

### Kiểm thử baseline

| Kiểm tra | Kết quả |
|---|---|
| `python -m ruff check src/ tests/` và `python -m ruff format --check src/ tests/` | PASS, 266 tệp đúng định dạng. |
| `make openapi-check` | PASS, khoảng 5 giây. |
| `npm run lint`, `npm run typecheck`, `npm test` | PASS, 19 tệp và 75 test gồm chat-resume. ESLint 9,7 giây, typecheck 6,3 giây, Vitest 3,55 giây. |
| `npm run build` | Turbopack FAIL trên BASE khi tạo cổng nội bộ. Webpack PASS với quyền mở rộng trên BASE và sau khi ghép G1. |
| Kiểm tra parser hẹp | PASS, 3 ca trong 0,39 giây. |
| Baseline AI-1 G3 tích hợp | Timeout 60 giây xuất hiện khi sandbox trả EPERM cho socket đánh thức event loop. Ca đó PASS trong 0,96 giây khi chạy với quyền mở rộng. |
| `pytest tests src/simulator/tests` | 1.267 PASS, 8 SKIP, 1 FAIL trong 226,27 giây trên workspace. Ca architecture quét thư mục local `src/simulator/claude_rd` được Git ignore. Chính ca đó PASS trên bản `git archive` BASE trong 1,21 giây. |

## Trạng thái Gate

| Gate | Trạng thái | Việc tiếp |
|---|---|---|
| G0 Baseline Lock | PASS | BASE đã khóa, nguyên nhân lỗi theo workspace đã xác nhận, owner duyệt profile. SHA mirror vẫn là giá trị khai báo, gói đã đối chiếu 20/20 với commit demo cục bộ. |
| G1 Dựng cảnh | PARTIAL | Webpack build, lint/typecheck và test scene đạt. Chờ smoke WebGL thật và đo trên Intel UHD 620. |
| G2 Trace Python | PARTIAL | Runner đã xuất hai trace S9 mới. Bộ test observer, collector và hồi quy runner 16 PASS. Còn xác thực trên trình duyệt và cập nhật hash sau cùng. |
| G3 Battle và playback | NOT_RUN | Xác thực trace, playback, KPI và chạy lại biệt lập. |
| G4 Resident | NOT_RUN | Đặt lịch và chọn booking qua ChatPanel V4. |
| G5 Live | NOT_RUN | Phiên tách theo vai trò, REST/WebSocket thật và E2E. |

Nhật ký 02/12/2026, Codex. Đã ghi nhận BASE, đối chiếu manifest, xác nhận Hotfix và CI, thu bằng chứng G0. Tệp thay đổi duy nhất lúc tạo checkpoint là báo cáo này.

G1 thêm engine, tour, route `/demo`, fixture chọn chủ động chỉ dành cho dev, và test reset. Patch `BackendStatusBanner` giới hạn probe sức khỏe tới các route sản phẩm, với ranh giới `Suspense` để giữ prerender route động. `npm ci` từ lockfile qua. Lint, typecheck và 79 test qua. Build Webpack qua ở cả baseline và bản có `/demo`. Turbopack còn lỗi cổng nội bộ của môi trường.

G2 thêm observer tùy chọn ở runner và collector replay. Khi có observer, callback nhận bản sao trước từng bước và khung cuối, cùng SOC vật lý và kết cục thật. Profile demo được validate và đưa vào runtime in-memory theo lượt chạy, với một workload đóng băng chung cho B0 và M3a. Không có thay đổi thường trực trong catalog, cấu hình canonical hay runtime live. Hai trace S9 có 1.441 frame mỗi policy, một persona VF8 52% → 85% đến lúc 20:00 và hạn 06:30. Chi phí cuối lấy trực tiếp từ KPI runner.
