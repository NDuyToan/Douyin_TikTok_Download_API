from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dtk.core.db import session_scope
from dtk.db.models import Task
from dtk.models import Page
from dtk.services import playlists, tasks
from dtk.worker.ops import archive_sweep
from tests.integration import test_api_support as support
from tests.integration.test_archive_sweep import content, deps

api_app = support.api_app
client = support.client
pytestmark = pytest.mark.integration
PATH = "/api/v1/archive/playlists"


async def test_playlist_scan(client, monkeypatch, tmp_path):
    await support.signed_in(client)
    mid = "12345"
    body = {"mix_id": mid, "action": "open"}
    monkeypatch.setattr(tasks, "enqueue", AsyncMock())
    response = await client.post(PATH, json=body)
    assert response.is_success, response.text
    cursors = []

    async def fetch(session, platform, endpoint, params, parse, **kwargs):
        cursors.append(params["cursor"])
        first = len(cursors) == 1
        items = [
            content(str(n)).model_copy(
                update={"raw": {"mix_info": {"mix_id": mid, "statis": {"current_episode": n}}}}
            )
            for n in ([3, 2] if first else [2, 1])
        ]
        parse(Page(items=items, cursor="2" if first else None, has_more=first))

    monkeypatch.setattr(archive_sweep.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(
        archive_sweep.registry,
        "resolve",
        lambda p, r, c: SimpleNamespace(platform="douyin", params=r, endpoint=p, parse=lambda x: x),
    )
    async with session_scope() as session:
        row = await playlists.lookup(session, mid)
        assert row and not row.enabled
        task = await session.get(Task, row.last_task_id)
        result = await archive_sweep.backfill(
            deps(SimpleNamespace(fetch=fetch)), session, task.params
        )
        assert result == {"episodes": 3, "added": 0}
        await tasks.finish(session, task.id, result=result)
    assert cursors == ["0", "2"]
    data = support.envelope(await client.get(PATH, params={"mix_id": mid}))["data"]
    assert [i["content_id"] for i in data["items"]] == ["1", "2", "3"]
    assert data["numbered"] and not data["running"]
    assert (
        support.envelope(await client.get(PATH, params={"aweme_id": "2"}))["data"]["mix_id"] == mid
    )
    assert (await client.post(PATH, json=body)).is_success
    tasks.enqueue.assert_awaited_once()
    assert (
        await client.post(PATH, json={**body, "action": "schedule", "interval": 7200})
    ).is_success
    assert (
        await client.get(
            PATH + "/zip", params={"mix_id": mid, "version": data["version"], "episodes": "1"}
        )
    ).status_code == 404
    from io import BytesIO
    from zipfile import ZipFile

    from dtk.db.models import MediaDownload
    from dtk.ops import capacity

    monkeypatch.setattr(capacity, "MEDIA_PATH", str(tmp_path))
    async with session_scope() as session:
        for cid in ["1", "3"]:
            (tmp_path / cid).mkdir()
            (tmp_path / cid / "video.mp4").write_bytes(cid.encode())
            session.add(
                MediaDownload(
                    platform="douyin",
                    content_id=cid,
                    author_uid="MS4wA",
                    state="done",
                    directory=cid,
                    files=[{"name": "video.mp4", "kind": "video", "state": "done"}],
                )
            )
    params = {"mix_id": mid, "version": data["version"], "episodes": "3,1"}
    response = await client.get(PATH + "/zip", params=params)
    assert response.is_success
    with ZipFile(BytesIO(response.content)) as zipped:
        assert zipped.namelist() == ["0000001_1.mp4", "0000003_3.mp4"]
        assert zipped.read(zipped.namelist()[1]) == b"3"
    params["version"] = "0" * 24
    assert (await client.get(PATH + "/zip", params=params)).is_error
