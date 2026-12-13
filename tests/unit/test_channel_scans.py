"""Regression tests for resumable collection, without a live Douyin identity."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dtk.core.config import Config
from dtk.core.errors import UpstreamUnreachable
from dtk.services import channel_scans
from dtk.worker.ops import archive_sweep


def page(cursor, *ids):
    return SimpleNamespace(
        has_more=cursor is not None,
        cursor=cursor,
        items=[
            SimpleNamespace(content_id=i, author=SimpleNamespace(nickname="author")) for i in ids
        ],
    )


def start():
    return {"state": "running", "pages": 0, "posts": 0, "cursor": None, "token": "owner"}


def test_full_scan_continues_through_empty_and_overlapping_pages():
    state = start()
    for n in range(80):
        state = channel_scans.advance(state, page(str(n + 1), "pin", "old"), 2)
    assert state["pages"] == 80
    state = channel_scans.advance(state, page("next"), 0)
    assert state["state"] == "running"
    stalled = channel_scans.advance(state, page("79"), 0)
    assert stalled["state"] == "paused"
    assert stalled["cursor"] == "next"
    assert channel_scans.advance(state, page(None), 0)["state"] == "done"


def test_incremental_does_not_stop_at_first_pinned_post():
    state = channel_scans.advance({**start(), "anchor": "old"}, page("next", "pin", "new"), 2)
    assert state["state"] == "running"
    assert state["head"] == "new"
    assert channel_scans.advance(state, page("last", "old"), 1)["state"] == "done"


@pytest.mark.parametrize("guest", [True, False])
async def test_retry_reuses_checkpoint_and_guest_cannot_finish(monkeypatch, guest):
    scan = SimpleNamespace(progress=start())
    monkeypatch.setattr(channel_scans, "locked", AsyncMock(return_value=scan))
    wait = AsyncMock()
    monkeypatch.setattr(archive_sweep, "asyncio", SimpleNamespace(sleep=wait))
    monkeypatch.setattr(
        archive_sweep.registry,
        "resolve",
        lambda *args: SimpleNamespace(
            platform="douyin",
            endpoint="author_posts",
            params=args[1],
            parse=lambda payload: page(None, "x"),
        ),
    )
    write = AsyncMock(return_value=1)
    monkeypatch.setattr(archive_sweep.archive, "record", write)
    calls = []

    async def fetch(session, platform, endpoint, params, *, parse, **kwargs):
        calls.append(params["cursor"])
        if len(calls) == 1:
            raise UpstreamUnreachable("interrupted")
        parse({})
        return SimpleNamespace(guest_fallback=guest)

    deps = SimpleNamespace(config=Config.defaults, fetch=SimpleNamespace(fetch=fetch))
    params = {"platform": "douyin", "author_id": "author", "scan_token": "owner"}
    await archive_sweep.backfill(deps, AsyncMock(), params)
    assert calls == ["0", "0"]
    assert wait.await_args_list[1].args[0] == 2 * wait.await_args_list[0].args[0]
    assert scan.progress["state"] == ("paused" if guest else "done")
    assert write.await_count == (0 if guest else 1)
    await archive_sweep.backfill(deps, AsyncMock(), params)
    assert len(calls) == 2
