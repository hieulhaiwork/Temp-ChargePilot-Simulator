# Thuật toán admission và commit

## 1. Đồng hồ quyết định và pre-check

Mỗi attempt lưu `ingress_at` khi C-10 RECEIVED và lấy `decided_at` từ clock domain của lệnh. Với
QUOTE, CONFIRM và MODIFY có đổi `requested_arrival`, kiểm tại chính `decided_at`:

```text
RESERVATION:
  arrival < decided_at                         -> INFEASIBLE(POLICY, POLICY_ARRIVAL_IN_PAST)
  arrival - decided_at < 15 minutes           -> INFEASIBLE(POLICY, POLICY_LEAD_TOO_SHORT)
  arrival - decided_at > 720 minutes          -> INFEASIBLE(POLICY, POLICY_HORIZON_EXCEEDED)
WALK_IN:
  bỏ ba check trên
mọi mode:
  arrival < soc_deadline <= planned_departure
  planned_departure - nominal_start_frozen <= max_dwell[zone]
```

Biên `+15m`, `+720m`, dwell AC 840m và DC 180m đều hợp lệ. P-HZ chỉ phụ thuộc arrival, không phụ
thuộc soc deadline hay MPC `horizon_hours`. Policy thiếu → INDETERMINATE(POLICY_MISSING), policy
loader sai → fail startup; không có code default/clamp.

## 2. Chuẩn bị snapshot ngoài khóa

1. Ghi RECEIVED bền vững trước xử lý.
2. Đọc ledger snapshot và LEDGER committed sequence trong một read transaction nhất quán.
3. Xác định `Comp(r) = C_tau union {r}` theo zone/claim/occupancy liên quan; reservation hết grace
   nhưng release chưa ghi vẫn thuộc tập và tạo RELEASE_PENDING.
4. Bắt runtime áp dụng đến `snapshot.committed_watermark` với deadline nằm trong budget lần thử.
   `runtime_applied_sequence < committed_watermark` khi hết chờ → INDETERMINATE(RUNTIME_LAG).
5. Chụp `EvaluationSnapshot` và fingerprint. Từ đây C-03 chỉ dùng snapshot/fork bất biến.

Không lấy `booking_lock`, runtime `lock`, transaction ghi hay advisory/site lock trong bước rollout.
Lock chỉ xuất hiện ở CAS transaction ngắn tại §5.

## 3. Oracle ba vùng và P-TWO-SIDED

Pipeline cho một snapshot:

```text
0 policy/precondition screens
1 optimistic relaxation + certificate producer
2 independent certificate verifier
3 robust rollout/witness producer
4b rerun heuristic with W_on to classify ROBUST_GAP vs RELAXATION_GAP
5 validate all commitments + reservation port-ready clause
6 normalize verdict + alternatives
```

### Vùng 1 — certified INFEASIBLE

Chỉ khi optimistic relaxation bất khả. Certificate producer tạo một trong
`POLICY_RULE`, `VEHICLE_ALONE`, `CONNECTOR_SCREEN`, `ON_TIME_RELAXATION`; verifier độc lập dựng lại
input từ snapshot canonical và kiểm digest/kết luận. Verifier fail/timeout →
INDETERMINATE(SOLVER_UNCERTAIN), không INFEASIBLE.

### Vùng 2 — INDETERMINATE

Optimistic pass nhưng robust không tạo được witness: `ROBUST_GAP`, `RELAXATION_GAP`, timeout,
solver uncertain, horizon censored, evidence/policy gap hoặc pending ảnh hưởng `Comp(r)`. Approval
pending chỉ không ảnh hưởng candidate khi chứng minh được nó nằm ngoài `Comp(r)` và không đổi power,
port hay occupancy của component.

### Vùng 3 — FEASIBLE

Robust rollout tạo witness cho candidate và mọi commitment trong `Comp(r)`, sau đó bước 5 xác minh:

- energy/target trước `soc_deadline` dưới các giá trị bi quan;
- connector/zone tương thích và một lần cắm;
- reservation port-ready: `plugged_at_i <= theta_i + b_move`;
- consent: planned start đã thỏa thuận không dời, mọi tối ưu thường nằm trong scope;
- runtime/ledger sequence và fingerprint vẫn là snapshot đã đánh giá.

Thiếu bất kỳ evidence nào → INDETERMINATE, không FEASIBLE.

### Quy tắc two-sided cụ thể

| Bất định | Phía optimistic để chứng minh INFEASIBLE | Phía pessimistic để chứng minh FEASIBLE | Khoảng giữa |
|---|---|---|---|
| xe overstay | xe rời ngay | tiếp tục chiếm tới evidence/biên bảo thủ | OVERSTAY_UNCERTAIN |
| DC F14/chưa khóa occupancy model | giả định giải phóng thuận lợi | không hứa connector mới | DC_OCCUPANCY_MODEL |
| grid 15 phút | làm tròn ra ngoài cửa sổ | làm tròn vào trong cửa sổ | SOLVER_UNCERTAIN |
| presence unknown | coi không chiếm khi screen infeasible | coi có chiếm khi witness | PRESENCE_UNKNOWN |
| sai số solver | bound có lợi cho khả thi | bound bất lợi cho khả thi | SOLVER_UNCERTAIN |

