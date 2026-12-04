"""
The word lane (seren_memory.words, 3 Dec 2026): recall reads the words of a
question as well as its meaning. Pinned here:

- the words of a question: lower case, letters and digits; a long question
  drops its filler, a short one keeps every word
- a word score is flat bm25: a rare word counts for more, a row that says it
  twice counts a little more, and a long row is not marked down for its length
- a tier's words are read again after that tier is written to, and not before
- off unless storage.words_weight is set: then every score is what it was
- on, a row the vector search did not return is found by its words, with its
  true distance, and ranks on both lanes fused
- an episode found by its words brings its core, as one found by its meaning does
- a mode the store does not know stops the start

Everything runs on the suite's hash embedder: no model, no network.
"""
from __future__ import annotations

import pytest

from seren_memory import ranking
from seren_memory.config import ConsolidatorConfig, MemoryConfig, StorageConfig
from seren_memory.words import TierWords, Watched, WordLane, question_words, tokens


@pytest.fixture(autouse=True)
def lane_off_afterwards():
    """The lane's weight is the process's, like the rest of the ranking shape:
    whatever a test turned on is turned off again."""
    yield
    ranking.configure(words={"weight": 0.0})


def _client(make_client, weight: float):
    return make_client(MemoryConfig(storage=StorageConfig(words_weight=weight),
                                    consolidator=ConsolidatorConfig(enabled=False)))


def _short(client, text, topic="t"):
    r = client.post("/short", json={"content": text, "topic": topic})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _search(client, q, n=3, **kw):
    r = client.post("/search", json={"query": q, "n_results": n, "include_near": False, **kw})
    assert r.status_code == 200, r.text
    return r.json()["hits"]


# -- the words ---------------------------------------------------------------

def test_the_words_of_a_question():
    assert tokens("Deploy sdb_board to 5.10.0, please!") == ["deploy", "sdb", "board", "to", "5", "10", "0", "please"]
    assert question_words("what is the passphrase for the harbour gate") == ["passphrase", "harbour", "gate"], \
        "a long question drops its filler"
    assert question_words("who is it") == ["who", "is", "it"], "a short one keeps every word: it has nothing else"
    assert question_words("what is it that we do") == ["what", "is", "it", "that", "we", "do"], \
        "and so does one that is filler all the way through"
    assert question_words("gate gate harbour") == ["gate", "harbour"], "each word once"


def test_a_rare_word_counts_for_more_and_a_long_row_is_not_marked_down():
    long_row = "the tide came in over the rope and the gulls and the salt " * 6 + "quillfeather"
    rows = [("rare", "the harbour gate opens with quillfeather"), ("long", long_row),
            ("twice", "harbour harbour gate"), ("once", "harbour gate"), ("none", "a walk in the garden")]
    tw = TierWords(rows)
    s = tw.scores("quillfeather harbour")
    assert "none" not in s, "a row with no word of the question has no word score"
    assert s["rare"] > s["once"], "the word two rows have counts for more than the one three have"
    assert s["twice"] > s["once"] and s["twice"] < 2 * s["once"], "saying it twice counts a little more, never double"
    only = tw.scores("quillfeather")
    assert only["long"] == pytest.approx(only["rare"]), "seventy words or seven: the same score for the same word"
    assert TierWords([]).scores("anything") == {}


def test_a_tiers_words_are_read_again_only_after_it_is_written_to():
    class Col:                                   # a collection, as far as Watched cares
        def __init__(self):
            self.rows, self.name = {"a": "harbour gate"}, "short"

        def add(self, ids, documents):
            self.rows.update(zip(ids, documents))

        def get(self, **_kw):
            return {"ids": list(self.rows), "documents": list(self.rows.values())}

        def count(self):
            return len(self.rows)

    col, reads = Col(), []

    def read(tier):
        reads.append(tier)
        return list(col.rows.items())

    lane = WordLane(read)
    watched = Watched(col, lambda: lane.changed("short"))
    assert watched.name == "short" and watched.count() == 1, "everything else goes straight through"
    assert set(lane.scores("short", "harbour")) == {"a"} and set(lane.scores("short", "gate")) == {"a"}
    assert reads == ["short"], "asked twice, read once"
    watched.add(ids=["b"], documents=["quillfeather harbour"])
    assert set(lane.scores("short", "quillfeather")) == {"b"} and reads == ["short", "short"], "written to: read again"
    watched.get()
    lane.scores("short", "harbour")
    assert reads == ["short", "short"], "a read marks nothing stale"


# -- off -----------------------------------------------------------------------

