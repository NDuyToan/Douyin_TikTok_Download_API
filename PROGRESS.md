# Tiến độ nâng cấp Douyin v5.2.0

## Following · 0019

Bản Library 0018 đã được triển khai. Following đang ở nhánh codex/douyin-research, chưa triển khai VPS.

1. Vào Following → Follow channels in bulk. Dán tối đa 50 URL hồ sơ Douyin đầy đủ hoặc sec_user_id, mỗi dòng một kênh. Chọn một Category cho nhóm và bấm Follow. Lặp lại cho nhóm khác. Edit cho phép chuyển nhóm, đổi lịch hoặc độ sâu. Mỗi kênh thuộc tối đa một nhóm.
2. Mở New videos hoặc Videos theo nhóm hay từng kênh. NEW dành cho video có ngày đăng từ thời điểm bắt đầu theo dõi và chưa được tài khoản đánh dấu đã xem. Danh sách kênh và lịch dùng chung. Các video chưa biết ngày đăng vẫn ở Videos. Mark all read tác động đến toàn bộ phạm vi ghi trên hộp xác nhận.
3. Lịch mặc định của form nhập hàng loạt là 2 giờ. Refresh đưa kênh vào lượt kiểm tra kế tiếp. Mỗi lượt worker chọn tối đa một kênh Douyin, nên 10 kênh cần nhiều lượt. Lần đầu lấy trang đầu, các lần tiếp đi tới mốc cũ. Kênh cũ đặt 1 trang vẫn chỉ lấy trang đầu. Dùng Scan full history khi cần lịch sử.
4. Fastest growth xếp theo mức tăng lượt thích trung bình mỗi giờ giữa hai lần đo đầu và cuối trong 24 giờ gần nhất. Thiếu dữ liệu hiển thị dấu gạch. Không lấy thêm dữ liệu từ Douyin khi xem.
5. Đã thử Chrome với 10 kênh giả, PostgreSQL tạm, migration hai chiều và tiếp tục khi hết số trang. Kiểm tra CI trước khi triển khai. Chưa thử tải thực tế trên các kênh Douyin.

## Cách sử dụng

1. Đăng nhập bằng admin hoặc operator, mở Library → Collect a Douyin channel. Dán URL đầy đủ dạng `https://www.douyin.com/user/<sec_user_id>` hoặc mã sec_user_id. Chọn Open channel → Scan full history. Link rút gọn chưa được hỗ trợ trong form này.
2. Xem số trang và số bài đã xử lý. Pause dừng tại checkpoint đã commit. Resume tiếp tục từ đó. Đóng trình duyệt không dừng worker. Mở lại đúng kênh để điều khiển. Bấm tên tác giả để xem kết quả. Số bài đã xử lý có thể gồm bài ghim lặp, Library giữ một hàng cho mỗi cặp nền tảng và ID.
3. Sau lượt hoàn tất, Check for new posts đọc từ đầu tới bài cuối trang đầu của lần trước. Nếu bài mốc biến mất, worker đi tới cuối feed. Nếu kênh ghim lại bài mốc hoặc đổi thứ tự nhiều, quét toàn bộ để đối soát. Cập nhật này do người dùng kích hoạt. Watchlist vẫn dùng cho lịch định kỳ cũ.
4. Lọc theo tên hoặc bấm tác giả để lọc chính xác theo ID. Khoảng ngày đăng tính cả hai ngày theo giờ trình duyệt. Mở Engagement ranges, nhập ngưỡng rồi Search. Bấm tiêu đề cột để đổi chiều toàn tập. Dùng Columns để ẩn hiện, chọn 20/50/100 dòng. Dấu gạch ngang là chưa có số liệu, 0 là số được trả về. Chọn Kind → Video để loại bài ảnh.
5. Chọn từng dòng, chọn trang hoặc Select all matches. Lựa chọn tồn tại xuyên trang và bộ lọc cho tới khi bỏ chọn. Kiểm tra số đã chọn trước khi tải hoặc xóa. CSV xuất lựa chọn hiện tại, nếu chưa chọn sẽ xuất kết quả đã lọc. URL trong CSV là trang gốc bền vững. Khi nhập Excel, đặt content_id và author_uid là Text để bảo toàn ID dài.
6. Giữ trang mở khi gửi yêu cầu tải hàng loạt hoặc xuất CSV. Downloads cho biết kết quả thực tế của từng job. Đã lưu hoặc đang tải được bỏ qua khi tải hàng loạt. Mirror đã hết hạn hoặc thiếu có thể cần đọc lại bài. Cơ chế dọn media cũ vẫn hoạt động theo cấu hình 15 GiB.

## Đã thực hiện

