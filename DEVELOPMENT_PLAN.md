# Kế hoạch nâng cấp v5.2.0

Nhánh codex/douyin-research từ f8333fe. FastAPI xác thực, PostgreSQL lưu task và archive, Redis chuyển task cho worker. FetchService điều phối identity và tốc độ. Go Downloader ghi media. Console React sử dụng React Query, DataTable và bộ lọc qua URL.

1. Giữ Backfill giới hạn cho client cũ. Thêm điều khiển kênh Douyin trong Library. Worker xử lý từng nhóm trang và đưa việc tiếp theo về cuối hàng đợi. Lưu cursor cùng giao dịch với bài viết. Kiểm tra dừng, lỗi, cursor lặp và cập nhật từ đầu đến vùng đã thu thập.
2. Migration cộng thêm checkpoint và năm bộ đếm nullable. Khởi tạo từ snapshot sẵn có. Dùng upsert hiện tại để giữ số liệu khi payload thiếu. Không đọc detail để điền số liệu.
3. Dùng chung bộ lọc và keyset cho danh sách, chọn tất cả và xuất dữ liệu. Kiểm tra hai chiều, đồng hạng, NULL, ngày đăng, tải trùng và CSV an toàn.
4. Chạy kiểm tra Python, web và migration. Chuẩn bị quy trình backup, build AMD64, kiểm tra và rollback. Chỉ triển khai khi được xác nhận.

## Following · migration 0019

- Tái sử dụng Watchlist, hàng đợi và snapshots. Lưu con trỏ kiểm tra định kỳ riêng với Scan full history. Giới hạn một tác giả Douyin mỗi lượt điều phối.
- Tổ chức kênh theo danh mục, theo dõi trạng thái đã xem từng người dùng. Library dùng lại truy vấn lọc, phân trang, CSV và tải hàng loạt.
- Kiểm tra nhập trùng, trạng thái đã xem độc lập, dữ liệu lịch sử, tốc độ tăng tương tác và tiếp tục qua nhiều lượt. CI dùng dữ liệu giả trên PG17, giữ lịch cũ và scan tạm dừng khi nâng từ 0018, thử khôi phục và rollback trước khi publish. Chỉ triển khai khi được duyệt.

## Douyin Playlists

- Nhận URL collection, video hoặc kênh. Ưu tiên modal_id khi URL có cả vid. Tra cứu video trong chỉ mục và dữ liệu đã lưu trước khi dùng API Douyin.
- Dùng watchlist loại mix và feed_checkpoint của schema 0019. Quét tối đa 5 trang mỗi tác vụ, lưu tiến độ và chỉ thay danh sách sau trang cuối. Giới hạn 10.000 video và 1.000 trang.
- Giữ số tập từ Douyin hoặc tiêu đề. Nếu số tập thiếu hoặc trùng, cảnh báo và dùng vị trí nguồn. Tách thứ tự hiển thị khỏi thứ tự lưu, CSV và ZIP.
- Mặc định chỉ quét thủ công. Bật riêng lịch quét và tự lưu tập mới. Tái sử dụng hàng đợi, giới hạn dung lượng và chống tải trùng của Downloads.

## Xuất video đã lưu về máy tính

Downloads lấy danh sách ID theo bộ lọc, Library dùng các cặp nền tảng và ID bài đăng. API kiểm tra tệp thật theo từng nhóm 500 lựa chọn. Chỉ đọc media đã lưu, loại bản trùng theo nền tảng và bài đăng. Dùng lại bộ tạo ZIP của Playlists. Mỗi ZIP độc lập chứa tối đa 100 video, đặt ngưỡng chia theo dung lượng media 1 GiB, luôn giữ ảnh bìa đi cùng video. Trình duyệt hỗ trợ chọn thư mục ghi tuần tự và có thể dừng. Các trình duyệt khác dùng liên kết tải từng phần.
