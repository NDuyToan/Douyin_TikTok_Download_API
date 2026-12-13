#!/usr/bin/env python3
"""Narrow deployment tool for the existing dtk Compose project. Python 3.12 only."""

import argparse
import fcntl
import getpass
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path("/home/ndtoan/douyin-studio")
PROJECT = ROOT / "Douyin_TikTok_Download_API"
MEDIA = ROOT / "downloads"
BACKUPS = ROOT / "release-backups"
REPO = "ghcr.io/nduytoan/dtk-research"
BASE = [
    "docker",
    "compose",
    "-p",
    "dtk",
    "-f",
    "docker/compose.yml",
    "-f",
    "docker/compose.storage.yml",
    "--profile",
    "downloader",
]
CONFIG = [".env", "docker/compose.yml", "docker/compose.storage.yml"]
SERVICES = ["api", "worker", "postgres", "redis", "downloader"]
SHA = r"[0-9a-f]{40}"
STAMP = r"[0-9]{8}T[0-9]{6}Z"
GIB = 1024**3


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*args, stdin=None, stdout=None):
    # Capture configuration and inspections privately. Never log their contents.
    result = subprocess.run(args, stdin=stdin, stdout=stdout or subprocess.PIPE, check=True)
    return "" if stdout else result.stdout.decode().strip()


def compose(*args, overlay=None, **kwargs):
    opts = ["-f", str(overlay)] if overlay else []
    return run(*BASE, *opts, *args, **kwargs)


def pg(*args, **kwargs):
    return compose("exec", "-T", "postgres", *args, **kwargs)


