# Chỉ mục bằng chứng từng tệp

Các dòng có liên kết dẫn tới tệp trong cây nguồn. Mốc ở tiêu đề áp dụng cho các hàng trong nhóm. Các bundle AI-4 có thể vắng mặt trong mirror được tách ở cuối và không có link nội bộ giả; nếu repo nguồn vẫn track chúng, mỗi hàng mô tả tương ứng được tính vào coverage. Mô tả dựa trên tiêu đề, schema, metadata hoặc tổng kết của nguồn. Vai trò chưa xác định được ghi trực tiếp. Chỉ mục không tự liệt kê.

[Timeline](../../docs/DEVELOPMENT_HISTORY.md) · [Handoff](../../docs/handoff/README.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [README.md](README.md) | Điều hướng | Nhóm benchmark, nguồn số đo G6 và quy tắc bảo quản evidence gốc. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Quy ước lưu evidence

- Giữ trong Git các fixture, checksums, benchmark/replay và hợp đồng có consumer, cùng tóm tắt có provenance. Cùng quy tắc cho AI-1, AI-4, simulator, optimizer, frontend, refactor và từng gate.
- Đặt output sinh lại trong thư mục kết quả đã quy định. Dùng `.evidence-local/` cho raw scratch mới. Archive riêng nằm ngoài product repo. Bản gốc ổn định theo path và SHA. [Archive và danh sách đề xuất](../../docs/handoff/CURRENT_REPORT.md).
- Các hàng liên kết là evidence được giữ trong cây nguồn. Các hàng mirror-optional ở phụ lục chỉ áp dụng cho những đường dẫn gốc liệt kê tường minh. Repo nguồn đếm chúng khi có tệp. Raw local và bundle hạn chế chưa công bố chỉ được mô tả theo nhóm.


## SC-16 và chạy lại R&D (2026-11-21)

Các lượt chạy lại đối chiếu với output 19/11. Người chạy từng tệp không xác định, xem [worklog tích hợp và nghiên cứu](../../WORKLOG.md#2026-11-21).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-21/RD_RERUN.md](2026-11-21/RD_RERUN.md) | Báo cáo | Đối chiếu R&D với output 19/11, 225 lượt MVP-2/3, 45 lượt latency, bốn bài AI và giới hạn suy rộng. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/README.md](2026-11-21/README.md) | Báo cáo | Môi trường Windows, so sánh simulator v1.2 mặc định và UTF-8, bảng KPI ba kịch bản và check skeleton trước/sau T1.10. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/final-check.txt](2026-11-21/raw/final-check.txt) | Log | Cổng cuối SC-16 gồm Ruff, pytest và docs. Pytest ghi 261 passed, 94 skipped. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-ai1-eval.txt](2026-11-21/raw/rd-ai1-eval.txt) | Log | Chạy lại AI-1 negotiation và in đối chứng giữa các lựa chọn năng lượng/xung đột. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-ai2_anomaly.txt](2026-11-21/raw/rd-ai2_anomaly.txt) | Log | Chạy lại AI-2 anomaly, các nhánh ngưỡng/ablation và kết quả mô hình. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-ai3_learning.txt](2026-11-21/raw/rd-ai3_learning.txt) | Log | Chạy lại pipeline AI-3 learning, báo thời gian dựng dữ liệu/huấn luyện và MAE. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-ai3_results-rerun.json](2026-11-21/raw/rd-ai3_results-rerun.json) | JSON | AI-3 rerun có 117 dòng kết quả, 9 dòng summary, MAE và SHA artifact. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-ai4_copilot.txt](2026-11-21/raw/rd-ai4_copilot.txt) | Log | Chạy lại AI-4 Copilot trên bộ kiểm WHY, tool calls và baseline của đợt R&D. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-bench-latency-compare.txt](2026-11-21/raw/rd-bench-latency-compare.txt) | Log so sánh | Đối chiếu latency giữa rerun và bản 19/11 theo cỡ bài toán. Thời gian phụ thuộc máy chạy. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-bench-latency.txt](2026-11-21/raw/rd-bench-latency.txt) | Log | Benchmark latency 45 lượt với 3 seed và kích cỡ 4, 8, 16, 50, 100. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-bench-mvp-compare.txt](2026-11-21/raw/rd-bench-mvp-compare.txt) | Log so sánh | So KPI các lượt MVP-2/3 chạy lại với bản trước trên cùng input. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-bench-mvp.txt](2026-11-21/raw/rd-bench-mvp.txt) | Log | Benchmark MVP-2/3 225 lượt với seed 0–4 và kịch bản theo suite lịch sử. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/SHA256SUMS.txt](2026-11-21/raw/rd-original-outputs-2026-11-19/SHA256SUMS.txt) | Manifest | SHA-256 gói output AI và test gốc 19/11, làm mốc cho rerun. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai1_eval.json](2026-11-21/raw/rd-original-outputs-2026-11-19/ai1_eval.json) | JSON | Output AI-1 cũ có 45 dòng kết quả và summary theo biến thể. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai1_eval_stdout.txt](2026-11-21/raw/rd-original-outputs-2026-11-19/ai1_eval_stdout.txt) | Log | Stdout gốc AI-1 19/11, đối chiếu với log khi chạy lại cùng đợt. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai2_results.json](2026-11-21/raw/rd-original-outputs-2026-11-19/ai2_results.json) | JSON | AI-2 gốc mô tả split theo seed, nhóm holdout và năm kết quả ablation. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai2_robustness.json](2026-11-21/raw/rd-original-outputs-2026-11-19/ai2_robustness.json) | JSON | AI-2 robustness của 19/11, so phân phối train-like và shifted-mild. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai3_results.json](2026-11-21/raw/rd-original-outputs-2026-11-19/ai3_results.json) | JSON | AI-3 gốc gồm 117 dòng, MAE, dataset/training times và hash artifact. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai3_stdout.txt](2026-11-21/raw/rd-original-outputs-2026-11-19/ai3_stdout.txt) | Log | Stdout của lần đào tạo và kiểm AI-3 gốc 19/11. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/ai4_eval.json](2026-11-21/raw/rd-original-outputs-2026-11-19/ai4_eval.json) | JSON | AI-4 gốc gồm WHY checks, latency p50, tool calls và các baseline R&D. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-original-outputs-2026-11-19/full_tests.txt](2026-11-21/raw/rd-original-outputs-2026-11-19/full_tests.txt) | Log | Log test gói output 19/11, ghi 195 passed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-pytest-experimental.txt](2026-11-21/raw/rd-pytest-experimental.txt) | Log | Regression experimental khi rerun, 49 passed trong môi trường nghiên cứu. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-pytest-rnd-mvp23-golden.txt](2026-11-21/raw/rd-pytest-rnd-mvp23-golden.txt) | Log | Hai cổng MVP-2/3 và golden chuyên biệt của đợt rerun, 42 passed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/rd-pytest-simulator.txt](2026-11-21/raw/rd-pytest-simulator.txt) | Log | Suite simulator kèm kiểm thử EV2Gym, 154 passed ở bản rerun. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-kpis.txt](2026-11-21/raw/sim-v12-kpis.txt) | Log KPI | KPI trích từ ba report của simulator v1.2: MVP-1, MVP-1 EDF và VinFast DC 120 kW. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-pytest-utf8.txt](2026-11-21/raw/sim-v12-pytest-utf8.txt) | Log | 112 passed trên d15871a khi bật PYTHONUTF8=1. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-pytest.txt](2026-11-21/raw/sim-v12-pytest.txt) | Log | 109 passed và 3 lỗi đọc Unicode với encoding Windows mặc định trên d15871a. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-run-mvp1-edf.txt](2026-11-21/raw/sim-v12-run-mvp1-edf.txt) | Log | CLI MVP-1 dùng cấu hình EDF demo để so công suất đỉnh với FIFO/FCFS. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-run-mvp1.txt](2026-11-21/raw/sim-v12-run-mvp1.txt) | Log | CLI MVP-1 bằng thuật toán mặc định trên d15871a, ghi trạng thái xuất artifact. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/sim-v12-run-vinfast_dc_2port_120kw.txt](2026-11-21/raw/sim-v12-run-vinfast_dc_2port_120kw.txt) | Log | CLI kịch bản hai cổng DC, trần 120 kW, profile VinFast của simulator v1.2. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/skeleton-baseline-check.txt](2026-11-21/raw/skeleton-baseline-check.txt) | Log | Check tương đương make check trước T1.10, 247 passed và 94 skipped. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-export-openapi.txt](2026-11-21/raw/t110-export-openapi.txt) | Log | Sinh snapshot REST OpenAPI sau đổi topology T1.10. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-npm-gen-api.txt](2026-11-21/raw/t110-npm-gen-api.txt) | Log | Sinh typings TypeScript từ snapshot OpenAPI của đợt T1.10. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-npm-lint.txt](2026-11-21/raw/t110-npm-lint.txt) | Log | Chạy lint frontend cho giao diện hybrid ở T1.10. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-npm-test.txt](2026-11-21/raw/t110-npm-test.txt) | Log | Vitest ghi 3 tệp và 24 ca pass trên candidate T1.10. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-npm-typecheck-cleancache.txt](2026-11-21/raw/t110-npm-typecheck-cleancache.txt) | Log | Chạy typecheck T1.10 sau khi loại ảnh hưởng cache sinh. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-npm-typecheck.txt](2026-11-21/raw/t110-npm-typecheck.txt) | Log | Lượt typecheck đầu của T1.10, dùng đối chiếu với lượt cache sạch. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-pytest.txt](2026-11-21/raw/t110-pytest.txt) | Log | Pytest sau T1.10 ghi 261 passed, 94 skipped. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-ruff-check.txt](2026-11-21/raw/t110-ruff-check.txt) | Log | Ruff T1.10 ghi một lỗi ở lượt này. Cổng check cuối có log riêng. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-21/raw/t110-ruff-format.txt](2026-11-21/raw/t110-ruff-format.txt) | Log | Ruff format check cho candidate T1.10, evidence riêng với lint. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## LiveStation, F1 và simulator (2026-11-22)

WORKLOG ghi LufkyMama tích hợp backend A–D và HaiVuu đóng góp F1 thủ công. Attribution tệp có nguồn riêng ở các hàng dưới. [WORKLOG 22/11](../../WORKLOG.md#2026-11-22).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-22/AGENT_MANUAL_EVAL.docx](2026-11-22/AGENT_MANUAL_EVAL.docx) | DOCX | Ấn bản DOCX đi cùng báo cáo F1 bảy ca. Nội dung chi tiết DOCX chưa được đối chiếu với Markdown. | HaiVuu · đóng góp eval thủ công theo [WORKLOG 22/11](../../WORKLOG.md#2026-11-22). | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/AGENT_MANUAL_EVAL.md](2026-11-22/AGENT_MANUAL_EVAL.md) | Báo cáo | Bảy ca F1 thủ công, sáu PASS và TC-03 FAIL ở thời gian quá khứ/mơ hồ. Điều kiện phiên ghi trong §1. | HaiVuu · đóng góp eval thủ công theo [WORKLOG 22/11](../../WORKLOG.md#2026-11-22). | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/README.md](2026-11-22/README.md) | Báo cáo | LiveStation chạy A–D hai kịch bản, năm seed. Ghi QoS, tải quá công suất và lỗi HiGHS đổi thread. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/SIMULATOR_EVAL_EVIDENCE.docx](2026-11-22/SIMULATOR_EVAL_EVIDENCE.docx) | DOCX | Ấn bản DOCX đi cùng báo cáo simulator/optimizer ADR-015. Nội dung chi tiết DOCX chưa được đối chiếu với Markdown. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/SIMULATOR_EVAL_EVIDENCE.md](2026-11-22/SIMULATOR_EVAL_EVIDENCE.md) | Báo cáo | Tổng hợp LiveStation A–D, EV2Gym v1.2 và benchmark MVP-2/MVP-3. §6 tách khả năng đã đo khỏi triển khai thực tế. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/agent-manual-eval.json](2026-11-22/raw/agent-manual-eval.json) | JSON | Metadata, tổng hợp và output chi tiết bảy ca F1 thủ công của đợt 22/11. | HaiVuu · đóng góp eval thủ công theo [WORKLOG 22/11](../../WORKLOG.md#2026-11-22). | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/benchmark.json](2026-11-22/raw/benchmark.json) | JSON | LiveStation A–D, 2 scenario hybrid, 5 seed. Evidence của backend trước Unified Core. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/benchmark.md](2026-11-22/raw/benchmark.md) | Bảng KPI | LiveStation A–D, 2 scenario hybrid, 5 seed. Evidence của backend trước Unified Core. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/final-check.txt](2026-11-22/raw/final-check.txt) | Log | Cổng nhiều suite backend/frontend/DB của working tree skeleton. Ghi các kết quả theo môi trường, gồm 399 backend passed, 8 skipped và một lượt 8 errors. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/live_benchmark.json](2026-11-22/raw/sim-hardware/live_benchmark.json) | JSON | Bản LiveStation A–D của bộ sim-hardware. 50 lượt, 2 kịch bản hybrid và 5 seed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/live_benchmark.md](2026-11-22/raw/sim-hardware/live_benchmark.md) | Bảng KPI | Bản LiveStation A–D của bộ sim-hardware. 50 lượt, 2 kịch bản hybrid và 5 seed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp1_default_report.json](2026-11-22/raw/sim-hardware/mvp1_default_report.json) | JSON | Report MVP-1 thuật toán mặc định, KPI đúng hạn, thời gian chờ và điện năng. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp1_mvp3_decision_latency_ms.json](2026-11-22/raw/sim-hardware/mvp1_mvp3_decision_latency_ms.json) | JSON | 360 giá trị millisecond cho thời gian quyết định trên MVP-1 chạy policy MVP-3. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp1_mvp3_decision_trace.json](2026-11-22/raw/sim-hardware/mvp1_mvp3_decision_trace.json) | JSON | 360 điểm trace quyết định MVP-1 khi dùng MVP-3, song song với dữ liệu latency. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp1_mvp3_report.json](2026-11-22/raw/sim-hardware/mvp1_mvp3_report.json) | JSON | Report KPI và metadata kịch bản MVP-1 khi dùng chính sách điều phối MVP-3. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp2_benchmark.json](2026-11-22/raw/sim-hardware/mvp2_benchmark.json) | JSON | MVP-2 DC rolling LP với 5 seed cố định, LP defaults, weight sensitivity, cổng năng lượng và kết quả. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/mvp3_benchmark.json](2026-11-22/raw/sim-hardware/mvp3_benchmark.json) | JSON | MVP-3 gồm 25 ca, 5 seed, KPI gộp theo policy/họ kịch bản, hiệu số ghép cặp và golden regression. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-22/raw/sim-hardware/vinfast_dc_120kw_report.json](2026-11-22/raw/sim-hardware/vinfast_dc_120kw_report.json) | JSON | Report EV2Gym v1.2 của fixture DC VinFast 120 kW, gồm KPI demand/served và giới hạn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Adapter HybridStation (2026-11-23)

Kết quả của nhánh hybrid-backend, đọc theo commit và workload. [Báo cáo nhóm](2026-11-23/README.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23/README.md](2026-11-23/README.md) | Báo cáo | HybridStation trên nhánh hybrid-backend, replay MVP-1 và kiểm parity trước Unified Core. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23/raw/benchmark.json](2026-11-23/raw/benchmark.json) | JSON | HybridStation trước refactor, suite 90 lượt và metadata nhánh hybrid-backend. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23/raw/benchmark.md](2026-11-23/raw/benchmark.md) | Bảng KPI | HybridStation trước refactor, suite 90 lượt và metadata nhánh hybrid-backend. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23/raw/tests.txt](2026-11-23/raw/tests.txt) | Log | 15 ca station/planner và 163 ca simulator của checkpoint HybridStation. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Refactor LLM chat (2026-11-23)

