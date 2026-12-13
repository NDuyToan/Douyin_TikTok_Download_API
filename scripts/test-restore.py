#!/usr/bin/env python3
"""Restore one trusted DTK custom dump into an offline disposable PG17 instance."""

import argparse
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

GIB = 1024**3
DATA = "/home/postgres/pgdata/data"
LABEL = "dtk.restore-test"
PROJECT = "dtk"
REVISION = "0017"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def docker(*args, stdin=None, timeout=60):
    # A server error can include a COPY row. Never relay it or print the command.
    result = subprocess.run(
        ["docker", *args],
        stdin=stdin if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
    )
    require(result.returncode == 0, f"Docker {args[0]} failed")
    return result.stdout.decode().strip()


def source_image(project):
    # Only read Compose labels and the local image ID. Never exec on the source.
    cid = docker(
        "ps",
        "-q",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--filter",
        "label=com.docker.compose.service=postgres",
    )
    require(len(cid.splitlines()) == 1, "Expected one running PostgreSQL service")
    return docker("inspect", "--format", "{{.Image}}", cid)


def restore(dump, cid):
    command = [
        "docker",
        "exec",
        "-i",
        cid,
        "pg_restore",
        "--exit-on-error",
        "-U",
        "dtk",
        "-d",
        "restore_test",
    ]
    with subprocess.Popen(
        command, stdin=dump, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ) as proc:
        deadline = time.monotonic() + 3600
        try:
            while proc.poll() is None:
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    free = docker("exec", cid, "df", "-Pk", DATA).splitlines()[-1].split()[-3]
                    require(int(free) * 1024 > 4 * GIB, "Stopping to reserve disk space")
                    require(time.monotonic() < deadline, "Restore exceeded one hour")
            require(
                proc.returncode == 0,
                "pg_restore failed. Check dump integrity, roles and extension version",
            )
        finally:
            if proc.poll() is None:
                proc.kill()


def validate(sql, revision, fixture):
    require(sql("SHOW timescaledb.restoring") == "off", "Restore mode still active")
    require(sql("SELECT version_num FROM alembic_version") == revision, "Unexpected schema")
    require(
        sql("""SELECT count(*) FROM timescaledb_information.hypertables
      WHERE hypertable_schema='public' AND hypertable_name IN
      ('content_snapshots','request_log','identity_events')""")
        == "3",
        "Missing hypertables",
    )
    require(
        sql("""SELECT count(*) FROM timescaledb_information.continuous_aggregates
      WHERE view_schema='public' AND view_name IN
      ('identity_health_5m','endpoint_identity_health_5m')""")
        == "2",
        "Missing continuous aggregates",
    )
    require(
        sql("""SELECT EXISTS(SELECT FROM users WHERE role='admin')
      AND EXISTS(SELECT FROM identities WHERE platform='douyin' AND source='imported'
        AND octet_length(cookies_encrypted)>0 AND coalesce(fingerprint->>'user_agent','')<>'')
      AND EXISTS(SELECT FROM settings WHERE key='media.max_bytes' AND value::text='16106127360')
      AND NOT EXISTS(SELECT FROM pg_constraint WHERE contype='f' AND NOT convalidated
        AND connamespace='public'::regnamespace)""")
        == "t",
        "Check admin, identity, limits and foreign keys",
    )
    for view in ("identity_health_5m", "endpoint_identity_health_5m", "endpoint_health_5m"):
        total = sql(f"SELECT coalesce(sum(total),0) FROM {view}")
        if fixture:
            require(total == "2", f"Wrong aggregate result in {view}")
    if fixture:
        require(
            sql("""SELECT (SELECT count(*) FROM archived_contents)=75
          AND (SELECT count(*) FROM media_downloads)=1
          AND (SELECT count(*) FROM content_snapshots)=2
          AND (SELECT max(digg_count) FROM content_snapshots)=42
          AND (SELECT count(*) FROM identity_events)=1
          AND (SELECT count(*) FROM request_log)=2""")
            == "t",
            "Fixture mismatch",
        )
        for view in ("identity_health_5m", "endpoint_identity_health_5m"):
            sql(f"ALTER MATERIALIZED VIEW {view} SET (timescaledb.materialized_only=true)")
            require(
                sql(f"SELECT sum(total),sum(ok),sum(risk) FROM {view}") == "2|1|1",
                "Missing materialized rows",
            )
    print(f"PG17 schema {revision}, 3 hypertables, 2 continuous aggregates and DTK checks passed")