- GET và POST `/api/v1/archive/channel` theo dõi và điều khiển thu thập. Mỗi task Backfill xử lý tối đa 5 trang rồi xếp tiếp vào hàng đợi, không giới hạn tổng số trang. Khóa hàng và mã lượt chạy ngăn task cũ ghi đè. Lưu bài và cursor cùng giao dịch. Tôn trọng scheduler, khoảng nghỉ mặc định 3 giây, tối thiểu 1 giây, retry lỗi kết nối tối đa 2 lần với thời gian chờ tăng dần. Lỗi đăng nhập, guest, giới hạn nền tảng hoặc cursor lặp sẽ tạm dừng. Chỉ lấy được nội dung mà Douyin trả cho tài khoản hiện tại.
- Migration thêm channel_scans, năm cột nullable và index lượt thích. Lấy snapshot video mới nhất đã có, giữ giá trị đã biết khi payload mới thiếu trường. Bài cũ không có snapshot có thể thiếu số liệu. Library không gọi detail để điền vào ô trống.
- API lọc và sắp xếp theo keyset với khóa phụ platform và content_id. Chọn toàn bộ chỉ đọc khóa theo nhóm tối đa 200. CSV dùng API export có kiểm tra quyền theo nhóm 500, UTF-8 BOM và chống công thức. Chọn toàn bộ hay xuất file lớn cần bộ nhớ trình duyệt tỷ lệ với số kết quả. Nếu dữ liệu thay đổi trong lúc đi qua nhiều trang, hãy làm mới và chọn lại sau khi thu thập xong.
- Giữ UI tiếng Anh và Trung hiện có, cùng Grid, drawer, bộ sưu tập, NDJSON, API Backfill cũ và luồng tải Go hiện có. Thêm script build và overlay AMD64 riêng. Không sửa giá trị cấu hình VPS.

## Kết quả kiểm tra

| Kiểm tra | Kết quả |
| --- | --- |
| Ruff check, format, mypy | Đạt |
| pytest tests/unit tests/replay | 3.485 đạt, dùng khóa ngẫu nhiên tạm |
| npm run verify | TypeScript, ESLint, i18n và Vite build đạt |
| uv build --wheel | Có migration 0018 và module channel_scans trong wheel |
| PostgreSQL 19 tạm qua Unix socket | Upgrade, downgrade, upgrade trên schema thử, giữ 75 hàng. Kiểm tra 12 khóa sắp xếp hai chiều, NULL, đồng hạng, lọc và FastAPI với xác thực thay thế |
| Worker trên PostgreSQL tạm | 43 trang với nguồn và queue thử, trang trùng, retry, chống chạy kép, pause/resume và cập nhật. Unit test thêm 80 trang |
| Chrome headless | Build thật và API thử. Kiểm tra mở kênh bằng ID, bắt đầu, tạm dừng, hiển thị Resume, lọc, sắp xếp, chọn toàn bộ và CSV. Đã sửa lỗi refresh lặp |
| Build script và hướng dẫn | Kiểm tra cú pháp Bash và YAML. Chưa chạy Docker |

## GitHub Actions và GHCR

- Workflow CI trên nhánh nghiên cứu chạy lint, unit, replay, frontend, integration và build image. Image đã build được chuyển qua artifact cho job GHCR sau khi các bước bắt buộc đạt. Không có bước SSH hay deploy.
- Runner đầu tiên đã xác nhận migration 0017 → 0018 với TimescaleDB trên PostgreSQL 17, Redis, API, worker, Go Downloader và frontend đã đóng gói. Bản tiếp theo bổ sung diễn tập backup và khôi phục trên runner. Xem kết quả chính xác theo SHA tại [Actions](https://github.com/NDuyToan/Douyin_TikTok_Download_API/actions).
- Script scripts/vps-release.py dùng đúng project dtk, chạy thủ công theo DEPLOY_VPS.md. Không có secrets VPS trong CI.
- Chưa kiểm thử Douyin bằng tài khoản thật, tải CDN thật hoặc xác minh file storage và ACL trên VPS. Không triển khai khi chưa có xác nhận.

## Thử phục hồi độc lập PG17

CI tạo dữ liệu giả lập cho ba hypertable và materialize hai continuous aggregate, sao lưu bằng pg_dump -Fc ở 0017 rồi chạy migration 0018. Script scripts/test-restore.py phục hồi bản 0017 vào container và volume tách biệt. CI kiểm tra dữ liệu đã materialize, đối chiếu nguồn vẫn ở 0018 rồi diễn tập rollback. Kết quả theo từng commit nằm trong job Image build. Bản backup thực tế chỉ được kiểm thử trên VPS khi chủ máy cho phép theo mục 5 của DEPLOY_VPS.md.

## Playlists

Đã thêm trang Playlists, nhận link kênh, video và collection. Có chọn tập, chọn khoảng, chọn trang, chọn tất cả, lưu trên máy chủ, tải ZIP đánh số, CSV, quét lại và lịch kiểm tra. Đã thêm kiểm thử parser, URL, ZIP và tích hợp lưu chỉ mục nhiều trang.

Cần đối chiếu với Douyin thật sau khi cập nhật VPS. Kiểm tra thứ tự đầu và cuối, tổng số tập, tải thử một khoảng nhỏ và giải nén. Chưa hỗ trợ link rút gọn. Trạng thái New biểu thị lần quét gần nhất. Các lượt tải tự động thất bại cần chọn lưu lại thủ công.

## Downloads và Library

Thêm Download to computer và Download all matches trong Downloads. Library dùng Download to computer với lựa chọn qua nhiều trang. Có xem trước dung lượng, chọn tên file, kèm ảnh bìa, tải ZIP hoặc MP4 và ghi nhận đã xuất. Dấu đã xuất lưu tối đa 10.000 bài gần nhất theo tài khoản trong trình duyệt. Tải qua liên kết cần xác nhận thủ công vì trình duyệt không báo cho trang biết khi ghi file xong. Chưa triển khai bản này lên VPS.
