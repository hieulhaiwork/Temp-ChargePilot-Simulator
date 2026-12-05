# Chính sách bảo mật

## Báo cáo lỗ hổng

Liên hệ riêng maintainer ChargePilot qua kênh liên hệ đã có với nhóm dự án. Gửi mô tả tác động, môi trường, file hoặc dòng liên quan và các bước tái hiện với dữ liệu đã redact. Tránh gửi báo cáo qua issue, PR công khai hoặc nhật ký AI.

## Khi phát hiện credential bị lộ

1. Thu hồi hoặc xoay credential tại nhà cung cấp ngay. Xóa giá trị khỏi tệp vẫn để lại bản sao trong lịch sử Git, clone và cache.
2. Cập nhật `.env` cục bộ, thay giá trị xuất hiện trong mã hoặc tài liệu bằng placeholder và báo riêng cho maintainer để xử lý các bản sao còn lại.
3. Giữ log và lịch sử theo [quy tắc dự án](../AGENTS.md). Việc xử lý lịch sử cần Human phê duyệt.

Giữ API key, mật khẩu, token, chuỗi kết nối DB và `AI_LOG_API_KEY` ngoài mã nguồn, tài liệu, phản hồi kiểm thử và hồ sơ chia sẻ.
