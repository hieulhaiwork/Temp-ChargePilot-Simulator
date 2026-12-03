# ChargePilot — Product Finalization G6-B

## A. Phạm vi và trạng thái

`G6_B_ACCEPTED` · `HANDOFF_READY` · Codex, 03/12/2026, `feature/demo-showcase`, local HEAD `bc1bae1`. Human đã nghiệm thu G6-A v2 và mở G6-B tại mirror `2dff9d322cb8e3ab90a0b60d9828a398c5f4a9f2`. Bản vá, số liệu và kiểm chứng chức năng đã lưu. Independent Reviewer đã xác nhận build Turbopack mặc định đạt 18/18 route trên mirror G6-B v1 `a38ed171571729c60dff7b643baa90331ab6b8da`. Lỗi bind loopback bên dưới là kết quả lịch sử của phiên Codex triển khai. Chín blob trọng điểm (runner, API, persona và các sửa R1/R2/R4) khớp mirror GitHub. Không có object mirror trong Git local. [Manifest](../../eval/evidence/g6-b-showcase/manifest.json)

## B. Baseline G6-A trước tối ưu

`G6_B_BASELINE_COMPLETE` ghi trước khi sửa mã sản phẩm. Năm lượt persona độc lập và một lượt credential, chạy tuần tự trên WSL2. Tăng từ ba lên năm lượt vì P95 đọc trạm khi Battle chạy dao động 46,68–90,87 ms trong ba lượt đầu. Qua năm lượt, trung vị P95 là 60,51 ms (40–43 mẫu/lượt). Trung vị Battle là 4,75 s (2 mẫu/lượt, P95 `null`). G5 credential tương ứng là 44,34 ms và 4,60 s, với một lượt lịch sử. Dùng persona cho phép so sánh đối chứng trực tiếp G6-A/G6-B. [Bằng chứng đo](../../eval/evidence/g6-b-showcase/manifest.json)

Harness G6-A v2 dùng `hybrid_9port`, Live `typical_day` seed 42 và M3a, Battle `hybrid_evening` seed 42 và B0/M3a, bước 1 phút. Mỗi phiên dùng SQLite WAL mới và uvloop, cả hai biến giới hạn luồng BLAS/OMP đặt bằng 1. SHA-256 G5 là `8feb12b6725c4e2ba1ec64674c74ab1ac980411ff26ae66dc66f3291170d954d`. Môi trường đo là Ubuntu 24.04.5 LTS trên WSL2, Ryzen 7 6800H (16 CPU logic), 7,36 GiB RAM được WSL cấp theo `/proc/meminfo`, Python 3.12.3 và Node 22.23.5. Trình thông dịch lấy từ venv backend hiện có. Manifest lưu OS, RAM, SQLite, phiên bản gói, hash cấu hình, hash harness, source reference, local HEAD và danh sách untracked có liên quan. Mỗi JSON có lệnh đầy đủ và hash tracked diff của lần chạy. Không khẳng định tương đương tuyệt đối với G5 vì G5 là một lượt credential lịch sử và khác đường khởi tạo ứng dụng.

Lệnh đo chính thức, chạy riêng cho từng tên output mới:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .local/phase01-backend/bin/python \
  -m scripts.measure_showcase --out eval/evidence/g6-b-showcase/g6-b-persona-run-01.json \
  --reference g6-b-candidate --auth-mode persona
