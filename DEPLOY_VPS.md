# Triển khai và khôi phục trên Ubuntu 24.04 x86_64

Chỉ thực hiện sau khi chủ VPS xác nhận. Bản này dùng chung một image cho migrate, API và worker. Giữ nguyên PostgreSQL/TimescaleDB, Redis, Go Downloader và tên project Compose đang chạy. Không bật Browser RPC hoặc Transcriber. Không chạy trình cài đặt lại, không tạo secret mới, không dùng `down -v`, không prune volume.

## 1. Đóng gói trên máy có Docker Buildx

Dùng nhánh `codex/douyin-research` đã commit. Script chỉ lấy file từ HEAD. Máy Mac ARM cần builder hỗ trợ chạy Linux AMD64. Nên build ngoài VPS để tránh tràn RAM và đầy đĩa 38 GB.

```bash
set -euo pipefail
bash scripts/build-research-amd64.sh
REV=$(git rev-parse --short=12 HEAD)
docker save "dtk-research:$REV" | gzip > "/tmp/dtk-$REV.tar.gz"
cp docker/compose.research.yml /tmp/compose.research.yml
(cd /tmp && sha256sum "dtk-$REV.tar.gz" compose.research.yml > "dtk-$REV.sha256")
```

Trên macOS nếu thiếu sha256sum, thay bằng `shasum -a 256`. Sau khi được phép, chuyển đúng ba file tar.gz, yml và sha256 vào thư mục riêng `/home/ndtoan/douyin-studio/releases/<REV>` trên VPS bằng kênh bảo mật. Không cần đưa repo, cookie, bản sao DB hoặc .env lên GitHub. Không ghi đè checkout đang chạy.

## 2. Kiểm tra trước khi dừng dịch vụ

Chạy các khối sau trong cùng phiên Bash. Đặt REV thành mã 12 ký tự ở bước 1. Đặt BACKUP_ROOT thành thư mục trên ổ backup **đã mount riêng**, đủ chỗ cho DB và toàn bộ video. Kiểm tra `docker compose ls` để dùng đúng tên project và các cờ môi trường cũ. Mặc định trong repo là dtk. Nếu trước đây dùng `--env-file` hoặc biến môi trường riêng, giữ nguyên chúng trong tất cả các lệnh.

```bash
set -euo pipefail
umask 077
ROOT=/home/ndtoan/douyin-studio
cd "$ROOT/Douyin_TikTok_Download_API"
docker compose ls
PROJECT=dtk
: "${REV:?Chưa đặt REV}" "${BACKUP_ROOT:?Chưa đặt thư mục sao lưu}"
REL="$ROOT/releases/$REV"
BASE=(docker compose -p "$PROJECT" -f docker/compose.yml -f docker/compose.storage.yml --profile downloader)
test -s .env && test -s docker/compose.storage.yml
"${BASE[@]}" ps
for service in api worker downloader redis postgres; do
  test -n "$("${BASE[@]}" ps -q "$service")" || exit 1
done
df -h "$ROOT" "$BACKUP_ROOT" /var/lib/docker
du -sh "$ROOT/downloads"
findmnt -T "$BACKUP_ROOT"
docker system df
(cd "$REL" && sha256sum -c "dtk-$REV.sha256")
docker load -i "$REL/dtk-$REV.tar.gz"
export DTK_RESEARCH_IMAGE="dtk-research:$REV"
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$DTK_RESEARCH_IMAGE")" = linux/amd64
NEXT=("${BASE[@]}" -f "$REL/compose.research.yml")
"${NEXT[@]}" config --quiet
dbsql() { "${BASE[@]}" exec -T postgres psql -X -v ON_ERROR_STOP=1 -U dtk -d dtk -Atc "$1"; }
test "$(dbsql 'SELECT version_num FROM alembic_version')" = 0017
dbsql 'SELECT pg_size_pretty(pg_database_size(current_database()))'
for service in api downloader; do
  docker inspect --format '{{range .Mounts}}{{println .Source .Destination .RW}}{{end}}' "$("${BASE[@]}" ps -q "$service")"
done
```

Dừng nếu sai project, schema khác 0017, dung lượng trống thiếu cho image, WAL và sort snapshot, hoặc mount khác dự kiến. Kiểm tra API đọc và downloader ghi đúng `/home/ndtoan/douyin-studio/downloads` tại `/var/lib/dtk/media`. Vào Settings xác nhận `media.max_bytes = 16106127360` (15 GiB). Không đổi giá trị. Không in toàn bộ config vì có thể lộ secret.

## 3. Sao lưu nhất quán

Tạm ngừng truy cập và đợi các tác vụ tải, watchlist và tác vụ khác hoàn tất. Kiểm tra lại task sau khi dừng. Nếu có task đang chạy, khởi động lại các dịch vụ cũ để xử lý xong trước khi tiếp tục. Giữ Redis và PostgreSQL đang chạy.