AST và tệp chuyển module của đợt refactor. Vai trò theo từng phép kiểm chưa ghi trong các tệp.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-llmchat/raw/allow_changed.txt](2026-11-23-refactor-llmchat/raw/allow_changed.txt) | Manifest | Danh sách định nghĩa LLM chat được phép đổi chủ đích trong cổng AST. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-llmchat/raw/ast_gate.txt](2026-11-23-refactor-llmchat/raw/ast_gate.txt) | Log | AST gate so 134 định nghĩa, 7 sai khác ngoài khai báo và 2 thay đổi đã khai báo. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-llmchat/raw/manifest_before.txt](2026-11-23-refactor-llmchat/raw/manifest_before.txt) | Manifest | Path, SHA tệp và dấu AST của các định nghĩa trước khi tách module LLM chat. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-llmchat/raw/moves.txt](2026-11-23-refactor-llmchat/raw/moves.txt) | Manifest | Ánh xạ di chuyển hàm/model giữa các module LLM chat phục vụ gate. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core Phase 1 (2026-11-23)

Tách hợp đồng có kiểu. [Báo cáo Phase 1](2026-11-23-refactor-phase1/README.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-phase1/README.md](2026-11-23-refactor-phase1/README.md) | Báo cáo | Tách hợp đồng ADR-019, đối chiếu KPI trước, ghi 448 backend pass và 163 simulator pass. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5.json](2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5.json) | JSON | Phase 1 sau tách contracts, 225 lượt. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5.md](2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5.md) | Bảng KPI | Phase 1 sau tách contracts, 225 lượt. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5_mean.md](2026-11-23-refactor-phase1/raw/backend_benchmark_seeds1-5_mean.md) | Bảng KPI | Trung bình năm seed cho Phase 1 sau tách contracts. Gộp theo kịch bản và policy. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase1/raw/golden_vs_evidence_2026-11-22.txt](2026-11-23-refactor-phase1/raw/golden_vs_evidence_2026-11-22.txt) | Log | So golden Phase 1 với evidence gốc 22/11 dưới điều kiện ghi trong log. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase1/raw/recheck_strict_cmpbench.txt](2026-11-23-refactor-phase1/raw/recheck_strict_cmpbench.txt) | Log | Chạy lại phép so benchmark ở chế độ strict sau tách hợp đồng. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core Phase 2 (2026-11-23)

