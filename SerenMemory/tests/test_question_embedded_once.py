"""
A question is embedded once per search (4 Dec 2026).

One search asked each tier with the question as text, so the store embedded
it for every tier, and again for the rows the word lane found: five model
calls for the one question, 0.3s each on a small box, 1.5s of a 1.85s search.
Now the question is embedded once and every tier is asked with that vector.
Pinned here:

- one search over three tiers, the word lane off or on: the question goes to
  the embedder once
- the same question asked again is not embedded again
- the answer is the one a search by text gives: the same rows, the same distances
- an embedder with a way of its own for a question is asked that way, as the
  store asks it
- vectors from one embedder are not kept for another

Everything runs on the suite's hash embedder: no model, no network.
"""
from __future__ import annotations

import inspect
import time

import pytest

from seren_memory import ranking
from seren_memory.config import ConsolidatorConfig, MemoryConfig, StorageConfig

from .conftest import FakeEmbedder

Q = "passphrase quillfeather"
STORM = ("On the night of the storm we talked for hours about boats and tides and gulls and salt and rope and "
         "lanterns and nets and the long walk home, and at the very end he gave me the passphrase quillfeather.")


class Counting(FakeEmbedder):
    """The suite's embedder, saying what it was handed. The list is the
    class's: a store may build its own copy of an embedder from its config."""
    seen: list[list[str]] = []

    def __call__(self, input):
        Counting.seen.append(list(input))
        return super().__call__(input)


class QuestionsItsOwnWay(Counting):
    """An embedder that embeds a question another way than a document, as
    some models do with a prefix."""

    def embed_query(self, input):
        return super().__call__([f"question about {text}" for text in input])


@pytest.fixture
def fake_embedder():
    Counting.seen = []
    return Counting()


@pytest.fixture(autouse=True)
def lane_off_afterwards():
    yield
    ranking.configure(words={"weight": 0.0})


def _client(make_client, weight: float):
    return make_client(MemoryConfig(storage=StorageConfig(words_weight=weight),
                                    consolidator=ConsolidatorConfig(enabled=False)))


def _three_tiers(client) -> None:
    """Rows in every tier: a crowd of shorts with one long row behind them
    that only its words find, an open intent, and a core with an episode."""
    assert client.post("/short", json={"content": STORM, "topic": "t"}).status_code == 200
    for i in range(14):
        assert client.post("/short", json={"content": f"the passphrase for door {i}", "topic": "t"}).status_code == 200
    assert client.post("/near", json={"intent": "ask for the passphrase again", "topic": "t"}).status_code == 200
    did = client.post("/drafts", json={"operations": [
        {"kind": "new_core", "content": "The user keeps a boat in the harbour.", "topic": "t"}]}).json()["id"]
    cid = client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve"}]}).json()["results"][0]["long_term_id"]
    did = client.post("/drafts", json={"operations": [
        {"kind": "attach", "content": STORM, "topic": "t", "target_core_id": cid}]}).json()["id"]
    r = client.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve", "restate": False}]})
    assert r.status_code == 200, r.text


def _times_embedded(text: str) -> int:
    return sum(1 for call in Counting.seen for t in call if t == text)


def _search(client, q):
    r = client.post("/search", json={"query": q, "n_results": 5})
    assert r.status_code == 200, r.text
    assert r.json()["searched_tiers"] == ["short", "near", "long"]
    return r.json()["hits"]


@pytest.mark.parametrize("weight", [0.0, 1.0], ids=["the word lane off", "the word lane on"])
def test_one_search_embeds_the_question_once(make_client, weight):
    c = _client(make_client, weight)
    _three_tiers(c)
    Counting.seen.clear()
    assert _search(c, Q), "and it found something"
    assert _times_embedded(Q) == 1, Counting.seen
    if weight:
        assert c.app.state.store.words._built, "the lane was on: rows were looked up by their words too"
    _search(c, Q)
    assert _times_embedded(Q) == 1, "asked again: not embedded again"
    _search(c, "another question altogether")
    assert _times_embedded("another question altogether") == 1


def _by_text(col, **kw):
    """The vector store's own search by text, to compare against. Its index is
    written a moment after a row is; the store answers by brute force until
    then (MemoryStore.query), and this waits."""
    for _ in range(60):
        try:
            return col.query(include=["distances"], **kw)
        except Exception:  # noqa: BLE001 - "Nothing found on disk": not yet
            time.sleep(0.1)
    pytest.skip("the vector index never came up on this run")


def _same(mine: list[dict], by_text: dict, what: str) -> None:
    theirs = [float(d) for d in by_text["distances"][0]]
    assert len(set(round(d, 4) for d in theirs)) == len(theirs), f"{what}: two rows at one distance prove no order"
    assert [h["id"] for h in mine] == by_text["ids"][0], what
    assert [h["distance"] for h in mine] == pytest.approx(theirs, abs=1e-5), what