def exercise(dump, project, revision, fixture=False):
    image = source_image(project)
    name = "dtk-test-" + secrets.token_hex(12)
    label = f"{LABEL}={name}"
    # Buffered reads advance the descriptor inherited by docker exec. Use pread instead.
    require(os.pread(dump.fileno(), 5, 0) == b"PGDMP", "Expected pg_dump -Fc")
    size = os.fstat(dump.fileno()).st_size
    require(shutil.disk_usage("/").free > 5 * GIB + 5 * size, "Insufficient free space")
    print("Temporary container and volume", name, flush=True)
    cid = None
    try:
        docker("volume", "create", "--label", label, name)
        require(
            docker("volume", "ls", "-q", "--filter", "label=" + label) == name,
            "Unexpected volume owner",
        )
        cid = docker(
            "run",
            "--pull=never",
            "-d",
            "--name",
            name,
            "--label",
            label,
            "--network=none",
            "--log-driver=none",
            "--cpus=0.75",
            "--memory=768m",
            "--memory-swap=768m",
            "--pids-limit=128",
            "--mount",
            f"type=volume,src={name},dst={DATA}",
            "-e",
            "POSTGRES_USER=dtk",
            "-e",
            "POSTGRES_DB=restore_test",
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            "-e",
            "TIMESCALEDB_TELEMETRY=off",
            image,
            "postgres",
            "-c",
            "listen_addresses=",
            "-c",
            "shared_buffers=96MB",
            "-c",
            "maintenance_work_mem=64MB",
            "-c",
            "max_parallel_workers_per_gather=0",
        )

        def pg(*args, **kw):
            return docker("exec", "-i", cid, *args, **kw)

        def sql(query):
            return pg(
                "psql",
                "-XqAt",
                "-U",
                "dtk",
                "-d",
                "restore_test",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                query,
            )

        for _ in range(120):
            try:
                # Ignore the transient server used by the image during initdb.
                if pg("cat", "/proc/1/comm") == "postgres" and sql("SELECT 1") == "1":
                    break
            except RuntimeError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("Disposable PG17 did not become ready")
        require(sql("SHOW data_directory") == DATA, "Unexpected PGDATA")
        require(
            sql("SELECT current_setting('server_version_num')::int/10000") == "17", "Wrong PG major"
        )
        pg("pg_restore", "--list", stdin=dump)
        dump.seek(0)
        sql("CREATE EXTENSION IF NOT EXISTS timescaledb")
        print(
            "TimescaleDB",
            sql("SELECT extversion FROM pg_extension WHERE extname='timescaledb'"),
            flush=True,
        )
        sql("SELECT timescaledb_pre_restore()")
        try:
            restore(dump, cid)
        finally:
            sql("SELECT timescaledb_post_restore()")
        validate(sql, revision, fixture)
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        owned = docker("ps", "-aq", "--no-trunc", "--filter", "label=" + label)
        if owned and (not cid or owned == cid):
            docker("rm", "-f", "-v", owned)
        if docker("volume", "ls", "-q", "--filter", "label=" + label) == name:
            docker("volume", "rm", name)
        print("Temporary resources removed", name)


def interrupt(*_):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    parser.add_argument("--revision", choices=["0017", "0018", "0019"], default=REVISION)
    args = parser.parse_args()
    require(
        not os.getenv("DOCKER_HOST") and docker("context", "show") == "default",
        "Local default Docker context required",
    )
    require(not os.getenv("CI"), "Use the isolated fixture entry point in CI")
    require(args.dump.is_file() and not args.dump.is_symlink(), "Expected a regular local dump")
    signal.signal(signal.SIGTERM, interrupt)
    with args.dump.open("rb") as dump:
        exercise(dump, PROJECT, args.revision)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt):
        sys.exit("Restore test interrupted or unavailable. Check temporary resources.")
    except RuntimeError as error:
        sys.exit(str(error))
