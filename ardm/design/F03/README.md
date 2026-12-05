# F03-DESIGN — Admission và vòng đời lệnh C-03/C-04

Trạng thái: **thiết kế triển khai cho G1 contract 1.0-g1**. Gói này là đầu vào bắt buộc của
`F03-IMPL`; nó không tự tuyên bố F03 đã được triển khai.

## 1. Phạm vi và thứ tự ưu tiên

Thiết kế này chỉ bao phủ C-03 và phần F03 của C-04: `quote`, `confirm`, `modify` và
`walk_in`. `cancel`/`check_in` dùng cùng command envelope nhưng hành vi vòng đời chi tiết thuộc
F04. Khi có khác biệt, thứ tự áp dụng là G1 contract + consolidated decisions → DAG G1 → W0-C1
→ W0-A1. Không tạo quyết định nghiệp vụ mới, không cần ADR mới.

Các giá trị G1 được khóa trong thiết kế:

- horizon 720 phút, lead 15 phút, biên bằng hợp lệ; walk-in miễn hai kiểm tra này;
- arrival grace cố định 15 phút, được đóng băng khi confirm và không co hồi tố;
- dwell AC 840 phút, DC 180 phút; departure grace AC 15 phút, DC 10 phút;
- quote TTL 300 giây, single-use, không giữ chỗ;
- mỗi lần admission tối đa 800 ms, tối đa 2 retry (3 lần thử), tổng tối đa 2400 ms;
- FEASIBLE chỉ khi có robust witness; optimistic relaxation bất khả mới được INFEASIBLE;
- planned start của consent đóng băng khi confirm, không reset khi replan;
- cancel/target reached không giải phóng physical occupancy.
- pilot không thu phí đặt, hủy, no-show hay overstay; ước tính tiền điện vẫn được giữ riêng.

## 2. Tài liệu trong gói

| File | Nội dung chuẩn |
|---|---|
| `CONTRACTS.md` | Kiểu C-03/C-04, bất biến validator, snapshot/fingerprint và mapping API |
| `ALGORITHM.md` | Pipeline two-sided, runtime catch-up, retry/CAS và transaction command |
| `VERIFICATION.md` | Truy vết F03-AC-01..10 và toàn bộ test ID/oracle được giao |
| `tests/test_ardm/test_design_contract.py` | Cổng tĩnh để phát hiện mất AC/test ID hoặc sai tuyên bố khóa |

## 3. Ranh giới thành phần

```text
resident API / Agent tool
        |
        v
Command ingress (C-10 RECEIVED, durable)
        |
        +--> policy pre-check + immutable EvaluationSnapshot
        |                     |
        |                     v
        |              C-03 AdmissionEngine
        |              (không giữ site lock)
        |                     |
        v                     v
quote store             AdmissionVerdict
        |                     |
        +----------+----------+
                   v
       short CAS transaction (site scoped)
       compare snapshot + consume quote + ledger mutation
       + C-10 RESULT/TRANSITION atomically
```

`AdmissionEngine` chỉ đọc snapshot bất biến và runtime fork. Nó không có khả năng ghi ledger,
consume quote hay giữ khóa site. Mọi commit đi qua `LedgerOutbox.execute/complete` và
`CommandLedger`; writer legacy `repository.save_booking`/`idempotency_keys` không nằm trên đường
ARDM.

## 4. Tương thích với baseline tại `b09b0f3`

Đây là bản đồ triển khai, không phải quyền sửa file cho node DESIGN.

| Seam hiện có | F03-IMPL phải làm | Không được làm |
|---|---|---|
| `src/models/ardm_contracts.py` | thêm enum/kiểu thuần dữ liệu theo `CONTRACTS.md`, chỉ additive | đổi nghĩa kiểu F01/F02 |
| `src/models/charging.py` | ánh xạ `ScheduleProposal.feasible := verdict == FEASIBLE`; giữ `certainty` như metadata | trả `feasible=True` cho CONDITIONAL |
| `src/services/admission.py` | bọc rollout hiện có bằng pipeline robust/relaxation, deadline và witness | gọi rollout dưới site lock |
| `src/services/runtime.py` | cung cấp runtime applied sequence và snapshot read-only | dùng `booking_version` trong RAM làm CAS đa worker |
| `src/services/ledger.py` | dùng snapshot/claim và mutation C-02 | viết projection ngoài ledger transaction |
| `src/services/ledger_outbox.py` | RECEIVED trước xử lý; RESULT + mutation cùng transaction | dùng idempotency legacy |
| `src/services/charging_service.py` | trở thành facade của command/application service mới | tiếp tục `remove_vehicle` khi cancel |
| `src/api/resident.py` | ánh xạ response C-03/C-04 và lỗi backend | tự suy diễn verdict hoặc policy |

## 5. Quy tắc fail-closed

Mọi timeout, thiếu witness, runtime chậm watermark, snapshot đổi, approval/safety pending tác động
`Comp(r)`, policy thiếu hoặc lỗi không phân loại được đều trả INDETERMINATE và ít nhất một phương án
an toàn. Không nhánh fallback nào được nâng lên FEASIBLE. INFEASIBLE PHYSICAL chỉ hợp lệ khi chứng
chỉ optimistic đã được verifier độc lập kiểm thành công.