Di chuyển thuật toán và Physical Guard. [Báo cáo Phase 2](2026-11-23-refactor-phase2/README.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-phase2/README.md](2026-11-23-refactor-phase2/README.md) | Báo cáo | Tách thuật toán và Physical Guard, kiểm AST và số liệu ngang Phase 1. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/ast_gate.txt](2026-11-23-refactor-phase2/raw/ast_gate.txt) | Log | AST gate so 345 định nghĩa, 0 sai khác ngoài khai báo và 1 thay đổi đã khai báo. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5.json](2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5.json) | JSON | Phase 2 sau dời optimizer/Guard, 225 lượt. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5.md](2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5.md) | Bảng KPI | Phase 2 sau dời optimizer/Guard, 225 lượt. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5_mean.md](2026-11-23-refactor-phase2/raw/backend_benchmark_seeds1-5_mean.md) | Bảng KPI | Trung bình năm seed cho Phase 2 sau dời optimizer/Guard. Gộp theo kịch bản và policy. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/kpi_gate.txt](2026-11-23-refactor-phase2/raw/kpi_gate.txt) | Log | Cổng đối chiếu KPI của nhóm với Phase 1 sau khi dời thuật toán/Guard. Giữ điều kiện và ngoại lệ của so sánh. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase2/raw/module_map.txt](2026-11-23-refactor-phase2/raw/module_map.txt) | Manifest | Ánh xạ module thuật toán/Guard từ vị trí cũ tới phạm vi Unified Core Phase 2. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core Phase 3 baseline tạm (2026-11-23)