def test_the_answer_is_the_one_a_search_by_text_gives(make_client):
    c = _client(make_client, 0.0)
    q = "harbour gate dawn"
    for text in ("harbour gate", "the harbour gate opens at dawn",
                 "the harbour gate opens at dawn for the boats and the gulls and the nets",
                 "a quiet walk in the garden at dusk", "the garden gate squeaks"):
        assert c.post("/short", json={"content": text, "topic": "t"}).status_code == 200
    assert c.post("/near", json={"intent": "be at the harbour gate by dawn", "topic": "t"}).status_code == 200
    did = c.post("/drafts", json={"operations": [
        {"kind": "new_core", "content": "The harbour gate opens at dawn.", "topic": "t"},
        {"kind": "new_core", "content": "The user keeps bees behind the garden gate.", "topic": "t"}]}).json()["id"]
    r = c.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve"}, {"op": 1, "verdict": "approve"}]})
    assert r.status_code == 200, r.text
    store = c.app.state.store
    for tier, col in (("short", store.short), ("near", store.near), ("long", store.long)):
        n = min(4, col.count())
        _same(store.query(tier, q, n), _by_text(col, query_texts=[q], n_results=n), tier)
    some = [h["id"] for h in store.query("short", q, 5)][1:4]
    _same(store.query_ids("short", q, some), _by_text(store.short, query_texts=[q], ids=some, n_results=len(some)),
          "rows asked for by id")


def test_a_question_is_embedded_the_way_the_store_embeds_a_question(make_client, tmp_path):
    from seren_memory.app import create_app
    from fastapi.testclient import TestClient

    Counting.seen = []
    ef = QuestionsItsOwnWay()
    cfg = MemoryConfig(storage=StorageConfig(persist_dir=str(tmp_path)), consolidator=ConsolidatorConfig(enabled=False))
    with TestClient(create_app(cfg, embedding_function=ef, _allow_store_reset=True)) as c:
        for text in ("the harbour gate opens at dawn", "a question about nothing much", "the gulls are loud today, harbour"):
            assert c.post("/short", json={"content": text, "topic": "t"}).status_code == 200
        store = c.app.state.store
        q = "harbour gate"
        _same(store.query("short", q, 3), _by_text(store.short, query_texts=[q], n_results=3), "its own way")
        # Whichever way this store embeds a question, the search embeds it the
        # same way: the distances above are the proof. Where the store asks an
        # embedder for a question's own vector, that is the vector kept.
        if "is_query" in inspect.signature(store.short._embed).parameters:
            as_document = FakeEmbedder()([q])[0]
            its_own_way = [float(x) for x in ef.embed_query(input=[q])[0]]
            assert its_own_way != pytest.approx(as_document), "the two ways differ, or this proves nothing"
            assert store._question_vector(q) == pytest.approx(its_own_way)


def test_vectors_from_one_embedder_are_not_kept_for_another(make_client):
    c = _client(make_client, 0.0)
    store = c.app.state.store
    first = store._question_vector(Q)
    assert store._question_vector(Q) is first

    class Other(FakeEmbedder):
        def __call__(self, input):
            return [[float(x) for x in reversed(list(v))] for v in super().__call__(input)]

    store.short._embedding_function = Other()
    second = store._question_vector(Q)
    assert second == pytest.approx(list(reversed(first))), "embedded again, by the embedder the store has now"
    assert list(store._asked) == [Q] and store._asked[Q] is second, "and nothing of the other one's is kept"


class BareCallable:
    """An embedder that is only a callable: it has no embed_query for the
    store to ask. The store's own search by text fails on one of these, and the
    brute-force fallback used to rescue that search with a plain call. 5.13.0
    sent the fallback through the question's vector too, and an embedder like
    this found nothing at all (6 Dec 2026, seen in another project's tests)."""

    def __init__(self) -> None:
        pass

    @classmethod
    def name(cls) -> str:
        return "bare-callable-test"

    def get_config(self) -> dict:
        return {}

    @classmethod
    def build_from_config(cls, config: dict) -> "BareCallable":
        return cls()

    def __call__(self, input):
        return [[float(x) for x in v] for v in FakeEmbedder()(list(input))]


def test_an_embedder_that_is_only_a_callable_still_finds_things(tmp_path):
    from seren_memory.app import create_app
    from fastapi.testclient import TestClient

    assert not hasattr(BareCallable(), "embed_query"), "or this proves nothing"
    cfg = MemoryConfig(storage=StorageConfig(persist_dir=str(tmp_path)), consolidator=ConsolidatorConfig(enabled=False))
    with TestClient(create_app(cfg, embedding_function=BareCallable(), _allow_store_reset=True)) as c:
        for text in ("the harbour gate opens at dawn", "a quiet walk in the garden", "the gulls are loud today"):
            assert c.post("/short", json={"content": text, "topic": "t"}).status_code == 200
        r = c.post("/search", json={"query": "harbour gate", "n_results": 3})
        assert r.status_code == 200, r.text
        hits = r.json()["hits"]
        assert hits and hits[0]["content"] == "the harbour gate opens at dawn", hits
        store = c.app.state.store
        assert "harbour gate" in store._asked, "embedded with a plain call, once, and kept like any other"