def sql(query, db="dtk"):
    return pg("psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "dtk", "-d", db, "-c", query)


def revision(db="dtk"):
    return sql("SELECT version_num FROM alembic_version", db)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def inspect_service(name):
    cid = compose("ps", "-q", name)
    require(re.fullmatch("[a-f0-9]{12,64}", cid), f"Expected one running dtk {name}")
    data = json.loads(run("docker", "inspect", cid))[0]
    labels = data["Config"]["Labels"]
    require(
        labels["com.docker.compose.project"] == BASE[3]
        and labels["com.docker.compose.service"] == name,
        "Wrong Compose project or service",
    )
    require(data["State"]["Health"]["Status"] == "healthy", f"{name} is not healthy")
    return data


def env(data):
    return dict(item.split("=", 1) for item in data["Config"]["Env"] if "=" in item)


def fingerprint(db="dtk"):
    # Compare the actual stored bytes, including UA and encrypted cookies, without displaying them.
    return sql(
        """
        SELECT md5(jsonb_build_array(
          (SELECT jsonb_agg(jsonb_build_array(id,username,role,password_hash) ORDER BY id) FROM users),
          (SELECT jsonb_agg(jsonb_build_array(id,platform,source,cookies_encrypted,
             fingerprint->>'user_agent',proxy_id) ORDER BY id) FROM identities WHERE source='imported'),
          (SELECT jsonb_agg(jsonb_build_array(key,value) ORDER BY key) FROM settings),
          (SELECT jsonb_agg(jsonb_build_array(id,platform,kind,target_id,enabled,interval_seconds,pages) ORDER BY id) FROM watchlist),
          (SELECT count(*) FROM archived_contents),
          (SELECT count(*) FROM media_downloads)
        )::text)
    """,
        db,
    )


def idle():
    require(
        sql("SELECT count(*) FROM tasks WHERE state IN ('queued','running')") == "0",
        "Wait for active tasks to finish",
    )
    require(redis("LLEN", "tasks:queue") == "0", "Redis still has queued tasks")


def redis(*args):
    return compose(
        "exec",
        "-T",
        "redis",
        "sh",
        "-c",
        'REDISCLI_AUTH="$REDIS_PASSWORD" exec redis-cli --raw "$@"',
        "dtk",
        *args,
    )


# Run in the application container with the existing key. Suppress connection and data details.
PROBE = r"""
import asyncio, os, sys
from dtk.core.crypto import Cipher
from dtk.media.client import DownloaderClient
import asyncpg
async def check():
    cipher=Cipher(os.environ['DTK_SECRET_KEY'])
    db=await asyncpg.connect(os.environ['DTK_DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://',1))
    rows=await db.fetch("SELECT id,cookies_encrypted FROM identities WHERE platform='douyin' AND source='imported' AND retired_at IS NULL")
    if not rows or not all('=' in cipher.decrypt(r['cookies_encrypted'],aad=str(r['id'])) for r in rows):
        raise ValueError()
    await db.close()
    client=DownloaderClient(os.environ['DTK_DOWNLOADER_URL'],token=os.environ['DTK_DOWNLOADER_TOKEN'])
    status=await client.health()
    if not status.available or status.workers!=1 or status.running or status.queued or status.detail:
        raise ValueError()
    await client.files()
    await client.aclose()
try:
    asyncio.run(asyncio.wait_for(check(),60))
except Exception:
    sys.exit("Check Douyin cookie decryption, database and downloader health/queue")
"""


def validate_env(expected, actual):
    for key in (
        "DTK_SECRET_KEY",
        "DTK_DATABASE_URL",
        "DTK_REDIS_URL",
        "DTK_DOWNLOADER_TOKEN",
        "DTK_DOWNLOADER_URL",
    ):
        require(expected.get(key) and expected[key] == actual.get(key), f"Missing or changed {key}")
    require(
        actual.get("DTK_DB_POOL_SIZE") == "3" and actual.get("DTK_DB_MAX_OVERFLOW") == "2",
        "Unexpected DB pool",
    )
    db = urlparse(actual["DTK_DATABASE_URL"])
    require(
        db.hostname == "postgres"
        and db.path == "/dtk"
        and urlparse(actual["DTK_REDIS_URL"]).hostname == "redis",
        "Only the local dtk database and Redis are supported",
    )
    require(
        urlparse(actual["DTK_DOWNLOADER_URL"]).hostname == "downloader",
        "Unexpected downloader host",
    )


def check():
    containers = {name: inspect_service(name) for name in SERVICES}
    api = containers["api"]
    require(api["Image"] == containers["worker"]["Image"], "API and worker use different images")
    require(
        run("docker", "port", api["Id"], "8000/tcp") == "127.0.0.1:8000", "Unexpected port binding"
    )
    for service in ("api", "downloader"):
        mounts = containers[service]["Mounts"]
        require(
            any(
                m["Type"] == "bind"
                and m["Source"] == str(MEDIA)
                and m["Destination"] == "/var/lib/dtk/media"
                and m["RW"] == (service == "downloader")
                for m in mounts
            ),
            "Unexpected media mount",
        )
    require(os.access(MEDIA, os.R_OK | os.X_OK), "Missing media access")
    current = env(api)
    config = json.loads(compose("config", "--format", "json"))["services"]
    validate_env(current, env(containers["worker"]))
    for service in ("api", "worker", "migrate"):
        validate_env(current, config[service]["environment"])
    dl = env(containers["downloader"])
    require(
        dl.get("DTK_DOWNLOADER_WORKERS") == "1"
        and dl.get("DTK_DOWNLOADER_ITEM_WORKERS") == "2"
        and dl.get("DTK_DOWNLOADER_TOKEN") == current["DTK_DOWNLOADER_TOKEN"],
        "Unexpected downloader settings",
    )
    require(
        redis("CONFIG", "GET", "maxmemory").splitlines()[-1] == "134217728",
        "Expected Redis 128 MiB",
    )
    require(
        sql("SELECT current_setting('server_version_num')::int/10000") == "17",
        "Expected PostgreSQL 17",
    )
    require(
        sql("SELECT extversion FROM pg_extension WHERE extname='timescaledb'"),
        "Missing TimescaleDB",
    )
    require(
        sql("""SELECT EXISTS(SELECT 1 FROM users WHERE role='admin')
        AND EXISTS(SELECT 1 FROM identities WHERE platform='douyin' AND source='imported'
        AND retired_at IS NULL AND coalesce(fingerprint->>'user_agent','')<>'' AND proxy_id IS NULL)
        AND (SELECT value::text FROM settings WHERE key='media.max_bytes')='16106127360'
        AND coalesce((SELECT value::text FROM settings WHERE key='media.max_file_bytes'),'536870912')='536870912'""")
        == "t",
        "Check admin, Douyin UA, proxy and runtime media limits",
    )
    for url in ("healthz", "readyz"):
        run("curl", "--noproxy", "*", "--max-time", "10", "-fsS", "http://127.0.0.1:8000/" + url)
    compose("exec", "-T", "api", "python", "-c", PROBE)
    version = compose("exec", "-T", "api", "python", "-c", "import dtk;print(dtk.__version__)")
    print(
        f"dtk {version} | {api['Config']['Image']} | DB {revision()} | health, cookie, UA, admin, limits OK"
    )
    print(f"Free space: {shutil.disk_usage(ROOT).free / GIB:.1f} GiB")
    require(version == "5.2.0", "Unexpected base version")
    return api["Image"]


def verify(folder):
    files = json.loads((folder / "sha256.json").read_text())
    require(
        {*CONFIG, "dtk.dump", "state.json", "previous.yml", "media.acl"} <= files.keys(),
        "Incomplete backup",
    )
    for name, expected in files.items():
        require(digest(folder / name) == expected, f"Backup checksum failed: {name}")
    with (folder / "dtk.dump").open("rb") as dump:
        pg("pg_restore", "--list", stdin=dump, stdout=subprocess.DEVNULL)
        dump.seek(0)
        pg("pg_restore", "--file=/dev/null", stdin=dump)
    return json.loads((folder / "state.json").read_text())


def overlay(path, image):
    path.write_text(
        json.dumps(
            {
                "services": {
                    s: {"image": image, "platform": "linux/amd64", "pull_policy": "never"}
                    for s in ("api", "worker", "migrate")
                }
            }
        )
    )
    compose("config", "--quiet", overlay=path)


def backup(folder, previous):
    files = CONFIG + (["docker/.env"] if Path("docker/.env").exists() else [])
    for name in files:
        target = folder / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(name, target)
        require(digest(Path(name)) == digest(target), "Backup copy mismatch")
    (folder / "media.acl").write_text(run("getfacl", "-p", str(MEDIA)))
    state = {"old": previous, "revision": revision(), "fingerprint": fingerprint(), "config": files}
    (folder / "state.json").write_text(json.dumps(state))
    with (folder / "dtk.dump").open("xb") as dump:
        pg("pg_dump", "-U", "dtk", "-d", "dtk", "-Fc", stdout=dump)
    files = [*files, "dtk.dump", "state.json", "previous.yml", "media.acl"]
    (folder / "sha256.json").write_text(json.dumps({name: digest(folder / name) for name in files}))
    verify(folder)
    print("Backup checksums and full pg_restore stream validated", folder)
    return state


def start(path):
    compose(
        "up",
        "--no-build",
        "--no-deps",
        "--pull",
        "never",
        "-d",
        "--wait",
        "--wait-timeout",
        "240",
        "api",
        "worker",
        overlay=path,
    )


def stop():
    compose("stop", "-t", "120", "api", "worker")
    for service in ("api", "worker"):
        require(not compose("ps", "-q", service), f"Failed to stop {service}")


def verify_state(folder, state):
    require(fingerprint() == state["fingerprint"], "Database invariants changed")
    require(
        run("getfacl", "-p", str(MEDIA)) == (folder / "media.acl").read_text(), "Media ACL changed"
    )
    for name in state["config"]:
        require(digest(Path(name)) == digest(folder / name), f"Configuration changed: {name}")


def upgrade(sha, *, app_only=False):
    require(re.fullmatch(SHA, sha), "Expected full lowercase commit SHA")
    previous = check()
    expected = ("0019",) if app_only else ("0017", "0018")
    require(revision() in expected, f"Expected schema {expected}")
    idle()
    need = int(sql("SELECT pg_database_size(current_database())")) * 3 + 4 * GIB
    require(shutil.disk_usage(ROOT).free > need, "Insufficient space for backup and recovery")
    tag = f"{REPO}:sha-{sha}"
    run("docker", "pull", "--platform", "linux/amd64", tag, stdout=sys.stdout)
    install_image(tag, sha, previous, need, app_only=app_only)


def install_image(tag, sha, previous, need, *, app_only=False):
    img = json.loads(run("docker", "image", "inspect", tag))[0]
    require(
        (img["Os"], img["Architecture"]) == ("linux", "amd64")
        and img["Config"]["Labels"].get("org.opencontainers.image.revision") == sha,
        "Wrong platform or SHA",
    )
    head = run(
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--entrypoint",
        "python",
        img["Id"],
        "-c",
        "from dtk.db.migrate import head_revision; print(head_revision())",
    )
    require(head == "0019", "Expected image schema 0019")
    if app_only:
        require(head == revision() == "0019", "Image and database must both use schema 0019")
        if img["Id"] == previous:
            print("Requested image already running")
            return
    require(shutil.disk_usage(ROOT).free > need, "Not enough free space after pull")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    folder = BACKUPS / stamp
    folder.mkdir(mode=0o700)
    old = f"dtk-rollback:{stamp.lower()}"
    run("docker", "tag", previous, old)
    overlay(folder / "previous.yml", old)
    overlay(folder / "next.yml", tag)
    print("Release ID", stamp, flush=True)
    idle()
    migrated = False
    try:
        stop()
        idle()
        state = backup(folder, previous)
        if app_only:
            require(state["revision"] == "0019", "Database changed during update")
        else:
            require(state["revision"] in ("0017", "0018"), "Database changed during upgrade")
            migrated = True
            compose("run", "--no-deps", "--rm", "migrate", overlay=folder / "next.yml")
        require(revision() == "0019", "Migration failed")
        verify_state(folder, state)
        start(folder / "next.yml")
        require(check() == img["Id"], "Unexpected deployed image")
        verify_state(folder, state)
    except (Exception, KeyboardInterrupt):
        print("Upgrade interrupted. Recovering the previous application.", file=sys.stderr)
        stop()
        if revision() in ("0017", "0018", "0019"):
            if migrated and revision() == "0019":
                idle()
            start(folder / "previous.yml")
            require(check() == previous, "Failed to restore previous application")
        print("Database retained. Check the previous application before retrying.", file=sys.stderr)
        raise
    print("Upgrade verified. Keep the backup and next.yml:", folder)


def restore_candidate(folder, state):
    """Restore into a new database. Never overwrite the current one."""
    candidate = "dtk_restore_" + time.strftime("%Y%m%d%H%M%S", time.gmtime())
    pg("createdb", "-U", "dtk", "-T", "template0", candidate)
    sql("CREATE EXTENSION IF NOT EXISTS timescaledb", candidate)
    sql("SELECT timescaledb_pre_restore()", candidate)
    with (folder / "dtk.dump").open("rb") as dump:
        pg("pg_restore", "--exit-on-error", "-U", "dtk", "-d", candidate, stdin=dump)
    sql("SELECT timescaledb_post_restore()", candidate)
    require(
        revision(candidate) == state["revision"] and fingerprint(candidate) == state["fingerprint"],
        "Restored database failed comparison, original still active",
    )
    require(
        sql("SELECT count(*) FROM timescaledb_information.hypertables", candidate) == "3",
        "Incomplete TimescaleDB restore",
    )
    return candidate


def switch_database(candidate):
    # Identifiers are generated locally. The previous database stays on disk.
    require(re.fullmatch("dtk_restore_[0-9]{14}", candidate), "Unexpected database name")
    retained = candidate.replace("restore", "retained")

    def admin(query):
        return sql(query, "postgres")

    def freeze(name):
        admin(f"ALTER DATABASE {name} ALLOW_CONNECTIONS false")
        admin(
            f"SELECT pg_terminate_backend(pid,10000) FROM pg_stat_activity WHERE datname='{name}'"
        )

    print("Retaining the pre-rollback database as", retained, flush=True)
    freeze(candidate)
    try:
        freeze("dtk")
        admin(f"ALTER DATABASE dtk RENAME TO {retained}")
        try:
            admin(f"ALTER DATABASE {candidate} RENAME TO dtk")
        except (Exception, KeyboardInterrupt):
            admin(f"ALTER DATABASE {retained} RENAME TO dtk")
            raise
    finally:
        admin("ALTER DATABASE dtk ALLOW_CONNECTIONS true")


def rollback(folder):
    state = verify(folder)
    require(revision() == "0019", "Full rollback expects schema 0019")
    require(state["revision"] in ("0017", "0018"), "Wrong recovery point")
    for name in state["config"]:
        require(
            digest(Path(name)) == digest(folder / name),
            f"Restore the saved configuration first: {name}",
        )
    old = f"dtk-rollback:{folder.name.lower()}"
    require(
        run("docker", "image", "inspect", "-f", "{{.Id}}", old) == state["old"],
        "Old image mismatch",
    )
    require(
        shutil.disk_usage(ROOT).free
        > 2 * int(sql("SELECT pg_database_size(current_database())")) + GIB,
        "Insufficient space to keep both databases",
    )
    idle()
    candidate = restore_candidate(folder, state)
    idle()
    stop()
    idle()
    switch_database(candidate)
    verify_state(folder, state)
    start(folder / "previous.yml")
    require(
        check() == state["old"] and revision() == state["revision"],
        "Rollback did not pass health checks",
    )
    verify_state(folder, state)
    print("Application and database restored")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("upgrade").add_argument("sha")
    commands.add_parser("update").add_argument("sha")
    for action in ("verify", "rollback"):
        command = commands.add_parser(action)
        command.add_argument("release")
        if action == "rollback":
            command.add_argument("--restore-database", action="store_true", required=True)
    args = parser.parse_args()
    require(sys.version_info >= (3, 12), "Use Ubuntu Python 3.12+")
    require(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and getpass.getuser() == "ndtoan",
        "Only run as ndtoan on the intended Linux AMD64 machine",
    )
    require(
        not os.getenv("DOCKER_HOST") and run("docker", "context", "show") == "default",
        "Local Docker only",
    )
    require(
        not any(os.getenv(k) for k in ("COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_ENV_FILES")),
        "Unset Compose overrides first",
    )
    os.umask(0o077)
    os.chdir(PROJECT)
    require(
        Path.cwd() == PROJECT and all(Path(p).is_file() for p in CONFIG),
        "Wrong checkout or missing config",
    )
    require(shutil.which("getfacl"), "Install Ubuntu package acl first")
    os.environ["DTK_REDIS_MAXMEMORY"] = "128mb"
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    require(
        BACKUPS.resolve() == BACKUPS
        and BACKUPS.stat().st_uid == os.getuid()
        and BACKUPS.stat().st_mode & 0o077 == 0,
        "Backup root must be private",
    )
    with (BACKUPS / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == "check":
            check()
        elif args.command in ("upgrade", "update"):
            upgrade(args.sha, app_only=args.command == "update")
        else:
            require(re.fullmatch(STAMP, args.release), "Invalid release ID")
            folder = BACKUPS / args.release
            require(folder.resolve() == folder, "Invalid backup path")
            if args.command == "verify":
                verify(folder)
                print("Verified", folder)
            else:
                rollback(folder)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Command failed ({exc.cmd[0]}, status {exc.returncode}). Review the step above.")
    except (RuntimeError, OSError) as exc:
        sys.exit(str(exc))