Artifact có manifest. Dùng đối chiếu theo version trong tệp.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-phase3-baseline/README.md](2026-11-23-refactor-phase3-baseline/README.md) | Báo cáo | Chỉ dẫn baseline tạm backend-phase3 và phạm vi so sánh đúng version. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3-baseline/benchmark.json](2026-11-23-refactor-phase3-baseline/benchmark.json) | JSON | Baseline tạm backend-phase3, 100 lượt trên 5 kịch bản, 4 policy và 5 seed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3-baseline/manifest.json](2026-11-23-refactor-phase3-baseline/manifest.json) | Manifest | backend-phase3 version 2026-11-23-phase3, ref c5632cb, 100 lượt, SHA-256 của benchmark và thông tin tái lập. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core Phase 3 (2026-11-23)

Kernel dùng chung và admission. [Báo cáo Phase 3](2026-11-23-refactor-phase3/README.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-phase3/README.md](2026-11-23-refactor-phase3/README.md) | Báo cáo | Kết quả gom kernel và admission, giải thích các lần đo trước và sau bước 3. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/ast_gate.txt](2026-11-23-refactor-phase3/raw/ast_gate.txt) | Log | AST gate so 91 định nghĩa, 0 sai khác ngoài khai báo và 0 thay đổi đã khai báo. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5.json](2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5.json) | JSON | Phase 3 với 100 lượt B0/M2b/M3a/M3b, 5 seed; vị trí trước/sau step 3 ghi theo tệp. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_after_step3_ddfeb41.json](2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_after_step3_ddfeb41.json) | JSON | Phase 3 với 100 lượt B0/M2b/M3a/M3b, 5 seed; vị trí trước/sau step 3 ghi theo tệp. Lượt sau bước 3 tại ddfeb41. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_mean_after_step3.md](2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_mean_after_step3.md) | Bảng KPI | Trung bình 5 seed sau bước 3 Phase 3 trên ref ddfeb41. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_mean_vs_phase2.md](2026-11-23-refactor-phase3/raw/backend_benchmark_seeds1-5_mean_vs_phase2.md) | Bảng KPI | So trung bình 5 seed Phase 3 với Phase 2 trước khi chốt baseline. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/kpi_gate.txt](2026-11-23-refactor-phase3/raw/kpi_gate.txt) | Log | Cổng đối chiếu KPI của nhóm với mốc trước khi đưa kernel dùng chung vào HybridStation. Giữ điều kiện và ngoại lệ của so sánh. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase3/raw/physical_core_step_backend_gate_f947b22.txt](2026-11-23-refactor-phase3/raw/physical_core_step_backend_gate_f947b22.txt) | Log | Kiểm benchmark backend chỉ sau bước Physical Core, ref f947b22. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core Phase 4 ablation (2026-11-23)