```

Baseline dùng `--reference g6-a-v2-2dff9d3`, tên tệp `g6-a-persona-run-01.json`. Cả hai mốc dùng `--auth-mode credential` cho lượt cross-check riêng. [Manifest](../../eval/evidence/g6-b-showcase/manifest.json)

## C. Kết quả profiling

Probe ngoài các lượt đo chính thức bọc các giai đoạn bằng `perf_counter`, lấy một lượt `cProfile` ở luồng Battle và đo độ trễ event loop bằng timer 10 ms. Probe ghi hash phản hồi đã chuẩn hóa và có chế độ phát sinh quote → confirm → cancel khi Battle đang chạy. Trace thô và pstats nằm trong thư mục làm việc cục bộ bị Git bỏ qua.

| Khu vực | Quan sát | Nguyên nhân | Tác động | Thay đổi xem xét | Rủi ro | Ưu tiên |
|---|---|---|---|---|---|---|
| Battle trace | 8,67 s trong 15,23 s tổng thời gian sáu lượt mô phỏng có probe đọc/ghi (57%). Collector thuần dùng 0,57 s, full physics snapshot dùng 2,10 s | Sao chép booking và trạng thái lồng nhau theo từng phút. Dựng full physics snapshot để đọc một trường SOC | Tăng CPU và thời gian Live tranh quyền chạy Python | Thu hẹp dữ liệu đưa vào mỗi frame. Đọc trực tiếp SOC từ cùng nguồn ground truth | Kiểm hash cả trace, cấu hình và KPI | 1 |
| Live khi Battle chạy | G6-A 60,51 ms P95 so với 4,04 ms riêng. Probe đọc/ghi có loop lag P95 11,45 ms (timer 10 ms, 908 mẫu). Cùng 2 SQL/đọc trạm | Trace chạy nhiều Python trong thread cùng process. Tranh GIL là giả thuyết từ profile deepcopy, timer và probe nhường thread | Tác động đọc trạm và thao tác đặt/huỷ | Đo lại sau khi bỏ phần trace dư, rồi đánh giá nhu cầu điều phối thread | Tránh đụng clock, DB, admission hoặc event delivery | 1 |
| Booking | P50 quote/confirm/cancel 33,29/106,94/47,08 ms. Probe đo lần lượt 3/37/21 SQL và 0,107/1,365/0,721 ms cursor wall | Cursor timings chưa giải thích chi phí toàn bộ booking. Confirm/cancel còn chạy admission hoặc replan và ghi bền | Cao hơn đọc thường, thấp hơn khi Battle tranh CPU | Giữ nguyên đường giao dịch trong lượt tối ưu trace | Cao nếu điều chỉnh rollback, ownership hoặc replan | 2 |
| Chuẩn bị Battle | Sinh workload khoảng 0,4 ms/lần. Hai policy trung bình ~2,15 s (B0) và ~2,93 s (M3a) trong probe đọc/ghi | Vòng chạy mô phỏng và trace chiếm phần lớn thời gian quan sát | Chia sẻ config hoặc workload khởi tạo ít lợi ích | Giữ hai lượt chạy tuần tự và bản sao đầu vào riêng | Cô lập runtime | 3 |
| Frontend | Đã kiểm đường Live WebSocket → adapter → `InteractiveShowcase` → 3D và đường Battle. Sandbox chặn local TCP, Windows interop từ WSL lỗi khi mở vsock | Chưa có số liệu browser | Chưa định lượng | Không sửa frontend theo giả thuyết | UX, freshness, reconnect | NOT_RUN |

Trong probe tách giai đoạn không kèm ghi Live, sinh workload dùng 2,3 ms cho 6 lượt (0,34–0,43 ms/lượt), kiểm revision 16–19 ms/Battle. Response validation + serialization mất 176–202 ms cho khoảng 9,70 MB JSON. FastAPI đang dùng đường mã hóa JSON trực tiếp qua Pydantic. Số liệu này thấp hơn phần trace readback (~2,75 s trên mỗi cặp policy trong cùng probe). Profile một Battle warm-up ghi nhận 4,76 s cumulative ở `copy.deepcopy` dưới cProfile. Dùng số đó để xác định nguồn chi phí, còn 57% là từ probe với đồng hồ tường.

Probe thời gian cho thấy phần sinh workload, kiểm revision và khởi tạo nhỏ so với hai vòng mô phỏng. Solver vẫn có executor riêng một thread. Profiling này chưa tách riêng thời gian chờ hàng đợi solver khỏi chi phí gọi solver, hoặc thời gian CPU trong SQLite khỏi thời gian thread chờ được lập lịch. Không có bằng chứng đủ để đổi thread pool, DB lock hay thuật toán.

## D. Quyết định tối ưu

`simulation_service._observe_frame` nhận một `StationState` mới cho từng phút và giao snapshot đó cho observer. Phút 0 vẫn nhận toàn bộ booking để ghi provenance. Các phút sau nhận bản sao booking của xe xuất hiện trong frame, bao gồm xe đang xếp hàng. Event vẫn có bản sao tách biệt. `HybridStation.ground_truth_soc` đọc adapter vật lý dưới lock, chỉ cho các ID đó. Phép làm tròn phần SOC tới 9 chữ số rồi nhân 100 giữ đúng quy ước trace cũ. Phần đọc này không dùng trong lập kế hoạch.

Hai tệp production: `src/services/simulation_service.py` và `src/simulator/hybrid_station.py`. Probe không kèm ghi Live, cùng số frame (8.646), giảm thời gian readback gồm collector từ 8,25 s xuống 1,87 s. Response validation + serialization vẫn khoảng 170–176 ms và payload khoảng 9,70 MB. Kiểm thử tập trung Battle API, collector và strict incidents đạt 14/14. Duy trì hai lượt độc lập theo cùng thứ tự và giữ phương pháp đo G6-A v2.

## E. So sánh hiệu suất

Số liệu chính thức lấy từ các lượt độc lập trong [manifest](../../eval/evidence/g6-b-showcase/manifest.json). Công thức phần trăm cải thiện độ trễ là `100 × (G6-A − G6-B) / G6-A`. Dùng trung vị các bản tóm tắt theo lượt, với khoảng min–max để thể hiện độ biến động. Bảng đầy đủ có số mẫu, p50/P95 hoặc `null` theo harness cho startup, auth, booking, WebSocket, simulator, Battle, mock chat, CPU, RSS và SQL. [Đối chứng đầy đủ](../../eval/evidence/g6-b-showcase/comparison.md)

| Metric | G5 credential lịch sử | G6-A v2 persona | G6-B persona | Delta | Diễn giải |
|---|---:|---:|---:|---:|---|
| Station P95 khi Battle | 44,34 ms | 60,51 ms [46,68–90,87] | 45,15 ms [36,88–72,54] | −15,36 ms (−25,4%) | 40–43 → 25–27 mẫu/lượt. Độ trễ giảm, thấp hơn mục tiêu 30% đã đặt |
| Station p50 khi Battle | 24,21 ms | 27,33 ms [25,62–28,41] | 21,25 ms [17,81–23,53] | −6,08 ms (−22,2%) | Trung vị từng lượt cải thiện nhất quán |
| Battle wall p50 | 4,60 s | 4,75 s [4,51–5,00] | 2,69 s [2,66–2,89] | −2,06 s (−43,4%) | 2 mẫu/lượt, P95 `null` |
| Quote / confirm / cancel p50 | 32,60 / 106,23 / 45,06 ms | 33,29 / 106,94 / 47,08 ms | 32,77 / 105,95 / 46,00 ms | −1,6% / −0,9% / −2,3% | 8 mẫu/metric/lượt. Không quy mức dao động nhỏ cho bản vá |

Lượt credential riêng ghi P95 station trong Battle 73,09 → 49,66 ms (−32,1%) và p50 Battle 4,45 → 2,74 s. Mỗi mốc chỉ có một phiên credential. `credential_login` và `persona_session` được báo cáo riêng.

Mock chat chính thức có p50 +0,50 ms (+10,7%) và P95 +0,87 ms (+16,2%), với 5 mẫu/lượt. Khoảng giữa các lượt của ứng viên nằm trong khoảng baseline. Probe cô lập theo thứ tự A/B/B/A, mỗi lượt 35 mẫu sau 2 warm-up, ghi p50/P95 lần lượt 4,42/5,88, 6,01/7,99, 5,11/5,73, 5,22/6,12 ms. Cặp thứ hai đảo chiều so với cặp đầu. Chat nằm trước Battle trong workload, luôn 1 statement/request, 0 remote calls và 0 tool calls. Mã thay đổi chỉ chạy khi có trace Battle. Kết quả không tái lập mức chậm theo cùng một chiều. [Diagnostics](../../eval/evidence/g6-b-showcase/diagnostics.json)

## F. Battle, độ phản hồi Live và cách ly

Battle vẫn chạy theo yêu cầu Operator. Hai policy chạy tuần tự trên hai memory runtime và trạng thái mô phỏng riêng. Bản vá chỉ đọc giá trị từ simulator của lượt đang chạy. Quy trình admission lock, chọn cấu hình theo catalog, checks workload chung, clock hold, SQL và WebSocket Live vẫn theo đường chạy hiện hành. Test Battle API kiểm quyền, admission và readback sau khi chạy, còn probe tương tác kiểm quote, confirm và cancel với Battle đang hoạt động.

Probe ghi Live trong lúc Battle đo p50 quote 180,39 → 138,36 ms, confirm 545,78 → 523,25 ms và cancel 306,79 → 148,49 ms. Mỗi operation có 3 mẫu ở từng mốc nên P95 là `null`. P95 đọc trạm trong probe có ghi dao động 130,97 → 284,63 ms. Vì Battle kết thúc sớm hơn, ngưỡng P95 lấy mẫu lớn thứ ba trong 41 mẫu baseline và lớn thứ hai trong 23 mẫu ứng viên. Hai giá trị lớn nhất lần lượt 545,20/330,58 và 547,59/284,63 ms. Do đó hai lượt này cho thấy spike đọc vẫn có thể xuất hiện khi trùng với ghi, với peak tương tự. Kết quả mục tiêu chính dùng workload đọc trong Battle đã cố định từ G5. [Diagnostics](../../eval/evidence/g6-b-showcase/diagnostics.json)

## G. Frontend

`NOT_RUN` cho profiling browser. Linux trong phiên làm việc thiếu trình duyệt tương thích. Thử Windows interop từ WSL thất bại ở vsock và sandbox chặn socket TCP loopback. Đã rà đường REST khởi tạo và WebSocket trong `liveAdapter.ts`, cập nhật snapshot và layout trong `InteractiveShowcase.tsx`, lifecycle WebGL trong `StationSceneViewport.tsx`, polling của các tab và xử lý dữ liệu trong `BattleModeModal.tsx`. Adapter giữ một socket chính và renderer đã tái sử dụng layout có cùng chữ ký. Kiểm tra tĩnh chưa định lượng chi phí render hoặc parse payload đủ để biện minh cho một bản vá frontend. Số liệu FPS, long task, heap, thời gian usable và tần suất React render chưa có.

## H. CPU, bộ nhớ và SQLite

Số liệu CPU và peak RSS đo toàn tiến trình harness. CPU tính sau giai đoạn import đã được tách thành metric riêng. SQL instrumentation đo số statement và thời gian cursor, với SQL WAL mới mỗi lần. CPU trung vị giảm 18,04 → 11,43 s (−36,6%), elapsed 19,02 → 12,44 s (−34,6%), peak RSS 364.140 → 364.824 KiB (+0,2%). G6-B không đưa thêm worker. Statement count vẫn 2 cho station khi Battle, 3/37/21 cho quote/confirm/cancel. Cursor wall của station khi Battle giảm p50 6,58 → 4,56 ms, trong khi p95 vẫn biến động theo lượt. Thông lượng bước mô phỏng đo được 28.435 → 32.844 phút mô phỏng/s (+15,5%). Đường đo bước dùng bản fork và chạy trước Battle nên dao động này không quy cho bản vá trace. [Số liệu CPU, bộ nhớ và DB](../../eval/evidence/g6-b-showcase/comparison.md)

## I. Tương đương chức năng và mô phỏng

Đối chiếu SHA-256 trên toàn bộ payload HTTP Battle đã parse JSON. Chỉ loại giá trị được sinh theo lần chạy `replanP95Seconds`, `runId`, thông tin revision và `eventId`. Hash giữ scenario, seed, tariff/config/workload fingerprint, policy, toàn bộ frame và sự cố, kWh, chi phí, thời gian đợi, SLA và số vi phạm thực tế. Mỗi kịch bản cho cùng một hash tại cả hai mốc. Với `hybrid_evening`, ba lần chạy có probe đọc và ba lần chạy có probe ghi đều cho hash `7f9a5135b0222d0768a26dd2c5ab9210c1ca59568fe07377b2a54894a864007e`. Với `hybrid_power_drop`, ba lần chạy mỗi mốc cho hash `bd460c5f2d8041e4ac2095c72a5d3d2630f45c7ac73f060f0d686a4d355ff7f3`. Hai policy áp đủ bốn sự cố trong kịch bản thứ hai và ghi nhận 0 applied constraint violations ở cả hai kịch bản. [Diagnostics, hash và KPI](../../eval/evidence/g6-b-showcase/diagnostics.json)

## J. Kiểm chứng

Kiểm thử tập trung: `python -m pytest tests/test_api/test_demo_battle_api.py tests/test_services/test_demo_trace_service.py tests/test_services/test_strict_incidents.py -q --tb=short` đạt 14/14 (9,69 s). Phiên asyncio mặc định trong sandbox bị treo trong lúc chờ worker AnyIO. Ca tối giản tái hiện được lỗi môi trường, do đó chạy kiểm thử ngoài sandbox bằng cùng backend venv. Harness chính thức dùng uvloop và chạy được trong sandbox.

| Cổng | Lệnh hoặc môi trường | Kết quả |
|---|---|---|
| Backend | Backend venv, `python -m pytest tests/ -q --tb=short` | **PASS 1108/1108**, 185,70 s |
| AI-1 | Backend venv, `python -m pytest eval/tests/test_ai1_g4_evaluation.py -q --tb=short` | **PASS 6/6**, 29,07 s |
| Minimal simulator | Simulator venv, `python -m pytest src/simulator/tests -q --tb=short -p no:cacheprovider` | **PASS 180/180**, 11,58 s |
| Ruff | `ruff check` và `ruff format --check` cho `src/ tests/ eval/ai1/run_g4_eval.py scripts/measure_showcase.py` | **PASS**, 265 tệp đã đúng format |
| Frontend | `npm run lint`, `npm run typecheck`, `npm run test` | **PASS**, 22 tệp test, **107/107** |
| Frontend build mặc định | `npm run build`, Next.js 16.4.6 Turbopack | **PASS 18/18** theo Independent Reviewer trên mirror G6-B v1. Phiên Codex triển khai gặp `Operation not permitted` khi PostCSS worker bind cổng |
| Contract | `python scripts/export_openapi.py --check`, `npm run gen:api` | **PASS**, OpenAPI và TS schema khớp SHA-256 đầu vào |
| Docs và Git | `python scripts/check_docs.py`, `git diff --check`, `git status --short`, `git diff --stat` | **PASS**, 50 tệp Markdown và 131 liên kết qua docs checker, delta nằm trong phạm vi |
| Browser, LLM thật, Docker | Browser xem §G. Mock LLM phục vụ benchmark, thay đổi chỉ trong trace Battle | **NOT_RUN** |

Log kiểm chứng và probe chi tiết ở `.local/g6-b/`. Log build dẫn tới panic log trong `/tmp/`. Backend/AI-1 có cảnh báo deprecation từ plugin pytest đã cài, các suite vẫn đạt.

**Nghiệm thu độc lập do Human chuyển giao:** backend 1108/1108, AI-1 6/6, simulator minimal 180/180, frontend 107/107, Turbopack mặc định 18/18 route, Ruff/OpenAPI/TypeScript schema đạt. Đối chiếu 12 SHA-256 JSON và 582 metric summary đạt. Full normalized Battle trace parity đạt ở `hybrid_evening` và `hybrid_power_drop` với B0/M2b/M3a/M3b, zero applied constraint violations. Ghi nhận tại G6-C.1 theo mốc mirror đã nghiệm thu.

## K. Các thử nghiệm loại bỏ

- Thử nhường luồng xử lý bằng `sleep(0)` mỗi frame hoặc mỗi bốn frame trong probe, chưa đưa vào production. P95 loop lag giảm từ 8,98 ms xuống khoảng 2,77–4,35 ms theo probe tương ứng, nhưng P95 đọc trạm còn dao động 30,77–91,23 ms giữa các lượt và Battle từ 2,87 s lên 3,07–3,63 s. Giữ bản vá tối giản.
- Không triển khai process pool. CPU chủ yếu tiêu vào dựng trace và phép đo decomposition xác nhận chi phí giảm mạnh sau bản vá đọc dữ liệu. Pool thêm lifecycle, bộ nhớ tiến trình và truyền dữ liệu cỡ nhiều MB trong khi chưa có đối chứng chứng minh lợi ích.
- Không sửa transaction booking. SQL cursor timing nhỏ so với tổng thời gian và chưa chỉ ra thay đổi an toàn nào có tác động tương đương.
- Không đổi serializer hoặc chuyển trace sang định dạng khác. FastAPI đã mã hóa JSON qua Pydantic. Chưa có bằng chứng một bản vá serializer nhỏ giảm P95 mà vẫn giữ contract.

## L. Giới hạn

ASGI in-process và mock LLM. Probe bổ sung có overhead và đồng hồ Live dùng hold như workload chuẩn, nên chỉ định lượng xử lý tương tác trong điều kiện đó. Các mẫu đọc trạm trong Battle được lấy khoảng 5 Hz. Battle ngắn hơn cho ít mẫu hơn, làm P95 dễ chịu ảnh hưởng bởi các lần trùng lúc trả payload hoặc hệ điều hành lên lịch. Chưa dùng các số liệu để cam kết SLA, đánh giá provider LLM thật, GPU hoặc browser, hay nghiệm thu triển khai công khai.

## M. Phạm vi và gate tiếp theo

Mã thực thi thuật toán, phương trình vật lý, đường cong sạc, Guard, AI-1/AI-4, schema API, frontend, config, dependency và CI nằm ngoài delta G6-B. SHA-256 G5 và 5 + 1 JSON G6-A đã đối chiếu lại với manifest. Hai tệp production đổi giữa các mốc, cùng báo cáo, handoff và thư mục bằng chứng được yêu cầu.

Independent Reviewer đã nghiệm thu G6-B v1 sau khi xác minh build mặc định. Human đã mở G6-C.1. Xem quyết định tiếp theo trong [HANDOFF](HANDOFF.md).
