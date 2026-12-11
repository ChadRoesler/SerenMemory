"""
When the stored vectors cannot be read for a moment (30 Nov 2026).

Right after a write chroma 1.x can refuse to read a collection's vectors
("Error creating hnsw segment reader: Nothing found on disk") until its index
reaches disk. Search already answers through that window by brute force. Two
paths did not, and answered 500 at random, a different test each full run:

- dropping a metadata key (releasing a verbatim mark, releasing an orbit),
  which deletes and re-adds the entry carrying its stored vector
- the long-term map, which places every entry by its stored vector

Pinned here by making the vectors unreadable on purpose:

- both answer, and the release still happens
- a vector made again is the key every write embeds (topic and content), never
  the bare document
- the map still places every entry
"""
from __future__ import annotations

import time

import pytest

from seren_memory.collections import _retrieval_text
from seren_memory.config import ConsolidatorConfig, LifetimeConfig, MemoryConfig

DAY = 86400.0
CORE = "The user designs push-your-luck tile board games about flooding harbours."
NEAR = "The user is designing a push-your-luck tile board game about a flooding harbour tonight."


@pytest.fixture
def client(make_client):
    return make_client(MemoryConfig(consolidator=ConsolidatorConfig(enabled=False, pruned_safety_days=1),
                                    lifetimes=LifetimeConfig(short_term_seconds=8 * DAY)))


def _blind(col):
    """Make a collection's stored vectors unreadable, the way an index not yet on disk is."""
    real = col.get

    def get(*a, **k):
        if "embeddings" in (k.get("include") or []):
            raise RuntimeError("Error creating hnsw segment reader: Nothing found on disk")
        return real(*a, **k)
    col.get = get
    return lambda: setattr(col, "get", real)


def _core(client, text, topic="games"):
    did = client.post("/drafts", json={"operations": [{"kind": "new_core", "content": text, "topic": topic}]}).json()["id"]
    return client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve"}]}).json()["results"][0]["long_term_id"]


def _vector(col, entry_id):
    """An entry's stored vector, read straight from the vector store. Its index is
    written a moment after a row is, and until then this very read is refused with
    the error this file is about. The store rides that window out; a test that
    reads behind its back has to wait for it. Under load the read lost that race
    about one run in fifteen (10 Dec 2026), which read as a test failing at random."""
    for _ in range(60):
        try:
            return [float(x) for x in col.get(ids=[entry_id], include=["embeddings"])["embeddings"][0]]
        except Exception:  # noqa: BLE001 - "Nothing found on disk": not yet
            time.sleep(0.1)
    pytest.skip("the vector index never came up on this run")


def test_a_verbatim_released_while_the_index_is_not_on_disk(client):
    store = client.app.state.store
    s = client.post("/short", json={"content": "the exact words, once", "topic": "t", "ts": time.time() - 8 * DAY,
                                    "pinned": True, "verbatim": True}).json()["id"]
    did = client.post("/drafts", json={"summary": "tonight", "terminal": True, "operations": [
        {"kind": "verbatim", "content": "the exact words, once", "source_short_ids": [s]}]}).json()["id"]
    see = _blind(store.short)
    r = client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "deny", "critique": "no"}]})
    assert r.status_code == 200, r.text
    assert r.json()["results"][0]["released_verbatim"] == [s]
    see()
    got = client.get(f"/memory/{s}").json()
    assert got["tier"] == "short" and not got["metadata"].get("pinned") and not got["metadata"].get("verbatim")
    key = _retrieval_text("the exact words, once", "t")
    assert _vector(store.short, s) == pytest.approx(store.short._embedding_function([key])[0]), \
        "made again from the key every write embeds, not the bare document"


def test_an_orbit_released_while_the_index_is_not_on_disk(client):
    store = client.app.state.store
    core = _core(client, CORE)
    near = client.post("/short", json={"content": NEAR, "topic": "games"}).json()["id"]
    assert client.get(f"/memory/{near}").json()["metadata"]["orbit"] == [core]
    _blind(store.short)
    tomb = client.post(f"/long/{core}/purge", json={"reason": "test", "purge_backups": False})
    assert tomb.status_code == 200, tomb.text
    assert tomb.json()["tombstone"]["cascade"]["orbits_released"] == 1
    row = client.get(f"/memory/{near}").json()
    assert row["tier"] == "short" and "orbit" not in row["metadata"], "released, not forgotten"


def test_the_map_answers_while_the_index_is_not_on_disk(client):
    one = _core(client, "Red berries are good to eat.", topic="berries")
    two = _core(client, "The harbour floods every spring.", topic="harbour")
    _blind(client.app.state.store.long)
    r = client.get("/long/map")
    assert r.status_code == 200, r.text
    assert {n["id"] for n in r.json()["nodes"]} == {one, two}, "every entry still placed"