Chạy variant riêng. [Phân loại của nguồn](2026-11-23-refactor-phase4/ARCHIVE_LABELS.md).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-23-refactor-phase4/ARCHIVE_LABELS.md](2026-11-23-refactor-phase4/ARCHIVE_LABELS.md) | Chỉ mục | Phân biệt artifact lịch sử, deprecated và ablation của Phase 4. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase4/raw/backend_benchmark_variant_no_reduction_priority.json](2026-11-23-refactor-phase4/raw/backend_benchmark_variant_no_reduction_priority.json) | JSON | Biến thể Phase 4, 100 lượt trên workload ghép cặp với baseline. Ablation bỏ ưu tiên giảm công suất. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase4/raw/backend_benchmark_variant_round_nearest.json](2026-11-23-refactor-phase4/raw/backend_benchmark_variant_round_nearest.json) | JSON | Biến thể Phase 4, 100 lượt trên workload ghép cặp với baseline. Ablation làm tròn gần nhất. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-23-refactor-phase4/raw/bench_tmpdir.py](2026-11-23-refactor-phase4/raw/bench_tmpdir.py) | Harness | Chạy benchmark Phase 4 trong thư mục tạm để tách output khỏi baseline. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| [2026-11-23-refactor-phase4/raw/bench_variant.py](2026-11-23-refactor-phase4/raw/bench_variant.py) | Harness | Tái lập variant thử nghiệm cho thứ tự reduction và quy tắc làm tròn. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

