"""
The lookup by topic keeps each tier's tags (3 Dec 2026).

POST /by_topic read every row of every tier on every call, documents and all,
and is asked about three times per federated search. Now a tier's tags are
read once and again only after that tier is written to. Pinned here:

- a tier is read once however often it is asked, and again after a write to it
- what was written, retagged or removed since the last lookup is seen at once
- a hit carries its document, read for the rows handed back and no others
- nothing a caller does to a hit changes what is kept
- a question asked again is not embedded again, and only the last few are held
"""
from __future__ import annotations

import pytest

from seren_memory.config import ConsolidatorConfig, MemoryConfig


@pytest.fixture
def client(make_client):
    return make_client(MemoryConfig(consolidator=ConsolidatorConfig(enabled=False)))


def _short(client, text, topic):
    r = client.post("/short", json={"content": text, "topic": topic})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _by_topic(client, topics, **kw):
    r = client.post("/by_topic", json={"topics": topics, "n_results": 10, **kw})
    assert r.status_code == 200, r.text
    return r.json()["hits"]


def _count_reads(store):
    reads = []
    read = store.tags._read

    def counting(tier):
        reads.append(tier)
        return read(tier)
    store.tags._read = counting
    return reads


def test_a_tier_is_read_once_and_again_only_after_it_is_written_to(client):
    store = client.app.state.store
    _short(client, "the kettle whistled at dawn", "kitchen, morning")
    reads = _count_reads(store)
    for _ in range(3):
        assert len(_by_topic(client, ["kitchen"], include_near=False, include_long=False)) == 1
    assert reads == ["short"], "asked three times, read once"
    _short(client, "the garden gate was left open", "garden")
    assert reads == ["short"], "a write reads nothing by itself"
    _by_topic(client, ["kitchen"], include_near=False, include_long=False)
    assert reads == ["short", "short"], "and the next lookup reads that tier again"
    _by_topic(client, ["kitchen"])                                  # near and long, first time
    assert sorted(reads) == ["long", "near", "short", "short"], "a tier nobody wrote to is not read twice"


def test_what_changed_since_the_last_lookup_is_seen_at_once(client):
    store = client.app.state.store
    first = _short(client, "the kettle whistled at dawn", "kitchen")
    assert [h["id"] for h in _by_topic(client, ["kitchen"])] == [first]
    second = _short(client, "the kitchen window sticks in winter", "kitchen, house")
    assert {h["id"] for h in _by_topic(client, ["kitchen"])} == {first, second}, "written since: found"
    meta = store.short.get(ids=[first], include=["metadatas"])["metadatas"][0]
    store.short.update(ids=[first], metadatas=[{**meta, "topic": "morning"}])
    assert [h["id"] for h in _by_topic(client, ["kitchen"])] == [second], "retagged since: gone from the old tag"
    assert [h["id"] for h in _by_topic(client, ["morning"])] == [first], "and there under the new one"
    store.short.delete(ids=[second])
    assert _by_topic(client, ["kitchen"]) == [], "removed since: gone"


def test_a_hit_carries_its_document_and_no_document_is_kept(client):
    store = client.app.state.store
    kept_id = _short(client, "the kettle whistled at dawn", "kitchen")
    for i in range(5):
        _short(client, f"an unrelated note number {i}", "other")
    hits = _by_topic(client, ["kitchen"], query="what whistled")
    assert [h["content"] for h in hits] == ["the kettle whistled at dawn"]
    assert hits[0]["raw_distance"] is not None, "and with a question, its distance to it"
    kept = store.tags.of("short")
    assert len(kept) == 6 and all(len(row) == 3 for row in kept), "id, metadata, tags: no document among them"
    assert next(tags for rid, _m, tags in kept if rid == kept_id) == frozenset({"kitchen"})


def test_a_caller_cannot_change_what_is_kept(client):
    store = client.app.state.store
    _short(client, "the kettle whistled at dawn", "kitchen")
    rows = store.query_by_topic(["kitchen"], 5)
    rows[0]["metadata"]["topic"] = "scribbled over"
    rows[0]["metadata"]["new"] = True
    again = store.query_by_topic(["kitchen"], 5)
    assert again[0]["metadata"]["topic"] == "kitchen" and "new" not in again[0]["metadata"]


def test_a_question_asked_again_is_not_embedded_again(client):
    store = client.app.state.store
    a = store._question_vector("what whistled")
    assert store._question_vector("what whistled") is a, "the same question, the same vector, no second model call"
    for i in range(40):
        store._question_vector(f"question {i}")
    assert len(store._asked) == 16 and "what whistled" not in store._asked, "only the last few are held"