def test_off_unless_asked_for_and_then_nothing_is_different(make_client):
    assert MemoryConfig().storage.words_weight == 0.0 and MemoryConfig().storage.words_mode == "flat"
    c = _client(make_client, 0.0)
    assert not ranking.words_on()
    assert ranking.relevance(0.3, 9.0) == pytest.approx(0.7), "a word score changes nothing while the lane is off"
    assert ranking.score("short", 0.3, {}, None, words=9.0) == ranking.score("short", 0.3, {}, None)
    _short(c, "the harbour gate opens at dawn")
    hit = _search(c, "harbour gate dawn")[0]
    assert hit["score"] == pytest.approx(ranking.score("short", hit["raw_distance"], hit["metadata"]), abs=1e-6)
    assert c.app.state.store.words._built == {}, "and no tier's words were ever read"


def test_a_mode_the_store_does_not_know_stops_the_start(make_client):
    with pytest.raises(ValueError, match="words_mode"):
        make_client(MemoryConfig(storage=StorageConfig(words_weight=0.5, words_mode="bm25"),
                                 consolidator=ConsolidatorConfig(enabled=False)), raise_server_exceptions=True)
    with pytest.raises(ValueError, match="words_weight"):
        ranking.configure(words={"weight": 1.5})


# -- on ------------------------------------------------------------------------

STORM = ("On the night of the storm we talked for hours about boats and tides and gulls and salt and rope and "
         "lanterns and nets and the long walk home, and at the very end he gave me the passphrase quillfeather.")


def _crowd(client):
    """One long row that holds the rare word once, behind a crowd of short rows
    that are nearer in meaning because they are about little else."""
    target = _short(client, STORM)
    for i in range(14):
        _short(client, f"the passphrase for door {i}")
    return target


def test_a_row_the_vector_search_did_not_return_is_found_by_its_words(make_client):
    off = _client(make_client, 0.0)
    target = _crowd(off)
    assert target not in [h["id"] for h in _search(off, "passphrase quillfeather")], \
        "on meaning alone the crowd is nearer and the long row is outside the window"


def test_with_the_lane_on_it_is_found_and_ranks_on_both_lanes(make_client):
    on = _client(make_client, 1.0)
    target = _crowd(on)
    assert ranking.words_on()
    hits = _search(on, "passphrase quillfeather")
    assert hits[0]["id"] == target, [h["content"][:40] for h in hits]
    top = hits[0]
    assert 0.0 < top["raw_distance"] < 1.0, "fetched with its true distance, not a made-up one"
    assert top["score"] > 1.0 - top["raw_distance"], "and scored higher than its meaning alone would"
    crowd = [h for h in hits if h["id"] != target]
    assert crowd and all(h["score"] < top["score"] for h in crowd)
    # a word every row has says nothing: the crowd gets the floor of the lexical lane and no more
    assert all(h["score"] == pytest.approx(1.0 - (h["raw_distance"]) * 0.95 + ranking.TIER_BONUS.get("short", 0.0), abs=2e-3)
               for h in crowd)


def test_a_row_written_after_a_search_is_found_by_its_words_at_once(make_client):
    on = _client(make_client, 1.0)
    _crowd(on)
    _search(on, "passphrase quillfeather")                       # the short tier's words have been read
    late = _short(on, "Much later, after the boats and the nets and the long walk and the rope and the gulls and the "
                      "salt and the lanterns were all put away for the winter, the passphrase became marrowglass.")
    assert _search(on, "passphrase marrowglass")[0]["id"] == late


def test_an_episode_found_by_its_words_brings_its_core(make_client):
    on = _client(make_client, 1.0)

    def core(text):
        did = on.post("/drafts", json={"operations": [{"kind": "new_core", "content": text, "topic": "t"}]}).json()["id"]
        return on.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve"}]}).json()["results"][0]["long_term_id"]

    def attach(cid, text):
        did = on.post("/drafts", json={"operations": [{"kind": "attach", "content": text, "topic": "t", "target_core_id": cid}]}).json()["id"]
        return on.post(f"/drafts/{did}/review", json={"decisions": [{"op": 0, "verdict": "approve", "restate": False}]}).json()["results"][0]["satellite_id"]

    home = core("The user keeps a boat in the harbour.")
    sat = attach(home, STORM)
    for i in range(14):
        core(f"The passphrase for door {i} is written on a card.")
    hits = _search(on, "passphrase quillfeather", include_short=False)
    got = next((h for h in hits if h["id"] == home), None)
    assert got is not None, [h["content"][:40] for h in hits]
    assert got["matched_via"]["id"] == sat and got["matched_via"]["word_score"] > 0
    assert sat not in [h["id"] for h in hits], "the episode itself stays out of the answer, as ever"
