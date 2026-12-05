# Ma trận xác minh F03-DESIGN

## 1. Acceptance criteria

| AC | Thiết kế khóa | Oracle chính |
|---|---|---|
| F03-AC-01 | `feasible == (verdict == FEASIBLE)` ở API | CONDITIONAL/INDETERMINATE không thể feasible |
| F03-AC-02 | reason rỗng iff FEASIBLE; mọi non-FEASIBLE có alternative khác request | validator C-03 + digest request |
| F03-AC-03 | PHYSICAL INFEASIBLE cần dual/certificate verifier độc lập | verifier fail → SOLVER_UNCERTAIN |
| F03-AC-04 | two-sided cho overstay, DC F14, grid rounding | không false-INFEASIBLE |
| F03-AC-05 | bước 5 port-ready; 4b phân ROBUST_GAP/RELAXATION_GAP | policy gap không bị gọi infeasible |
| F03-AC-06 | horizon/lead tại quote, confirm, modify-arrival với decision clock | biên +15m/+720m pass |
| F03-AC-07 | C-03 ngoài site lock; compare+write cùng critical section | bounded retry → SNAPSHOT_STALE |
| F03-AC-08 | quote single-use; modify atomic | consumed và old revision/claim |
| F03-AC-09 | runtime applied sequence >= committed watermark | lag → wait/RUNTIME_LAG |
| F03-AC-10 | ADMISSION_E2E parent + 3 segment, tách KERNEL | span start/end/parent hợp lệ |

## 2. Test ID được giao

Mỗi test bên dưới thuộc F03-IMPL dù một số tên gate lịch sử là QG04–QG06.

| Test ID | Oracle bắt buộc |
|---|---|
| ARDM-QG03-T01 | FEASIBLE cần robust witness; reason rỗng |
| ARDM-QG03-T02 | INDETERMINATE không bao giờ map `feasible=True` |
| ARDM-QG03-T03 | mọi non-FEASIBLE có alternative khác request |
| ARDM-QG03-T04 | PHYSICAL INFEASIBLE chỉ sau verifier độc lập |
| ARDM-QG03-T05 | optimistic pass/robust fail → INDETERMINATE |
| ARDM-QG03-T06 | Comp(r) gồm candidate và mọi commitment liên quan |
| ARDM-QG03-T07 | policy/approval/safety pending tác động component → INDETERMINATE |
| ARDM-QG03-T08 | budget 800 ms/lần, tối đa 3 lần và 2400 ms tổng |
| ARDM-QG03-T09 | thiếu policy/evidence/witness không đi đường FEASIBLE |
| ARDM-QG03-T10 | H_adm tính trực tiếp, không cắt theo MPC horizon |
| ARDM-QG04-T01 | quote TTL 300 giây và không tạo claim |
| ARDM-QG04-T02 | conditional consume quote: lần hai QUOTE_CONSUMED |
| ARDM-QG04-T03 | confirm revalidate state/policy/material terms |
| ARDM-QG04-T04 | modify fail giữ old revision và claim |
| ARDM-QG04-T05 | idempotency conflict không thay RESULT gốc |
| ARDM-QG05-T01 | optimistic overstay giả định rời ngay trước khi kết luận infeasible |
| ARDM-QG05-T02 | pessimistic overstay giữ occupancy cho witness |
| ARDM-QG05-T03 | DC connector screen chưa đủ để phát INFEASIBLE |
| ARDM-QG05-T04 | grid rounding dùng hai hướng đúng mục đích |
| ARDM-QG05-T05 | bước 5 phát OCCUPANCY_POLICY_GAP khi port-ready fail |
| ARDM-QG06-T01 | CAS compare+write cùng site transaction |
| ARDM-QG06-T02 | rollout/solver không chạy khi giữ lock |
| ARDM-QG06-T03 | tightening đổi snapshot chạy lại từ bước 0 |
| ARDM-QG06-T04 | loosening vẫn chạy lại bước 5 |
| ARDM-QG06-T05 | cạn retry → SNAPSHOT_STALE, không REJECTED |
| ARDM-QG06-T06 | span ADMISSION_E2E có parent/3 segment và KERNEL riêng |
| ARDM-HZ2-T01 | cùng arrival, khác soc deadline → P-HZ cho cùng kết quả |
| ARDM-HZ5-T01 | policy horizon/lead/past tạo INFEASIBLE POLICY đúng code |
| ARDM-R5-HZ-B1 | tau+12h pass; tau+12h+1s POLICY_HORIZON_EXCEEDED |
| ARDM-R5-HZ-B2 | tau/tau+14m59s lead-too-short; +15m pass; tau-1s past |
| ARDM-R5-RC11 | power limit đổi trước confirm tx → revalidate/non-FEASIBLE; không commit rồi breach |
| ARDM-W0C-R2-01 | overstay: chỉ INFEASIBLE nếu xe rời ngay vẫn bất khả; ngược lại OVERSTAY_UNCERTAIN |
| ARDM-W0C-R2-02 | hai DC walk-in + xe thứ ba không INFEASIBLE(CONNECTOR) trước model khóa |
| ARDM-W0C-R2-03 | grid 15m, s_max 03:26 không false-INFEASIBLE do inward rounding |
| ARDM-W0C-R2-04 | rollout dùng port giữ cho reservation → OCCUPANCY_POLICY_GAP |
| ARDM-W0C-R2-06 | approval xuất hiện trong Comp(r) giữa evaluate/commit → reject CAS/re-evaluate |
| ARDM-W0C-CE5 | runtime lag → wait hoặc RUNTIME_LAG; không over-admission |
| ARDM-W0C-CE7 | modify arrival quá 12h → REJECTED(POLICY_HORIZON_EXCEEDED) |