```bash
B="$BACKUP_ROOT/dtk-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$B"
cp -p .env docker/compose.yml docker/compose.storage.yml "$B/"
if test -f docker/.env; then cp -p docker/.env "$B/docker.env"; fi
OLD=$(docker inspect -f '{{.Image}}' "$("${BASE[@]}" ps -q api)")
test "$OLD" = "$(docker inspect -f '{{.Image}}' "$("${BASE[@]}" ps -q worker)")"
docker image tag "$OLD" "dtk-rollback:$REV"
printf '%s\n' "$OLD" > "$B/app.image"
"${BASE[@]}" stop -t 120 api worker downloader
test "$(dbsql "SELECT count(*) FROM tasks WHERE state IN ('queued','running')")" = 0
dbsql 'SELECT count(*) FROM archived_contents UNION ALL SELECT count(*) FROM identities' > "$B/counts"
"${BASE[@]}" exec -T postgres pg_dump -U dtk -d dtk -Fc > "$B/dtk.dump"
"${BASE[@]}" exec -T postgres pg_restore -l < "$B/dtk.dump" > "$B/manifest"
test -s "$B/manifest"
rsync -aH "$ROOT/downloads/" "$B/downloads/"
rsync -aHnc --itemize-changes "$ROOT/downloads/" "$B/downloads/"
(cd "$B" && sha256sum dtk.dump .env compose.yml compose.storage.yml > SHA256SUMS && sha256sum -c SHA256SUMS)
```

Nếu rsync báo thiếu quyền, dùng tài khoản backup có quyền đọc, giữ nguyên chủ sở hữu media. Lần đối chiếu phải không có khác biệt. Bảo vệ và mã hóa backup, đặc biệt .env chứa khóa giải mã cookie. Nên thử restore trong máy cô lập trước khi nâng cấp. Nếu dừng tại bước backup, dùng `"${BASE[@]}" start downloader api worker` để mở lại dịch vụ cũ khi chưa thay schema.

## 4. Migration và thay ứng dụng

```bash
"${NEXT[@]}" run --rm --no-deps migrate
test "$(dbsql 'SELECT version_num FROM alembic_version')" = 0018
dbsql 'SELECT count(*) FROM archived_contents UNION ALL SELECT count(*) FROM identities' | diff - "$B/counts"
"${BASE[@]}" start downloader
"${NEXT[@]}" up -d --no-build --no-deps --wait api worker
"${NEXT[@]}" ps
"${NEXT[@]}" exec -T api python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/readyz", timeout=5).status)'
```

Các lần quản trị tiếp theo tiếp tục dùng biến DTK_RESEARCH_IMAGE và overlay cuối như NEXT. Lưu lại REV, REL, PROJECT và B riêng trong nhật ký triển khai. Dùng lại BASE để chạy `up` toàn bộ có thể khởi chạy image cũ. Không chạy migration v5.2.0 trên DB đã ở 0018.

Đăng nhập bằng tài khoản cũ, kiểm tra identity Douyin và xem thử video đã lưu. Kiểm tra lại mount, giới hạn 15 GiB và dung lượng. Thử một kênh nhỏ, tạm dừng, mở lại trang rồi tiếp tục, kiểm tra lọc và CSV. Chỉ thử tải một video mới nếu còn đủ chỗ. Khi vượt ngưỡng, cơ chế cũ có thể dọn video chưa ghim. Ghim video cần giữ và lưu backup trước khi tải lượng lớn.

## 5. Rollback

- Nếu migrate lỗi, kiểm tra revision trước khi mở lại. Khi DB vẫn ở 0017 và chưa thay container, dùng lệnh start ở bước 3.
- Nếu DB đã lên 0018, ưu tiên quay lại image cũ và giữ schema cộng thêm. Tạm dừng tất cả lượt thu thập, đợi hàng đợi trống. Đặc biệt không để worker cũ nhận task có scan_token. Nếu ứng dụng mới không khởi động được và còn task mới, giữ worker dừng để xử lý riêng. Không xóa hàng đợi.

```bash
"${NEXT[@]}" stop -t 120 api worker
test "$(dbsql "SELECT count(*) FROM tasks WHERE state IN ('queued','running')")" = 0
export DTK_RESEARCH_IMAGE="dtk-rollback:$REV"
test "$(docker image inspect -f '{{.Id}}' "$DTK_RESEARCH_IMAGE")" = "$(cat "$B/app.image")"
"${BASE[@]}" start downloader
"${NEXT[@]}" up -d --no-build --no-deps --wait api worker
"${NEXT[@]}" ps
```

Kiểm tra lại readyz, đăng nhập, số bài, identity và video cũ. Không dùng downgrade thường quy vì nó bỏ checkpoint và năm cột mới. Nếu cần khôi phục cả DB, dựng **instance tách biệt** cùng PostgreSQL 17 và phiên bản TimescaleDB như lúc backup, dùng database trống, tạo extension timescaledb, chạy `SELECT timescaledb_pre_restore()`, `pg_restore --exit-on-error -U dtk -d dtk` từ dump rồi `SELECT timescaledb_post_restore()`. Dùng bản sao .env với đúng khóa gốc, media từ backup trên thư mục riêng và Redis riêng. Đối chiếu dữ liệu trước khi chuyển lưu lượng. Khôi phục theo thời điểm sẽ thiếu các thay đổi sau backup, cần xác nhận riêng trước khi chuyển. Không ghi đè database hay thư mục video hiện tại.