## Unified Core final baseline (2026-11-24)

Baseline cuối refactor được dùng để đối chiếu frozen version.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-24-unified-core-final-baseline/README.md](2026-11-24-unified-core-final-baseline/README.md) | Báo cáo | Định danh baseline cuối refactor, 100 lượt HybridStation và manifest tái lập. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-24-unified-core-final-baseline/benchmark.json](2026-11-24-unified-core-final-baseline/benchmark.json) | JSON | 100 lượt HybridStation cuối refactor, 5 kịch bản × 4 policy × 5 seed. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-24-unified-core-final-baseline/manifest.json](2026-11-24-unified-core-final-baseline/manifest.json) | Manifest | backend-unified-core-final version 2026-11-24-final, ref 157f403, 100 lượt, SHA-256 của benchmark và thông tin tái lập. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## Unified Core frozen baseline (2026-11-24)

Bộ dữ liệu versioned baseline mà API và image đọc.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [2026-11-24-unified-core-frozen-baseline/README.md](2026-11-24-unified-core-frozen-baseline/README.md) | Báo cáo | Xác định snapshot đóng băng của backend, nguồn cách chạy và catalog/phiên bản tại thời điểm đo. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-24-unified-core-frozen-baseline/benchmark.json](2026-11-24-unified-core-frozen-baseline/benchmark.json) | JSON | 100 lượt theo manifest frozen, 5 kịch bản × 4 policy × 5 seed. API trả bản versioned. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| [2026-11-24-unified-core-frozen-baseline/manifest.json](2026-11-24-unified-core-frozen-baseline/manifest.json) | Manifest | backend-unified-core-frozen version 2026-11-24-frozen, ref a9def2f, 100 lượt, SHA-256 của benchmark và thông tin tái lập. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## G6-A và baseline G5 (2026-12-03)

