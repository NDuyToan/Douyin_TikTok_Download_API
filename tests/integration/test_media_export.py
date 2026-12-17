from io import BytesIO
from zipfile import ZipFile

import pytest

from dtk.core.db import session_scope
from dtk.db.models import MediaDownload
from dtk.ops import capacity
from dtk.services import archive
from tests.integration import test_api_support as support
from tests.integration.test_archive_sweep import content

api_app = support.api_app
client = support.client
pytestmark = pytest.mark.integration
PATH = "/api/v1/downloads/export"


async def test_stored_exports(client, monkeypatch, tmp_path):
    assert (await client.get(PATH + "/ids")).is_error
    await support.signed_in(client)
    monkeypatch.setattr(capacity, "MEDIA_PATH", str(tmp_path))
    ids = []
    async with session_scope() as session:
        await archive.record(session, [content(cid) for cid in ("101", "102")])
        for cid in ("101", "102", "103"):
            row = MediaDownload(
                platform="douyin",
                content_id=cid,
                author_uid="MS4wA",
                state="done",
                directory=cid,
                files=[
                    {"name": "video.mp4", "state": "done", "kind": "video", "bytes": 3},
                    {"name": "cover.jpg", "state": "done", "kind": "cover", "bytes": 2},
                ],
            )
            session.add(row)
            await session.flush()
            ids.append(str(row.id))
            if cid != "103":
                (tmp_path / cid).mkdir()
                (tmp_path / cid / "video.mp4").write_bytes(cid.encode())
                (tmp_path / cid / "cover.jpg").write_bytes(b"ok")
    matching = await client.get(
        PATH + "/ids", params={"q": "someone", "platform": "douyin", "state": "done"}
    )
    assert set(support.envelope(matching)["data"]["ids"]) == set(ids[:2])
    for body in [
        {"ids": [ids[1], *ids]},
        {"items": [{"platform": "douyin", "content_id": i} for i in ("102", "101", "103")]},
    ]:
        result = await client.post(PATH, json=body)
        files = support.envelope(result)["data"]["items"]
        assert [v["id"] for v in files] == ids[1::-1]
        assert sum(v["bytes"] + v["cover_bytes"] for v in files) == 10
    params = {"ids": ",".join(ids[1::-1]), "covers": "true"}
    result = await client.get(PATH, params=params)
    assert result.is_success
    with ZipFile(BytesIO(result.content)) as z:
        assert z.namelist() == [
            f"someone-douyin-{i}.{ext}" for i in ("102", "101") for ext in ("mp4", "jpg")
        ]
        assert z.testzip() is None
    for mode, expected in [("mp4", b"101"), ("cover", b"ok")]:
        response = await client.get(PATH, params={"ids": ids[0], "mode": mode})
        assert response.content == expected
    assert (await client.get(PATH, params={"ids": ids[2]})).status_code == 404
    assert (await client.get(PATH, params={"ids": "../file"})).is_error
    assert (await client.post(PATH, json={"ids": ids * 167})).is_error
    (tmp_path / "101" / "video.mp4").unlink()
    assert (await client.get(PATH, params=params)).status_code == 404
