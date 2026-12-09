"""
What stands behind a core is kept (8 Dec 2026).

Every search that returned a core read the whole long tier, documents and
all, to count that core's satellites and find the newest. On a store of a
thousand long rows that was about a fifth of a second of a half-second search.
Now what hangs on what is kept, as each tier's tags are, and read again only
after the long tier is written to. Pinned here:

- once the shape is kept, a search reads no whole tier: only rows by id
- the surroundings say what they said: the count, the newest, the satellites
  that ride (newest first, the one the core was found through in front), and
  the core it superseded
- a satellite attached since the last search is seen at once
- with the surroundings not asked for inline, no document is read for them
"""
from __future__ import annotations

import pytest

from seren_memory.config import ConsolidatorConfig, MemoryConfig


@pytest.fixture
def client(make_client):
    return make_client(MemoryConfig(consolidator=ConsolidatorConfig(enabled=False)))


def _core(client, text, topic="harbour"):
    did = client.post("/drafts", json={"operations": [{"kind": "new_core", "content": text, "topic": topic}]}).json()["id"]
    return client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve"}]}).json()["results"][0]["long_term_id"]


def _attach(client, cid, text, topic="harbour"):
    did = client.post("/drafts", json={"operations": [{"kind": "attach", "content": text, "topic": topic, "target_core_id": cid}]}).json()["id"]
    r = client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve", "restate": False}]})
    assert r.status_code == 200, r.text
    return r.json()["results"][0]["satellite_id"]


def _search(client, **kw):
    r = client.post("/search", json={"query": "the harbour gate", "n_results": 5, "include_short": False, "include_near": False, **kw})
    assert r.status_code == 200, r.text
    return r.json()["hits"]


def _watch_reads(store):
    """Record every read of the long tier: (asked by id?, what it included)."""
    reads = []
    real = store.long.get

    def get(*a, **k):
        reads.append((bool(k.get("ids")), tuple(k.get("include") or ())))
        return real(*a, **k)
    store.long.get = get
    return reads


def test_once_the_shape_is_kept_a_search_reads_no_whole_tier(client):
    store = client.app.state.store
    cid = _core(client, "The harbour gate opens at dawn.")
    for i in range(4):
        _attach(client, cid, f"episode {i}: the harbour gate was opened by hand that morning")
    _search(client, with_surroundings=True)                       # the first search after a write keeps the shape
    reads = _watch_reads(store)
    hit = next(h for h in _search(client, with_surroundings=True) if h["id"] == cid)
    assert hit["surroundings"]["satellites"] == 4 and len(hit["surroundings"]["recent"]) == 3
    whole = [r for r in reads if not r[0]]
    assert whole == [], f"a whole-tier read on a search with nothing written since: {whole}"
    assert any(r[0] and "documents" in r[1] for r in reads), "the rows that ride are read, by id"


def test_the_surroundings_say_what_they_said(client):
    cid = _core(client, "The harbour gate opens at dawn.")
    sats = [_attach(client, cid, f"episode {i}: the harbour gate was opened by hand that morning") for i in range(4)]
    hit = next(h for h in _search(client, with_surroundings=True) if h["id"] == cid)
    s = hit["surroundings"]
    assert s["satellites"] == 4 and s["latest_satellite_at"] and s["supersedes"] is None
    ids = [r["id"] for r in s["recent"]]
    assert len(ids) == 3 and set(ids) <= set(sats)
    via = (hit.get("matched_via") or {}).get("id")
    if via in ids:
        assert ids[0] == via, "the episode the core was found through rides first"
    assert all(r["content"].startswith("episode ") and r["created_at"] for r in s["recent"]), "each with its words and its date"
    counted = next(h for h in _search(client) if h["id"] == cid)["surroundings"]
    assert counted["satellites"] == 4 and "recent" not in counted, "not asked for inline: the count and no rows"


def test_a_satellite_attached_since_the_last_search_is_seen_at_once(client):
    cid = _core(client, "The harbour gate opens at dawn.")
    _attach(client, cid, "episode 0: the harbour gate was opened by hand that morning")
    assert next(h for h in _search(client) if h["id"] == cid)["surroundings"]["satellites"] == 1
    late = _attach(client, cid, "episode 1: the harbour gate stuck in the frost")
    s = next(h for h in _search(client, with_surroundings=True) if h["id"] == cid)["surroundings"]
    assert s["satellites"] == 2 and late in [r["id"] for r in s["recent"]]


def test_no_document_is_read_for_surroundings_nobody_asked_to_see(client):
    store = client.app.state.store
    cid = _core(client, "The harbour gate opens at dawn.")
    _attach(client, cid, "episode 0: the harbour gate was opened by hand that morning")
    _search(client)
    reads = _watch_reads(store)
    assert next(h for h in _search(client) if h["id"] == cid)["surroundings"]["satellites"] == 1
    assert reads == [], f"counting satellites needs nothing read once the shape is kept: {reads}"
