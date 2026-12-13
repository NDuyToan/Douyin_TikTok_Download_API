"""One shared, resumable Douyin scan per author. Each task owns one generation."""

import uuid
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dtk.core.errors import InvalidParam
from dtk.db.models import ChannelScan, Task
from dtk.services import tasks

ENDPOINT = "archive.backfill"


async def locked(session: AsyncSession, author: str) -> ChannelScan:
    return await session.get_one(ChannelScan, author, with_for_update=True, populate_existing=True)


async def schedule(session: AsyncSession, scan: ChannelScan, config: Any) -> None:
    """Commit the next task atomically with the cursor. Stale deliveries lose ownership."""
    await tasks.refuse_when_queue_full(config, endpoint=ENDPOINT)
    token = uuid.uuid4().hex
    ident = await tasks.create(
        session,
        ENDPOINT,
        {
            "platform": "douyin",
            "author_id": scan.author_id,
            "scan_token": token,
        },
    )
    scan.progress = {
        **scan.progress,
        "token": token,
        "task": str(ident),
        "state": "running",
        "error": "",
    }
    await session.commit()
    await tasks.enqueue(ident, endpoint=ENDPOINT)


async def status(session: AsyncSession, author: str) -> dict[str, Any]:
    scan = await session.get(ChannelScan, author)
    data = dict(scan.progress) if scan else {"state": "idle"}
    if data["state"] == "running":
        task = await session.get(Task, uuid.UUID(data["task"]))
        if not task or task.state in ("failed", "done"):
            data.update(state="paused", error="TASK_INTERRUPTED")
    return {
        "author_id": author,
        **{k: data.get(k) for k in ("state", "pages", "posts", "error", "mode", "nickname")},
    }


async def control(session: AsyncSession, author: str, action: str, config: Any) -> dict[str, Any]:
    await session.execute(
        insert(ChannelScan)
        .values(author_id=author, progress={"state": "idle"})
        .on_conflict_do_nothing()
    )
    scan = await locked(session, author)
    data = scan.progress
    state = (await status(session, author))["state"]
    if action == "pause":
        if state == "running":
            scan.progress = {**data, "state": "paused", "token": None}
            await session.commit()
    elif state != "running":
        if action == "resume":
            if state != "paused":
                raise InvalidParam("No interrupted scan to resume")
        else:
            if action == "update" and state != "done":
                raise InvalidParam("Complete a scan before updating")
            scan.progress = {
                "pages": 0,
                "posts": 0,
                "cursor": None,
                "mode": action,
                "anchor": data.get("head") if action == "update" else None,
            }
        await schedule(session, scan, config)
    return await status(session, author)


def advance(data: dict[str, Any], page: Any, written: int) -> dict[str, Any]:
    """The last item on the previous first page is less sensitive to pinned posts.
    If it disappears, keep walking all the way to the end.
    """
    result = {**data, "pages": data["pages"] + 1, "posts": data["posts"] + written}
    ids = [item.content_id for item in page.items]
    if ids and not data.get("head"):
        result.update(head=ids[-1], nickname=page.items[0].author.nickname)
    if not page.has_more or data.get("anchor") in ids:
        result.update(state="done", cursor=None)
    elif not page.cursor or page.cursor == "0" or page.cursor in data.get("recent", []):
        result.update(state="paused", error="CURSOR_STALLED")
    else:
        result.update(cursor=page.cursor, recent=[*data.get("recent", [])[-63:], page.cursor])
    return result
