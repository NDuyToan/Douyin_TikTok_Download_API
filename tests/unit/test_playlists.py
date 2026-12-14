import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from dtk.core.config import Config
from dtk.core.errors import UpstreamChanged
from dtk.services import playlists
from dtk.worker import registry


def test_mix_cursor_and_numbering():
    payload = json.loads(Path("tests/fixtures/douyin/user_posts_page1.json").read_text())
    payload.update(cursor=20, has_more=1)
    payload["aweme_list"][0]["mix_info"] = {
        "mix_id": 7713948515969271851,
        "statis": {"current_episode": 12},
    }
    mid = "7713948515969271851"
    call = registry.resolve(
        "douyin.mix_posts", {"mix_id": mid, "cursor": "0", "count": 20}, Config.defaults()
    )
    assert call.params["mix_id"] == mid
    page = call.parse(payload)
    assert page.cursor == "20"
    assert page.items[0].mix_id == mid
    assert playlists.episode(page.items[0], mid) == 12
    with pytest.raises(UpstreamChanged):
        playlists.episode(page.items[0], "2")
    assert playlists.episode(SimpleNamespace(raw={}, title="\u7b2c2\u96c6"), mid) == 2
    assert playlists.ordered({"11": 12, "22": 2}) == ([["22", 2], ["11", 12]], True)
    for uncertain in [None, 2]:
        assert playlists.ordered({"11": uncertain, "22": 2}) == ([["11", 1], ["22", 2]], False)


def test_zip_stream(tmp_path):
    files = []
    for n in [2, 10]:
        path = tmp_path / str(n)
        path.write_bytes(bytes([n]) * 300000)
        files.append((f"{n:07d}.mp4", path))
    with ZipFile(BytesIO(b"".join(playlists.stream_zip(files)))) as z:
        assert z.namelist() == ["0000002.mp4", "0000010.mp4"]
        assert z.testzip() is None
        assert z.read(z.namelist()[0]) == files[0][1].read_bytes()
