# Nâng cấp DTK 5.2.0 bằng image GHCR

Chỉ chạy sau khi chủ VPS đồng ý. GitHub Actions không SSH, không nhận thông tin đăng nhập VPS và không tự triển khai. Build nằm trên runner Linux AMD64. Chỉ thay API, worker và container migration chạy một lần. PostgreSQL 17/TimescaleDB, Redis và Go Downloader tiếp tục chạy. Không thay đổi proxy, ACL, thư mục media, giới hạn tài nguyên hay dự án khác.

## 1. Chuẩn bị

Chọn **SHA đầy đủ 40 ký tự** của run CI thành công trên nhánh `codex/douyin-research` tại [Actions](https://github.com/NDuyToan/Douyin_TikTok_Download_API/actions). Xác nhận job Publish tested AMD64 image thành công. Image là `ghcr.io/nduytoan/dtk-research:sha-<SHA>`. Không dùng latest.

Kết nối bằng `ssh -p 8686 ndtoan@TEN_MAY_CHU`. Các lệnh dưới chạy trên VPS Ubuntu 24.04 với Python 3.12, curl, Docker Compose v2, getfacl (gói acl), quyền sử dụng Docker local. Mở cửa sổ bảo trì, chặn yêu cầu mới tại lớp truy cập, chờ queue trống, tránh lịch watchlist sắp chạy. Giữ nguyên phiên Bash. Không chạy bằng root. Không cần git pull trên VPS.

```bash
set -euo pipefail
umask 077
cd /home/ndtoan/douyin-studio
read -rp 'Commit SHA đã duyệt: ' SHA
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || exit 1
TOOL="$PWD/vps-release-$SHA.py"
curl --proto '=https' -fsSL "https://raw.githubusercontent.com/NDuyToan/Douyin_TikTok_Download_API/$SHA/scripts/vps-release.py" -o "$TOOL"
python3 "$TOOL" check
```

Script dùng project `dtk`, thư mục `/home/ndtoan/douyin-studio/Douyin_TikTok_Download_API`, cả `docker/compose.yml` và `docker/compose.storage.yml`, profile downloader. Kiểm tra API chỉ bind 127.0.0.1:8000, mount downloads tại /var/lib/dtk/media (API đọc, downloader ghi), Redis 128 MiB, pool 3 + 2, downloader 1 × 2, database dtk, admin, cookie Douyin giải mã được, User Agent, không có proxy gắn với identity kiểm tra, media 15 GiB và 512 MiB/file. Không xác thực cookie với Douyin. Không in giá trị bí mật. Nếu thông số khác, kiểm tra lại cách khởi chạy hiện tại trước khi tiếp tục. Không chỉnh .env để vượt kiểm tra.

## 2. Nâng cấp lên Following

Nếu check báo DB 0018, dùng **upgrade** cho lần đầu lên 0019. Bản 0017 cũng có thể nâng trực tiếp. Chỉ dùng script và backup cùng phiên bản phát hành để rollback. Migration 0019 thêm category và feed_checkpoint vào watchlist cùng bảng following_reads. Không tự đưa tác giả trong Library vào lịch theo dõi.

```bash
python3 "$TOOL" upgrade "$SHA"
```

- Pull trước khi dừng dịch vụ, kiểm tra kiến trúc, nhãn commit và khoảng trống ít nhất ba lần dung lượng DB cộng 4 GiB. Nếu GHCR trả 401/403, dừng và kiểm tra quyền đọc package. Gói public không cần token VPS.
- Lưu ID release theo UTC. Giữ image cũ bằng tag cục bộ. Chỉ dừng api và worker. Yêu cầu queue SQL và Redis trống. Backup nằm trong `/home/ndtoan/douyin-studio/release-backups/<ID>`, quyền riêng của ndtoan. Có .env, docker/.env nếu tồn tại, hai Compose, ACL thư mục, thông tin đối chiếu, pg_dump custom và checksum SHA-256. Xác minh bằng pg_restore đọc danh mục và giải nén toàn bộ. Không đưa bản sao này lên Git hoặc gửi log cấu hình. Nên giữ thêm bản sao mã hóa ngoài VPS.
- Không sao chép hoặc xóa video. Script không thay đổi mount. Chính sách dọn media khi vượt ngưỡng vẫn áp dụng khi worker hoạt động.
- Chạy migrate 0017 → 0018 → 0019 hoặc 0018 → 0019, kiểm tra tài khoản, cookie, UA, settings, số bài và bản ghi tải trước khi khởi động lại. Kiểm tra image và health sau khởi động. Nếu lỗi, script cố chạy lại ứng dụng cũ khi queue và schema cho phép. Schema 0019 chỉ thêm bảng/cột/index, ứng dụng cũ có thể chạy trong lúc chờ quyết định phục hồi DB. Không tự ghi đè DB từ bản sao lưu.
- Trước khi mở lại truy cập, đăng nhập tài khoản cũ, xác nhận Library có dữ liệu, thử lọc và kiểm tra Downloads. Kiểm tra DB 0019, Following, danh sách kênh cũ và tiến trình quét đã tạm dừng. Chỉ thêm kênh khi sẵn sàng cho worker chạy.

## 3. Xác nhận bản sao hoặc rollback

Dùng ID đã in, ví dụ dạng YYYYMMDDTHHMMSSZ. Nếu mở phiên SSH khác, đặt lại TOOL trỏ tới file đã tải ở bước 1.

```bash
read -rp 'Release ID: ' ID
python3 "$TOOL" verify "$ID"
```

**Chỉ khi cần phục hồi cả DB và ứng dụng, sau khi xác nhận riêng.** Dữ liệu phát sinh sau backup sẽ nằm ở DB được giữ lại và không hiện trong DB khôi phục. Ngừng truy cập, chờ queue trống. Nếu .env hoặc Compose đã thay đổi ngoài script, đối chiếu và khôi phục đúng bản trong thư mục backup trước. Không tạo secret mới. Nếu schema vẫn là phiên bản trước nâng cấp thì chưa cần khôi phục DB từ dump.

```bash
python3 "$TOOL" rollback "$ID" --restore-database
```

Script kiểm tra checksum và image cũ, tạo DB mới cùng instance bằng template0, chạy timescaledb_pre_restore, pg_restore với dừng ngay khi lỗi và timescaledb_post_restore. Chỉ đổi tên sau khi so khớp schema, ba hypertable và dữ liệu. Database hiện hành được giữ dưới tên dtk_retained_<timestamp>, chặn kết nối. Không xóa volume hoặc DB. Mỗi lần phục hồi cần thêm chỗ trống. Nếu mất kết nối giữa lúc đổi tên, dừng ứng dụng và kiểm tra danh sách DB qua psql kết nối database postgres trước khi xử lý tiếp. Không chạy lại mù quáng.

## 4. Quản trị sau nâng cấp

Không thay file gốc. Khi cần tạo lại container, giữ overlay cuối cùng của ID đang dùng. Sau rollback đổi next.yml thành previous.yml. Nếu bỏ overlay, Compose có thể chạy image gốc. Các lệnh quản trị ví dụ sau chỉ đọc trạng thái.

```bash
cd /home/ndtoan/douyin-studio/Douyin_TikTok_Download_API
docker compose -p dtk -f docker/compose.yml -f docker/compose.storage.yml \
  -f "../release-backups/$ID/next.yml" --profile downloader ps
python3 "$TOOL" check
```

Không xóa volume, không dọn hàng loạt image, không xóa tag rollback, không chạy lại installer. Không bật browser-rpc hoặc transcriber. Thư mục video-automation không nằm trong phạm vi script.

## 5. Thử phục hồi độc lập trước khi nâng cấp

Dùng bản dump đầy đủ do chính bạn tạo bằng pg_dump -Fc cho database dtk. Cảnh báo vòng khóa ngoại continuous_agg cần được đánh giá bằng restore đầy đủ. pg_restore -l chỉ liệt kê mục lục. Không dùng data-only, không bỏ qua lỗi hay vô hiệu hóa trigger. Tham khảo [TimescaleDB](https://www.tigerdata.com/docs/deploy/self-hosted/backup-and-restore/logical-backup) và [PostgreSQL 17](https://www.postgresql.org/docs/17/app-pgrestore.html).

Chỉ thực hiện trên VPS sau khi được phép. Chạy bằng ndtoan trong phiên đã đặt SHA như phần 1. Giữ dump ngoài kho mã nguồn. Không gửi dump đi đâu. Chọn lúc máy ít tải vì Docker vẫn chia sẻ CPU, RAM và đĩa với dịch vụ đang chạy.

```bash
cd /home/ndtoan/douyin-studio
umask 077
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || exit 1
TEST="$PWD/test-restore-$SHA.py"
curl --proto '=https' -fsSL "https://raw.githubusercontent.com/NDuyToan/Douyin_TikTok_Download_API/$SHA/scripts/test-restore.py" -o "$TEST"
read -rp 'Đường dẫn tuyệt đối tới file pg_dump -Fc của schema 0017: ' DUMP
python3 "$TEST" "$DUMP" --revision 0017
```

- Script chỉ đọc ID image từ container postgres của project dtk. Không dùng Compose, không đọc .env và không kết nối DB gốc. Chỉ truyền dump qua stdin đến một container mới, không gắn thư mục host, không mở mạng hoặc cổng. Xác thực trust chỉ dùng trong container thử với PostgreSQL tắt TCP. Giới hạn 0,75 CPU và 768 MiB RAM, không cho dùng swap. Không chạy API, worker, migration hoặc gọi Douyin.
- Cần trên 5 GiB cộng 5 lần kích thước dump còn trống trên phân vùng gốc. Đây là ước tính cho VPS dùng Docker trên cùng ổ. Trong khi restore, script kiểm tra dung lượng định kỳ và dừng khi còn dưới 4 GiB hoặc quá một giờ. Đảm bảo image nguồn khớp bản PG17 và TimescaleDB tại thời điểm dump. Nếu đã thay phiên bản extension, dừng để kiểm tra trước.
- Chạy pg_restore --list, tạo extension, timescaledb_pre_restore, pg_restore --exit-on-error một luồng, timescaledb_post_restore. Kiểm tra chế độ restore đã tắt, schema, ba hypertable, truy vấn hai continuous aggregate và view tổng hợp, khóa ngoại public, admin, sự tồn tại của cookie mã hóa và UA, giới hạn 15 GiB. Không giải mã cookie hoặc so sánh dữ liệu với production. Nếu kiểm tra thất bại, không tiếp tục nâng cấp. Các thông báo lỗi chi tiết từ PostgreSQL bị ẩn để tránh lộ nội dung hàng dữ liệu.
- Chỉ coi là đạt khi có dòng “DTK checks passed”, tiếp đến “Temporary resources removed” và mã thoát 0. Có thể dùng --revision 0018 hoặc --revision 0019 đúng theo schema khi tạo bản sao. Việc thử này không thay thế backup mới ngay trước migration.
- Tên container và volume được in ngay đầu dưới dạng dtk-test-<mã ngẫu nhiên>. Script dọn theo nhãn kể cả khi gặp lỗi. Nếu mất điện hoặc bị kill đột ngột, kiểm tra bằng hai lệnh dưới, chỉ xử lý riêng đối tượng có tên và nhãn trùng ID vừa in. Không xóa tài nguyên của project dtk.

```bash
docker ps -a --filter label=dtk.restore-test
docker volume ls --filter label=dtk.restore-test
```

## 6. Cập nhật ứng dụng khi DB đã ở 0019

Với bản thay đổi Library, tải script theo SHA mới như mục 1, kiểm tra release hiện tại và chờ hàng đợi trống. Chỉ dùng sau khi xác nhận cập nhật. Lệnh sau kiểm tra schema của cả image và database, giữ tag cũ, sao lưu, thay API và worker, bỏ qua migration và kiểm tra lại health.

```bash
python3 "$TOOL" update "$SHA"
```

Giữ lại ID mới và dùng next.yml của ID này trong mục 4. Muốn quay lại ứng dụng ngay trước lần update, kiểm tra queue trống và chọn đúng ID của lần update 0019. Dùng previous.yml của ID đó với lệnh sau. Không dùng rollback database cho lần cập nhật này.

```bash
cd /home/ndtoan/douyin-studio/Douyin_TikTok_Download_API
docker compose -p dtk -f docker/compose.yml -f docker/compose.storage.yml \
  -f "../release-backups/$ID/previous.yml" --profile downloader \
  up --no-build --no-deps --pull never -d --wait --wait-timeout 240 api worker
python3 "$TOOL" check
```

## Kiểm tra Playlists trên DB 0019

Bản Playlists dùng quy trình update cùng schema ở trên. Không đổi cấu hình, không chạy migration mới. Chờ CI và GHCR thành công trước khi dùng SHA. Chỉ thao tác sau khi được xác nhận.

1. Mở /playlists bằng tài khoản quản trị. Dán URL đầy đủ của collection hoặc kênh, bấm Open rồi chọn playlist nếu cần. Scan again lấy lại danh sách từ Douyin. Check local files đọc lại trạng thái trong DB.
2. Kiểm tra tổng số tập và thứ tự nguồn. Chọn 1 đến 2, bấm Select range và Save media. Giữ trang mở đến khi gửi hết yêu cầu. Xem tiến độ trong Downloads. Khi cả hai đã lưu, bấm Download numbered ZIP. File ZIP truyền trực tiếp từ thư mục media, không ghi thêm bản sao lên VPS. Mỗi lần tối đa 500 tập, nên chia nhỏ khi mạng yếu.
3. Lịch mặc định tắt. Nếu muốn, chọn 2, 6 hoặc 24 giờ rồi Apply. Tự lưu chỉ áp dụng cho video mới xuất hiện sau lần quét ban đầu, kể cả khi quét lại thủ công. Pause all của Following cũng dừng lịch này.
4. Trước khi rollback về bản chưa hỗ trợ mix, tắt lịch playlist và đợi hàng đợi trống. Không xóa video hoặc dữ liệu watchlist.

## Kiểm tra xuất hàng loạt từ Downloads và Library

Bản này dùng update trên schema 0019, giữ nguyên bind mount media. Sau khi được xác nhận triển khai, thử chọn hai dòng Stored trong Downloads và bấm Download to computer. Kiểm tra dung lượng, tải ZIP và mở thử hai file. Download all matches áp dụng bộ lọc trên mọi trang, độc lập với lựa chọn dùng để ghim và xóa. Trong Library thử Select all matches với một bài chưa lưu, kiểm tra số lượng bỏ qua. Dùng Save media nếu cần lưu bài đó trên VPS trước.

Trên Edge hoặc Chrome qua HTTPS, Save all to folder tạo thư mục con DTK riêng và ghi lần lượt. Giữ trang mở trong lúc tải. Stop giữ lại các file hoàn thành. Với liên kết tải trực tiếp, chỉ bấm Confirm linked downloads khi trình duyệt đã hoàn tất. Dấu Exported thuộc tài khoản trên trình duyệt hiện tại. Xóa dấu không xóa video. Thử lại bằng nhóm nhỏ nếu mạng gián đoạn. Không cần bật dịch vụ mới hay tạo ZIP trên VPS.
