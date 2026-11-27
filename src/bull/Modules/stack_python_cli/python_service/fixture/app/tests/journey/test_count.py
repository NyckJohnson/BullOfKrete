"""Journey 1, Count: read the count, increment it, and read the new count."""

from __future__ import annotations

import httpx


def test_increment_returns_the_new_count(base_url: str) -> None:
    with httpx.Client(base_url=base_url) as client:
        before = client.get("/count")
        assert before.status_code == 200
        start = before.json()["value"]
        bumped = client.post("/count/increment")
        assert bumped.status_code == 200
        assert bumped.json() == {"value": start + 1}
        after = client.get("/count")
        assert after.json() == {"value": start + 1}
