"""Douyin author playlists. The watch row owns the index, Library owns each post."""

import hashlib
import re
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, cast
from zipfile import ZipFile

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from dtk.core.errors import InvalidParam, NotFound, UpstreamChanged
from dtk.db.models import ArchivedContent, Task, WatchlistEntry
from dtk.services import downloads, tasks, watchlist

ENDPOINT = "archive.backfill"
MAX_ITEMS = 10000


def episode(item: Any, mix_id: str) -> int | None:
    info = (item.raw or {}).get("mix_info") or {}
    if info.get("mix_id") and str(info["mix_id"]) != mix_id:
        raise UpstreamChanged("mix_info.mix_id")
    raw = (info.get("statis") or {}).get("current_episode")
    if raw and re.fullmatch(r"[1-9][0-9]{0,6}", str(raw)):
        return int(raw)
    match = re.match(r"^\s*\u7b2c\s*([0-9]{1,7})\s*\u96c6", item.title or item.description or "")
    return int(match[1]) if match and int(match[1]) else None


def ordered(items: dict[str, int | None]) -> tuple[list[list[Any]], bool]:
    """Only trust a complete unique numbering. Never sort by date, likes or video id."""
    numbered = bool(items) and None not in items.values() and len(set(items.values())) == len(items)
    if numbered:
        return [[k, v] for k, v in sorted(items.items(), key=lambda kv: kv[1] or 0)], True
    return [[key, index] for index, key in enumerate(items, 1)], False


def version(rows: list[list[Any]]) -> str:
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:24]


def query() -> Any:
    return select(WatchlistEntry).where(
        WatchlistEntry.platform == "douyin", WatchlistEntry.kind == "mix"
    )


async def lookup(session: AsyncSession, mid: str, *, lock: bool = False) -> WatchlistEntry | None:
    q = query().where(WatchlistEntry.target_id == mid)
    return await session.scalar(q.with_for_update() if lock else q)


async def active(session: AsyncSession, entry: WatchlistEntry) -> bool:
    if not entry.last_task_id:
        return False
    task = await session.get(Task, entry.last_task_id)
    return bool(task and task.state in ("queued", "running"))


async def queue(
    session: AsyncSession,
    entry: WatchlistEntry,
    config: Any,
    manual: bool,
    continuation: bool = False,
) -> None:
    await tasks.refuse_when_queue_full(config, endpoint=ENDPOINT)
    _, params = watchlist.task_for(entry)
    task_id = await tasks.create(
        session, ENDPOINT, {**params, "manual": manual, "continue_mix": continuation}
    )
    if continuation:
        entry.last_task_id = task_id
    else:
        await watchlist.mark_submitted(session, entry.id, task_id)
    await session.commit()
    try:
        await tasks.enqueue(task_id, endpoint=ENDPOINT)
    except Exception:
        await tasks.settle_unpublished(session, task_id, "playlist enqueue failed")
        raise


async def command(session: AsyncSession, body: Any, config: Any, user: uuid.UUID) -> dict[str, Any]:
    row = await lookup(session, body.mix_id, lock=True)
    floor = int(config.get("watchlist.min_interval_seconds"))
    if row is None:
        if body.action not in ("open", "refresh"):
            raise NotFound("Scan the playlist first")
        row = await watchlist.add(
            session,
            platform="douyin",
            kind="mix",
            target_id=body.mix_id,
            label=body.name,
            interval_seconds=max(7200, floor),
            floor=floor,
            created_by=user,
        )
        row.enabled = False
        row.feed_checkpoint = {"expected": body.expected}
    data = row.feed_checkpoint or {}
    if body.action == "schedule":
        if not data.get("rows") or await active(session, row):
            raise InvalidParam("Wait for the first successful scan")
        if body.interval and body.interval < floor:
            raise InvalidParam("Interval below server minimum")
        row.enabled = bool(body.interval)
        if body.interval:
            from datetime import timedelta

            row.interval_seconds = body.interval
            row.next_run_at = datetime.now(UTC) + timedelta(seconds=body.interval)
        row.feed_checkpoint = {**data, "auto": bool(body.interval and body.auto), "new": []}
        await session.commit()
    elif not (body.action == "open" and data.get("rows")) and not await active(session, row):
        await queue(session, row, config, True)
    return {"mix_id": row.target_id}


