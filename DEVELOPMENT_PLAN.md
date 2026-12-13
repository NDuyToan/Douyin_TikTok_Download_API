# Kế hoạch nâng cấp v5.2.0

Nhánh codex/douyin-research từ f8333fe. FastAPI xác thực, PostgreSQL lưu task và archive, Redis chuyển task cho worker. FetchService điều phối identity và tốc độ. Go Downloader ghi media. Console React sử dụng React Query, DataTable và bộ lọc qua URL.

1. Giữ Backfill giới hạn cho client cũ. Thêm điều khiển kênh Douyin trong Library. Worker xử lý từng nhóm trang và đưa việc tiếp theo về cuối hàng đợi. Lưu cursor cùng giao dịch với bài viết. Kiểm tra dừng, lỗi, cursor lặp và cập nhật từ đầu đến vùng đã thu thập.
2. Migration cộng thêm checkpoint và năm bộ đếm nullable. Khởi tạo từ snapshot sẵn có. Dùng upsert hiện tại để giữ số liệu khi payload thiếu. Không đọc detail để điền số liệu.
3. Dùng chung bộ lọc và keyset cho danh sách, chọn tất cả và xuất dữ liệu. Kiểm tra hai chiều, đồng hạng, NULL, ngày đăng, tải trùng và CSV an toàn.
4. Chạy kiểm tra Python, web và migration. Chuẩn bị quy trình backup, build AMD64, kiểm tra và rollback. Chỉ triển khai khi được xác nhận.
