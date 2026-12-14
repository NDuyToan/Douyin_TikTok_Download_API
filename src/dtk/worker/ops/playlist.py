"""Read a playlist in bounded chunks. Publish a new index only after the last page."""

import asyncio
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from dtk.core.errors import DtkError, NotConfigured, UpstreamChanged
from dtk.core.types import Platform
from dtk.db.models import WatchlistEntry
from dtk.services import archive, download_requests, playlists, snapshots
from dtk.services.fetch import FetchContext
from dtk.worker import registry
from dtk.worker.ops import OperationDeps


async def scan(
    deps: OperationDeps, session: AsyncSession, params: Mapping[str, Any]
) -> dict[str, Any]:
    config = deps.config()
    if not deps.fetch or not config.get("archive.enabled"):
        raise NotConfigured("Playlist scanning requires the archive")
    mid = str(params["mix_id"])
    key = uuid.UUID(str(params["watch_id"]))
    manual = bool(params.get("manual"))
    entry = await session.get(WatchlistEntry, key)
    if not entry or entry.kind != "mix" or entry.target_id != mid:
        return {"stopped": True}
    state = entry.feed_checkpoint or {}
    resume = bool(params.get("continue_mix"))
    pending: dict[str, int | None] = dict(state.get("pending", [])) if resume else {}
    cursors = state.get("cursors", []) if resume else []
    await session.commit()
    for step in range(5):
        if not manual and (not entry.enabled or not deps.config().get("watchlist.enabled")):
            return {"stopped": True}
        if step or cursors:
            await asyncio.sleep(max(1.0, float(config.get("archive.recheck_pause_seconds"))))
        call = registry.resolve(
            "douyin.mix_posts",
            {"mix_id": mid, "count": 20, "cursor": cursors[-1] if cursors else "0"},
            config,
        )
        parsed: list[Any] = []

        def capture(payload: dict[str, Any], parse: Any = call.parse, sink: Any = parsed) -> Any:
            page = parse(payload)
            sink.append(page)
            return page

        await deps.fetch.fetch(
            session,
            call.platform,
            call.endpoint,
            call.params,
            parse=capture,
            cache_ttl=0,
            ctx=FetchContext(),
        )
        if not parsed:
            raise UpstreamChanged("mix.aweme_list")
        page = parsed[-1]
        if not page.items and not pending:
            raise UpstreamChanged("mix.empty")
        for item in page.items:
            n = playlists.episode(item, mid)
            pending[item.content_id] = pending.get(item.content_id) or n
        if len(pending) > playlists.MAX_ITEMS or len(cursors) >= 1000:
            raise UpstreamChanged("mix.limit")
        if page.has_more and (not page.cursor or page.cursor == "0" or page.cursor in cursors):
            raise UpstreamChanged("mix.cursor")
        current = await session.get(
            WatchlistEntry, key, with_for_update=True, populate_existing=True
        )
        if (
            not current
            or (not manual and not current.enabled)
            or (current.feed_checkpoint or {}) != state
        ):
            return {"stopped": True}
        entry = current
        await archive.record(session, [page], store_raw=bool(config.get("archive.store_raw")))
        for item in page.items:
            await snapshots.record_content(
                session, item, min_interval=int(config.get("snapshot.min_interval_seconds"))
            )
        state = dict(state)
        if page.items:
            first = page.items[0]
            info = (first.raw or {}).get("mix_info") or {}
            if info.get("mix_name"):
                entry.label = str(info["mix_name"])[:128]
            state["author"] = first.author.nickname
            expected = (info.get("statis") or {}).get("updated_to_episode")
            if str(expected).isdigit() and int(str(expected)) > 0:
                state["expected"] = int(str(expected))
        if page.has_more:
            cursors = [*cursors, page.cursor]
            state.update(pending=list(map(list, pending.items())), cursors=cursors)
            entry.feed_checkpoint = state
            if step == 4:
                await playlists.queue(session, entry, config, manual, continuation=True)
                return {"progress": len(pending)}
            await session.commit()
            continue
        rows, numbered = playlists.ordered(pending)
        previous = dict(state.get("rows", []))
        added = [cid for cid, _ in rows if previous and cid not in previous]
        state.update(
            rows=rows, numbered=numbered, new=added, synced=datetime.now(UTC).isoformat(), missed=0
        )
        state.pop("pending", None)
        state.pop("cursors", None)
        entry.feed_checkpoint = state
        await session.commit()
        if entry.enabled and state.get("auto") and added:
            missed = 0
            for cid in added:
                try:
                    post = await archive.get(session, "douyin", cid)
                    if not post or post.kind != "video":
                        continue
                    await download_requests.start(
                        session,
                        config=config,
                        downloader_configured=deps.downloader is not None,
                        url=None,
                        platform=Platform.DOUYIN,
                        content_id=cid,
                        skip_existing=True,
                    )
                except DtkError:
                    await session.rollback()
                    missed += 1
            if missed:
                current = await session.get(
                    WatchlistEntry, key, populate_existing=True, with_for_update=True
                )
                if current and current.feed_checkpoint == state:
                    current.feed_checkpoint = {**state, "missed": missed}
                    await session.commit()
        return {"episodes": len(rows), "added": len(added)}
    raise AssertionError("unreachable")
