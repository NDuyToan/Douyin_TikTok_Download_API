"""Archive ordering and filtering through the authenticated HTTP route."""

import pytest

from dtk.core.db import session_scope
from dtk.models import ContentStats
from dtk.services import archive
from tests.integration import test_api_support as support
from tests.integration.test_archive_sweep import NOW, content

api_app = support.api_app
client = support.client
pytestmark = pytest.mark.integration


@pytest.mark.parametrize("direction", ["asc", "desc"])
async def test_global_order_and_null_ties(client, direction):
    await support.signed_in(client)
    posts = [
        content(str(i)).model_copy(
            update={"stats": ContentStats(digg_count=value), "created_at": NOW}
        )
        for i, value in enumerate([None, 1, 0, None, 2, 1])
    ]
    async with session_scope() as session:
        await archive.record(session, posts)
        await archive.record(session, [content("4")])
    params = {"sort": "digg_count", "direction": direction, "limit": 2, "author_name": "SOME"}
    ids = []
    for _ in range(3):
        response = await client.get("/api/v1/archive", params=params)
        result = support.envelope(response)["data"]
        ids.extend(r["content_id"] for r in result["items"])
        params["cursor"] = result["cursor"]
    assert params["cursor"] is None
    assert ids == (
        ["2", "1", "5", "4", "0", "3"] if direction == "asc" else ["4", "1", "5", "2", "0", "3"]
    )
    filtered = await client.get(
        "/api/v1/archive",
        params={
            "min_digg_count": 1,
            "max_digg_count": 1,
            "published_from": NOW.isoformat(),
            "keys_only": True,
        },
    )
    items = support.envelope(filtered)["data"]["items"]
    assert {x["content_id"] for x in items} == {"1", "5"}
    assert all(set(x) == {"platform", "content_id"} for x in items)

    # Numbered jumps use the same complete ordering as the cursor path.
    for page in (3, 1, 2, 99):
        response = await client.get(
            "/api/v1/archive",
            params={"sort": "digg_count", "direction": direction, "limit": 2, "page": page},
        )
        data = support.envelope(response)["data"]
        start = (min(page, 3) - 1) * 2
        assert data["total"] == 6 and data["page"] == min(page, 3)
        assert [row["content_id"] for row in data["items"]] == ids[start : start + 2]
    for minimum, expected in ((1, 3), (10, 0)):
        response = await client.get(
            "/api/v1/archive", params={"page": 5, "limit": 2, "min_digg_count": minimum}
        )
        data = support.envelope(response)["data"]
        assert data["total"] == expected
        assert data["page"] == (2 if expected else 1)
        assert len(data["items"]) == (1 if expected else 0)