## 3. Coverage horizon bổ sung từ AC-HZ

| AC-HZ | Test/kiểm tra F03 liên quan | Kỳ vọng |
|---|---|---|
| AC-HZ-1 | phụ thuộc F01 loader | 0/721 lỗi load, 720 hợp lệ |
| AC-HZ-2 | ARDM-HZ2-T01 | horizon không phụ thuộc T |
| AC-HZ-3 | targeted unit | MPC horizon và booking horizon độc lập hai chiều |
| AC-HZ-4 | model/static | 7 tham số ở đúng layer, không nhồi vào snapshot/ledger |
| AC-HZ-5 | HZ5 + R5-HZ-B1/B2 | code policy và biên đóng |
| AC-HZ-6 | integration F01/F03 | policy mới không hồi tố booking đã confirm |
| AC-HZ-7 | static repo check | không default horizon 24h/48h |

## 4. Invariant/event tests đi kèm implementation

- Mỗi attempt quote/confirm/modify/walk-in có đúng một RECEIVED và một RESULT, kể cả REJECTED /
  INDETERMINATE. Mutation ledger có đúng số TRANSITION tương ứng trong cùng transaction.
- Confirm success phải đồng thời consume quote, ghi ledger/claim/projection, RESULT và TRANSITION;
  injected failure ở từng điểm rollback toàn bộ.
- Runtime sequence test dùng hai counter độc lập: LEDGER committed sequence (int) và event-time
  completeness watermark (datetime), không cho so nhầm kiểu.
- Multi-worker test dùng DB constraint/CAS, không dựa `asyncio.Lock` hay `booking_version` trong RAM.
- API serialization test giữ `certainty` nhưng assert `feasible` duy nhất từ verdict.

## 5. Tiêu chí bàn giao F03-IMPL

F03-IMPL chưa được báo pass cho tới khi toàn bộ test ID §2 chạy thật trong runner cô lập và kết quả
được ghi. F03-DESIGN không chạy các test đó và không tự phê duyệt implementation.