Nguồn trước thay đổi auth/storage khi đo lại. [Báo cáo G6-A](../../docs/handoff/README.md#archive-product_finalization_g6_report).

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [g6-a-showcase/g5-baseline.json](g6-a-showcase/g5-baseline.json) | JSON | Baseline hiệu năng G5 được lưu lúc chuẩn bị G6-A, có command/provenance, thời gian và số câu SQL. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |

## G6-B latency và đối chứng G6-A (2026-12-03)

Codex triển khai G6-B và ghi phép đo tự kiểm theo [báo cáo G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). Đo bằng SQLite WAL, WSL2 và mock graph.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| [g6-b-showcase/comparison.md](g6-b-showcase/comparison.md) | Báo cáo | Đối chứng G6-A/B có cùng topology và tải, tổng hợp station p95 trong Battle, Battle p50 và hạn chế của ASGI. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/diagnostics.json](g6-b-showcase/diagnostics.json) | JSON | Các probe G6-B tách chi phí từng đoạn, kiểm chat mock và parity KPI giữa các lượt. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-credential-run-01.json](g6-b-showcase/g6-a-credential-run-01.json) | JSON | G6-A, lượt 01, auth credential. Station read p95 khi Battle 73.0879 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-persona-run-01.json](g6-b-showcase/g6-a-persona-run-01.json) | JSON | G6-A, lượt 01, auth persona. Station read p95 khi Battle 90.8665 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-persona-run-02.json](g6-b-showcase/g6-a-persona-run-02.json) | JSON | G6-A, lượt 02, auth persona. Station read p95 khi Battle 46.6760 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-persona-run-03.json](g6-b-showcase/g6-a-persona-run-03.json) | JSON | G6-A, lượt 03, auth persona. Station read p95 khi Battle 77.2604 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-persona-run-04.json](g6-b-showcase/g6-a-persona-run-04.json) | JSON | G6-A, lượt 04, auth persona. Station read p95 khi Battle 49.4276 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-a-persona-run-05.json](g6-b-showcase/g6-a-persona-run-05.json) | JSON | G6-A, lượt 05, auth persona. Station read p95 khi Battle 60.5117 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-credential-run-01.json](g6-b-showcase/g6-b-credential-run-01.json) | JSON | G6-B, lượt 01, auth credential. Station read p95 khi Battle 49.6578 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-persona-run-01.json](g6-b-showcase/g6-b-persona-run-01.json) | JSON | G6-B, lượt 01, auth persona. Station read p95 khi Battle 45.1521 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-persona-run-02.json](g6-b-showcase/g6-b-persona-run-02.json) | JSON | G6-B, lượt 02, auth persona. Station read p95 khi Battle 36.8766 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-persona-run-03.json](g6-b-showcase/g6-b-persona-run-03.json) | JSON | G6-B, lượt 03, auth persona. Station read p95 khi Battle 72.5364 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-persona-run-04.json](g6-b-showcase/g6-b-persona-run-04.json) | JSON | G6-B, lượt 04, auth persona. Station read p95 khi Battle 49.2646 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/g6-b-persona-run-05.json](g6-b-showcase/g6-b-persona-run-05.json) | JSON | G6-B, lượt 05, auth persona. Station read p95 khi Battle 43.9712 ms cho lần này. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |
| [g6-b-showcase/manifest.json](g6-b-showcase/manifest.json) | Manifest | Cấu hình, môi trường, mapping mirror và mã băm cho 12 lượt đo G6-A/B. | Codex · phép đo tự báo cáo, theo [G6-B](../../docs/handoff/README.md#archive-product_finalization_g6b_report). | WSL2, SQLite WAL, ASGI và mock. |

## G7.5 (2026-12-04)

Codex triển khai và tự kiểm. [Báo cáo G7.5](../../docs/handoff/CURRENT_REPORT.md) ghi từng log ngoài repo, nguồn lệnh, kết quả và giới hạn. Các log tạm không phải đường dẫn Git. Bản lưu G7.4 được lập chỉ mục theo [hồ sơ bàn giao](../../docs/handoff/README.md).

## Phụ lục — Evidence AI-4 có thể vắng mặt trong mirror

30 mô tả sau được Codex ghi ở G7.5 v1 từ workspace gốc. Các path dưới đây tương đối với thư mục evidence. Chúng khớp quy tắc gitignore và không có bản trong snapshot 1005c24, nhưng có thể vẫn được Git track ở repo gốc. Checker tính mỗi hàng nếu tệp có trong inventory nguồn, cho phép vắng mặt ở mirror và vẫn phát hiện thiếu/trùng hàng. Không xác nhận checksum, nội dung hoặc kết quả của các tệp này từ mirror. Đọc hồ sơ nguồn ở [docs/ai4](../../docs/ai4) và [README evidence](README.md); yêu cầu Human cung cấp bundle nếu cần kiểm độc lập. Không xóa, di chuyển hoặc tự đưa bundle vào Git.

### AI-4 P0 (2026-11-24)

Các phép kiểm P0 chạy trên candidate tại thời điểm ghi. `2026-11-24-ai4-p0/README.md`.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-p0/CHECKSUMS.sha256` | Manifest | SHA-256 cho candidate AI-4 P0, provenance môi trường và probe issues. Xác nhận đúng byte khi còn đủ bundle nguồn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-p0/README.md` | Báo cáo | Mapping local/mirror, checks môi trường, probe R01–R05 và giới hạn timeout/lần thử lại. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-p0/check_benchmark_provenance.py` | Harness | Xác minh dữ kiện provenance benchmark AI-4 P0 trên baseline đã chỉ định. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-p0/probe_issues.py` | Harness | Tái hiện các phát hiện R01–R05 trên candidate P0 và in kết quả assertions. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-p0/run.sh` | Harness | Đặt scratch cho AI-4 P0, đối chiếu mirror, hashes và chạy cổng kiểm đầu. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-p0/run_async_checks.sh` | Harness | Chạy các probe và suite async AI-4 P0 trong scratch đã provision. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-p0/run_golden_crlf.sh` | Harness | Kiểm riêng sự khác biệt CRLF ảnh hưởng phép so golden ở lượt P0. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.0 G1 (2026-11-24)

Evidence safety trước remediation. `2026-11-24-ai4-4-0/README.md`.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-4-0/CHECKSUMS.sha256` | Manifest | SHA-256 cho cổng an toàn fork/guard của AI-4.0 G1. Xác nhận đúng byte khi còn đủ bundle nguồn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-0/README.md` | Báo cáo | Evidence safety G1 trước/sau patch, provenance repo tạm và kết quả focused trong phạm vi local. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-0/run_gate.sh` | Harness | Điều phối cổng an toàn fork/guard của AI-4.0 G1. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.0 G1 remediation (2026-11-24)

Regressions review sau candidate đầu. `2026-11-24-ai4-4-0-remediation/README.md`.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-4-0-remediation/CHECKSUMS.sha256` | Manifest | SHA-256 cho 20 ca remediation G1 và kiểm patch đúng SHA. Xác nhận đúng byte khi còn đủ bundle nguồn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-0-remediation/README.md` | Báo cáo | 20 ca remediation G1, kết quả trước vá, cổng runtime SQLite lịch sử và PostgreSQL unavailable tại thời điểm đó. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-0-remediation/run_gate.sh` | Harness | Điều phối 20 ca remediation G1 và kiểm patch đúng SHA. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.1 G2 WHY (2026-11-24)

Engine WHY xác định. `2026-11-24-ai4-4-1/README.md`.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-4-1/CHECKSUMS.sha256` | Manifest | SHA-256 cho deterministic WHY Engine Gate 2. Xác nhận đúng byte khi còn đủ bundle nguồn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-1/README.md` | Báo cáo | WHY xác định G2 với harness và báo cáo các cổng. PostgreSQL runtime còn PENDING ở đợt này. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-1/run_gate.sh` | Harness | Điều phối deterministic WHY Engine Gate 2. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-4-1/run_why_eval.py` | Harness | Đánh giá WHY có kiểm bằng chứng, quyền và temporal slices theo candidate G2. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.1 G2 WHY remediation (2026-11-24)

Theo dõi consent và replay khi re-review. `2026-11-24-ai4-4-1-remediation/README.md`.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-4-1-remediation/CHECKSUMS.sha256` | Manifest | SHA-256 cho các lỗi re-review consent và replay G2. Xác nhận đúng byte khi còn đủ bundle nguồn. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-1-remediation/README.md` | Báo cáo | Re-review G2 cho consent và replay, đối chiếu regression trước/sau và các SHA của candidate. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-24-ai4-4-1-remediation/run_gate.sh` | Harness | Điều phối các lỗi re-review consent và replay G2. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-4-1-remediation/run_why_eval.py` | Harness | Oracle WHY tách production evidence helpers, kiểm các case remediation consent/replay. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.2a G3 WHAT-IF (2026-11-24)

Harness thử WHAT-IF trước các đợt tích hợp cuối.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-24-ai4-4-2a/run_g3_eval.py` | Harness | Replay dataset WHAT-IF G3 và ghi kết quả từng case theo fixture của gate. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-24-ai4-4-2a/run_gate.sh` | Harness | Điều phối WHAT-IF G3 với cây scratch và candidate patch. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.2b WHAT-IF (2026-11-25)

Measurement và harness giai đoạn WHAT-IF.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-25-ai4-4-2b/measure_what_if.py` | Harness | Đo WHAT-IF trên fixture 4.2b và ghi đầu ra riêng cho các điều kiện chạy. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-25-ai4-4-2b/run_gate.sh` | Harness | Điều phối WHAT-IF 4.2b, phép đo trong scratch tách biệt. Lệnh dùng thư mục scratch và ghi log theo cổng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |

### AI-4.4a tích hợp (2026-11-26)

Công cụ/patch của candidate tại thời điểm 4.4a. Kết quả từng phép kiểm phải đọc từ hồ sơ gate.

| Tệp | Loại | Phạm vi hoặc kết quả | Vai trò và nguồn | Giới hạn |
|---|---|---|---|---|
| `2026-11-26-ai4-4-4a/browser_smoke.mjs` | Harness | Tập thao tác smoke trình duyệt trên candidate AI-4.4a. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-26-ai4-4-4a/candidate.patch` | Patch | Delta candidate tích hợp AI-4.4a dùng cho harness của đợt 26/11. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-26-ai4-4-4a/candidate.sha256` | Manifest | Checksum để xác nhận patch candidate AI-4.4a. | Không xác định từ tệp. | Bằng chứng lịch sử tại ref và môi trường nguồn. |
| `2026-11-26-ai4-4-4a/run_demo.py` | Harness | Dựng app demo cho AI-4.4a với dữ liệu và môi trường test lịch sử. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
| `2026-11-26-ai4-4-4a/verify.sh` | Harness | Chạy kiểm ứng viên 4.4a theo mode backend/frontend, nhận source tree và output raw riêng. | Không xác định từ tệp. | Mã tái lập theo candidate nguồn. |