async def read(session: AsyncSession, mid: str | None) -> dict[str, Any]:
    if not mid:
        entries = await session.scalars(query().order_by(WatchlistEntry.created_at.desc()))
        return {
            "items": [
                {
                    "mix_id": e.target_id,
                    "name": e.label,
                    "owner_name": (e.feed_checkpoint or {}).get("author"),
                    "item_count": len((e.feed_checkpoint or {}).get("rows", [])),
                    "enabled": e.enabled,
                }
                for e in entries
            ]
        }
    entry = await lookup(session, mid)
    if not entry:
        raise NotFound("Playlist not scanned")
    state = entry.feed_checkpoint or {}
    rows = state.get("rows", [])
    ids = [cid for cid, _ in rows]
    posts = {
        post.content_id: post
        for post in await session.scalars(
            select(ArchivedContent)
            .where(ArchivedContent.platform == "douyin", ArchivedContent.content_id.in_(ids))
            .options(defer(ArchivedContent.raw), defer(ArchivedContent.media))
        )
    }
    stored = await downloads.stored_for(session, [("douyin", cid) for cid in ids])
    new = set(state.get("new", []))
    result = []
    for cid, n in rows:
        post = posts.get(cid)
        result.append(
            {
                "content_id": cid,
                "episode": n,
                "title": post.title if post else None,
                "kind": post.kind if post else None,
                "cover": post.cover_url if post else None,
                "date": post.platform_created_at.isoformat()
                if post and post.platform_created_at
                else None,
                "likes": post.digg_count if post else None,
                "shares": post.share_count if post else None,
                "duration": post.duration_ms if post else None,
                "stored": stored.get(("douyin", cid)),
                "new": cid in new,
            }
        )
    task = await session.get(Task, entry.last_task_id) if entry.last_task_id else None
    return {
        "items": result,
        "version": version(rows),
        "name": entry.label,
        "interval": entry.interval_seconds if entry.enabled else 0,
        "running": bool(task and task.state in ("queued", "running")),
        "failed": bool(task and task.state == "failed"),
        "progress": len(state.get("pending", [])),
        **{
            key: state.get(key)
            for key in ("numbered", "expected", "author", "auto", "synced", "missed")
        },
    }


class Sink:
    """Non-seekable ZIP output. Drain after each block so no temporary archive is needed."""

    def __init__(self) -> None:
        self.buffer = bytearray()

    def write(self, chunk: bytes) -> int:
        self.buffer.extend(chunk)
        return len(chunk)

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        data = bytes(self.buffer)
        self.buffer.clear()
        return data


def stream_zip(files: Sequence[tuple[str, Path]]) -> Iterator[bytes]:
    sink = Sink()
    with ZipFile(cast(IO[bytes], sink), "w") as output:
        for name, path in files:
            with path.open("rb") as source, output.open(name, "w", force_zip64=True) as dest:
                while block := source.read(256 * 1024):
                    dest.write(block)
                    yield sink.drain()
            yield sink.drain()
    yield sink.drain()


async def zip_files(
    session: AsyncSession, mid: str, revision: str, episodes: str
) -> list[tuple[str, Path]]:
    from dtk.db.models import MediaDownload
    from dtk.ops import capacity

    entry = await lookup(session, mid)
    rows = ((entry.feed_checkpoint if entry else None) or {}).get("rows", [])
    if not rows or version(rows) != revision:
        raise InvalidParam("Playlist changed. Reload before downloading.")
    numbers = {int(n) for n in episodes.split(",")}
    selected = [(cid, n) for cid, n in rows if n in numbers]
    if len(selected) != len(numbers) or len(selected) > 500:
        raise InvalidParam("Select up to 500 available episodes")
    stored = await downloads.stored_for(session, [("douyin", cid) for cid, _ in selected])
    ids = [uuid.UUID(item["download_id"]) for item in stored.values()]
    directories = {
        str(row.id): row.directory
        for row in await session.scalars(
            select(MediaDownload).where(
                MediaDownload.id.in_(ids), MediaDownload.files_removed_at.is_(None)
            )
        )
    }
    root = Path(capacity.MEDIA_PATH).resolve()
    files = []
    for cid, n in selected:
        record = stored.get(("douyin", cid), {})
        directory = directories.get(record.get("download_id", ""))
        if not directory or not record.get("video") or not re.fullmatch("[0-9]+", cid):
            raise NotFound("Save all selected videos before exporting")
        path = (root / directory / record["video"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise NotFound("Missing media file")
        files.append((f"{n:07d}_{cid}.mp4", path))
    return files


async def local_mix(session: AsyncSession, cid: str) -> str | None:
    raw_id = await session.scalar(
        select(ArchivedContent.raw["mix_info"]["mix_id"].astext).where(
            ArchivedContent.platform == "douyin", ArchivedContent.content_id == cid
        )
    )
    if raw_id and re.fullmatch("[0-9]{1,24}", raw_id):
        return str(raw_id)
    # Raw storage is optional. The compact index also remembers membership.
    return await session.scalar(
        select(WatchlistEntry.target_id)
        .where(
            WatchlistEntry.platform == "douyin",
            WatchlistEntry.kind == "mix",
            WatchlistEntry.feed_checkpoint["rows"].contains([[cid]]),
        )
        .limit(1)
    )
