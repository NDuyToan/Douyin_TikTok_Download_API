#!/usr/bin/env bash
# Ephemeral GitHub-hosted runner only. Never operate on a deployment.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${CI_RUNNER_KIND:-} == github-hosted && ! -e .env ]]
umask 077
export DTK_REDIS_MAXMEMORY=128mb
export DTK_RESEARCH_IMAGE=dtk-research:ci
if ! command -v getfacl >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y acl; fi
docker build --platform linux/amd64 -f .ci-base/docker/Dockerfile -t dtk-app:dev .ci-base
mkdir "$RUNNER_TEMP/downloads"
setfacl -m u:10001:rwx "$RUNNER_TEMP/downloads"
cat >docker/compose.storage.yml <<YAML
services:
  api:
    volumes:
      - $RUNNER_TEMP/downloads:/var/lib/dtk/media:ro
  downloader:
    volumes:
      - $RUNNER_TEMP/downloads:/var/lib/dtk/media
YAML
compose=(docker compose -p "dtk-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" -f docker/compose.yml -f docker/compose.storage.yml --profile downloader)
docker build --platform linux/amd64 -f docker/Dockerfile.downloader -t dtk-downloader:dev .
pg=$(openssl rand -hex 24)
cache=$(openssl rand -hex 24)
cat >.env <<ENV
DTK_SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$pg
REDIS_PASSWORD=$cache
DTK_DATABASE_URL=postgresql+asyncpg://dtk:$pg@postgres:5432/dtk
DTK_REDIS_URL=redis://:$cache@redis:6379/0
DTK_DOWNLOADER_TOKEN=$(openssl rand -hex 24)
DTK_DOWNLOADER_URL=http://downloader:9100
DTK_DB_POOL_SIZE=3
DTK_DB_MAX_OVERFLOW=2
DTK_DOWNLOADER_WORKERS=1
DTK_DOWNLOADER_ITEM_WORKERS=2
ENV
trap '"${compose[@]}" ps; "${compose[@]}" stop' EXIT
sql() { "${compose[@]}" exec -T postgres psql -qXAt -v ON_ERROR_STOP=1 -U dtk -d dtk "$@"; }
"${compose[@]}" up --no-build -d --wait postgres redis downloader
"${compose[@]}" run --rm --no-deps migrate migrate 0017
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0017
test "$(sql -c "SELECT current_setting('server_version_num')::int / 10000")" = 17
test "$(sql -c "SELECT count(*) FROM timescaledb_information.hypertables")" = 3
sql <<'SQL'
INSERT INTO users(username,password_hash,role) VALUES ('ci','disabled','admin');

-- Prevent automatic live availability checks on synthetic content.
INSERT INTO settings(key,value) VALUES ('archive.recheck_after_days','0'),('media.max_bytes','16106127360'),('media.max_file_bytes','536870912')
ON CONFLICT(key) DO UPDATE SET value=excluded.value;
INSERT INTO archived_contents(platform,content_id,kind,web_url,author_uid,first_seen_at,last_seen_at)
SELECT 'douyin',i::text,'video','https://www.douyin.com/video/'||i,'author',now(),now()
FROM generate_series(1,75) i;
INSERT INTO content_snapshots(ts,platform,content_type,content_id,digg_count,play_count)
VALUES (now()-interval '1 hour','douyin','video','1',2,0),(now(),'douyin','video','1',42,0);
INSERT INTO media_downloads(platform,content_id,author_uid,directory,state)
VALUES ('douyin','1','author','douyin/author/1','done');
SQL
"${compose[@]}" run --rm -T --no-deps --entrypoint python migrate - <<'PYTHON'
import asyncio, os, uuid
import asyncpg
from dtk.core.crypto import Cipher
async def seed():
    uid=uuid.uuid4()
    jar=Cipher(os.environ['DTK_SECRET_KEY']).encrypt('fixture=seed',aad=str(uid))
    db=await asyncpg.connect(os.environ['DTK_DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'))
    await db.execute("""INSERT INTO identities(id,platform,cookies_encrypted,fingerprint,source,state,cooldown_until)
        VALUES ($1,'douyin',$2,'{"user_agent":"fixture"}','imported','cooling',now()+interval '1 day')""",uid,jar)
    await db.close()
