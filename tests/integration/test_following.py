"""Following uses the archive, with personal read state and independent checkpoints."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from dtk.core.db import session_scope
from dtk.models import Page
from dtk.services import archive, watchlist
from dtk.worker.ops import archive_sweep
from tests.integration import test_api_support as support
from tests.integration.test_archive_sweep import content, deps

api_app = support.api_app
client = support.client
pytestmark = pytest.mark.integration
WATCH = "/api/v1/admin/watchlist"
READ = "/api/v1/archive/following/read"


async def test_group_and_personal_read_state(client):
    await support.signed_in(client)
    created = await client.post(
        WATCH,
        json={
            "platform": "douyin",
            "kind": "author",
            "target_id": "MS4wA",
            "category": " Pets ",
            "interval_seconds": 7200,
            "pages": 5,
        },
    )
    assert created.status_code == 201, created.text
    key = support.envelope(created)["data"]["id"]
    now = datetime.now(UTC)
    posts = [
        content(str(i)).model_copy(update={"created_at": now + timedelta(hours=i)})
        for i in (-1, 1, 2)
    ]
    async with session_scope() as session:
        await archive.record(session, posts)
        await session.execute(
            text("""INSERT INTO content_snapshots(ts,platform,content_type,content_id,digg_count)
            VALUES (now()-interval '1 hour','douyin','video','2',2),(now(),'douyin','video','2',42)""")
        )

    async def fresh(group):
        response = await client.get(
            "/api/v1/archive", params={"feed": "new", "category": group, "sort": "growth"}
        )
        return support.envelope(response)["data"]["items"]

    row = support.envelope(await client.get(WATCH))["data"]["items"][0]
    assert (row["category"], row["videos"], row["unread"]) == ("Pets", 3, 2)
    items = await fresh("Pets")
    assert len(items) == 2 and items[0]["growth"] == 40 and items[1]["growth"] is None
    assert not await fresh("Other")
    assert (await client.post(READ, json={})).is_error
    for expected in (1, 0):
        response = await client.post(READ, json={"content_id": "1"})
        assert support.envelope(response)["data"]["marked"] == expected
    assert len(await fresh("Pets")) == 1
    assert (
        await client.patch(f"{WATCH}/{key}", json={"category": "Cats", "refresh": True})
    ).is_success
    assert not await fresh("Pets")
    assert len(await fresh("Cats")) == 1
    await client.post(READ, json={"all_unread": True, "category": "Cats"})
    assert not await fresh("Cats")
    await support.signed_in(client, username="reader2")
    assert len(await fresh("Cats")) == 2


async def test_incremental_follow_resumes_at_page_budget(api_app, monkeypatch):
    cursors = []

    async def fetch(session, platform, endpoint, params, parse, **kwargs):
        cursors.append(params["cursor"])
        item, cursor = [("1", "a"), ("4", "b"), ("3", "c"), ("1", "d")][len(cursors) - 1]
        parse(Page(items=[content(item)], cursor=cursor, has_more=True))

    monkeypatch.setattr(archive_sweep.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(
        archive_sweep.registry,
        "resolve",
        lambda p, r, c: SimpleNamespace(platform="douyin", params=r, endpoint=p, parse=lambda x: x),
    )
    async with session_scope() as session:
        entry = await watchlist.add(
            session,
            platform="douyin",
            kind="author",
            target_id="MS4wA",
            interval_seconds=7200,
            floor=900,
            pages=2,
        )
        endpoint, params = watchlist.task_for(entry)
        assert endpoint == "archive.backfill"
    for complete in (True, False, True):
        async with session_scope() as session:
            result = await archive_sweep.backfill(
                deps(SimpleNamespace(fetch=fetch)), session, params
            )
            assert result["complete"] is complete
    assert cursors == ["0", "0", "b", "c"]