Do G1 đã khóa Model B nhưng chưa có quyết định kỹ thuật DC occupancy OFO-11 trong W0, F03 không phát
INFEASIBLE(CONNECTOR) chỉ từ screen DC; dùng DC_OCCUPANCY_MODEL trừ khi có chứng chỉ vật lý loại khác
không phụ thuộc giả định đó.

## 4. Horizon rollout

`H_adm = max_i(max(soc_deadline_i, reserved_interval.end_i))` trên `Comp(r)`, tính trực tiếp và không
cắt theo MPC horizon. Nếu engine không thể mô phỏng tới H_adm trong giới hạn đã chứng minh, trả
INDETERMINATE(HORIZON_CENSORED). `horizon_hours`/`LPConfig.horizon_minutes` không tham gia pre-check.

Mỗi lần thử có deadline 800 ms. Sau lỗi snapshot/runtime có thể retry tối đa 2 lần, nhưng deadline
tổng 2400 ms là tuyệt đối. Timeout tại bất kỳ lớp nào trả INDETERMINATE(TIMEOUT) với alternative an
toàn; không tái sử dụng rollout dở dang làm witness.

## 5. CAS và transaction ngắn

Sau khi C-03 trả kết quả, command mở một site-scoped transaction:

1. khóa row site/version và quote/booking cần sửa theo thứ tự cố định;
2. đọc lại state version, committed watermark, policy ref, terms hash, runtime epoch, pending flags và
   fingerprint material;
3. so sánh với token; compare và write nằm trong **cùng critical section**;
4. nếu lệch: rollback/nhả lock, phân loại tightening/loosening và retry ngoài lock; hết retry →
   INDETERMINATE(SNAPSHOT_STALE);
5. confirm: kiểm TTL/terms ack và conditional consume quote;
6. confirm/modify/walk-in: gọi `CommandLedger.commit_terms`, ghi claim/projection/ledger;
7. ghi RESULT và mọi TRANSITION trong cùng transaction qua C-10.

Không gọi C-03, runtime catch-up, solver, fork hay alternative generator trong transaction này.
Mutation ledger chỉ bật khi writer gate X-11 đã pass; gate fail → LEDGER_UNSAFE, không fallback writer.

## 6. Luồng lệnh

### Quote

`RECEIVED → precheck/snapshot → C-03 → persist Quote + RESULT`. Persist quote là segment
`quote_persist`; không claim, không reservation. Quote hết TTL vẫn bất biến để audit.

### Confirm

`RECEIVED → load quote → check TTL/ack → precheck with new decision clock → fresh C-03 → CAS consume
+ commit`. Quote verdict cũ chỉ là audit; ledger/power thay đổi luôn được revalidate. Power limit đổi
giữa evaluate và commit làm CAS fail, không bao giờ “commit FEASIBLE rồi breach”.

### Modify

Snapshot logic thay old bằng new trước khi tính component. Nếu arrival đổi, chạy lại horizon/lead ở
clock modify. CAS kiểm `expected_revision`; mọi failure để nguyên old terms/revision/claim.

### Walk-in

Walk-in vật lý có thể vào queue mà chưa có commitment. Chỉ outcome có robust witness mới tạo claim
cam kết. Physical occupancy có evidence luôn được đưa vào planning bất kể obligation.

## 7. Consent và tình huống khẩn cấp

`planned_start_frozen` được chốt tại confirm và không đổi khi replan/modify. Điều chỉnh chi phí hoặc
throughput phải nằm trong `max_start_delay`/power consent. Quá tải lưới/tủ, lỗi connector hoặc sự cố
an toàn được cắt/giảm ngay dù vượt consent, nhưng phải có BreachReport; không lệnh nào tự yêu cầu dời
xe hay ép rút. Breach hiện hữu không được che bởi một witness mới: nếu không chứng minh non-degradation
cho mọi commitment thì INDETERMINATE(SAFETY_PENDING).

## 8. Alternative an toàn

Mọi non-FEASIBLE có ít nhất một alternative khác request gốc. Thứ tự ưu tiên: thời điểm khác trong
policy, target thấp hơn vẫn > current SOC, hoặc mô tả chờ/retry khi chưa đủ evidence. JOIN_QUEUE không
được trình bày như commitment; nếu dùng cho reservation thì request alternative phải đổi mode thành
WALK_IN, còn request đã là WALK_IN phải chọn một alternative khác. Generator chạy sau verdict, vẫn
trong total budget; nếu không thể dựng request hợp lệ, dùng OTHER_TIME mô tả-only và nói rõ cần quote
lại.