asyncio.run(seed())
PYTHON
# Rehearse from the last published Library build, pinned to its AMD64 digest.
baseline=ghcr.io/nduytoan/dtk-research@sha256:df0e702b7fc23fcd1f914daac4d2fe4b72739b887c59fe36b51cebb259d9ff24
docker pull --platform linux/amd64 "$baseline"
docker tag "$baseline" dtk-app:dev
"${compose[@]}" run --rm --no-deps migrate migrate 0018
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0018
sql <<'SQL'
INSERT INTO channel_scans(author_id,progress) VALUES ('author','{"state":"paused","pages":9}');
INSERT INTO watchlist(platform,kind,target_id,interval_seconds,enabled) VALUES ('douyin','author','author',7200,false);
SQL
"${compose[@]}" up --no-build --no-deps -d --wait --wait-timeout 240 api worker
fingerprint() {
  sql <<'SQL' | sha256sum
SELECT to_jsonb(c) FROM channel_scans c;
SELECT to_jsonb(w)-ARRAY['category','feed_checkpoint'] FROM watchlist w;
SELECT to_jsonb(u) FROM users u ORDER BY id;
SELECT to_jsonb(i) FROM identities i ORDER BY id;
SELECT to_jsonb(s) FROM settings s ORDER BY key;
SELECT to_jsonb(m) FROM media_downloads m ORDER BY id;
SELECT to_jsonb(s) FROM content_snapshots s ORDER BY ts;
SELECT to_jsonb(a)-ARRAY['digg_count','play_count','comment_count','share_count','collect_count']
FROM archived_contents a ORDER BY platform,content_id;
SQL
}
# Materialize both continuous aggregates before the PG17 custom dump.
sql <<'SQL'
INSERT INTO identity_events(ts,identity_id,event) SELECT now(),id,'fixture' FROM identities;
INSERT INTO request_log(ts,request_id,platform,endpoint,identity_id,outcome,duration_ms)
SELECT now()-interval '2 hours',gen_random_uuid(),'douyin','fixture',id,x,100
FROM identities CROSS JOIN (VALUES ('ok'),('risk_control')) AS outcomes(x);
CALL refresh_continuous_aggregate('identity_health_5m',NULL,NULL);
CALL refresh_continuous_aggregate('endpoint_identity_health_5m',NULL,NULL);
SQL
before=$(fingerprint)
python3 scripts/ci-release-drill.py upgrade
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0019
test "$before" = "$(fingerprint)"
test "$(sql -c "SELECT count(*) FROM archived_contents WHERE digg_count=42 AND play_count IS NULL")" = 1
test "$(sql -c 'SELECT count(*) FROM archived_contents WHERE digg_count IS NULL')" = 74
test "$(sql -c 'SELECT count(*) FROM following_reads')" = 0
test "$(sql -c 'SELECT count(*) FROM watchlist WHERE category IS NULL AND feed_checkpoint IS NULL')" = 1
echo '0017 -> 0018 -> 0019 preserved all seeded rows and populated the latest counters'
curl -fsS http://127.0.0.1:8000/readyz >/dev/null
curl -fsS http://127.0.0.1:8000/library | grep -q 'id="root"'
"${compose[@]}" exec -T api python - <<'PY'
import asyncio, os, pathlib
from dtk.db.migrate import head_revision
from dtk.media.client import DownloaderClient
from dtk.services import channel_scans
from redis.asyncio import Redis
assert head_revision() == '0019'
assert any('keys_only' in p.read_text() for p in pathlib.Path('/app/web/dist/assets').glob('*.js'))
async def check():
    async with Redis.from_url(os.environ['DTK_REDIS_URL']) as redis:
        assert await redis.ping()
    client = DownloaderClient(os.environ['DTK_DOWNLOADER_URL'],token=os.environ['DTK_DOWNLOADER_TOKEN'])
    health = await client.health()
    assert health.available and health.workers == 1
    assert isinstance(await client.files(),dict)
    await client.aclose()
asyncio.run(check())
PY
python3 scripts/ci-release-drill.py offline
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0019
test "$before" = "$(fingerprint)"
# Start an alternate image on 0019 and rehearse the no-migration update path.
docker build -t dtk-research:before-update - <<'DOCKER'
FROM dtk-research:ci
LABEL dtk.fixture=before-update
DOCKER
python3 scripts/ci-release-drill.py update
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0019
test "$before" = "$(fingerprint)"
python3 scripts/ci-release-drill.py rollback
test "$(sql -c 'SELECT version_num FROM alembic_version')" = 0018
test "$before" = "$(fingerprint)"
