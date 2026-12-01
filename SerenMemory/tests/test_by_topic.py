"""
Topic-recall (/by_topic) tests - the ASSOCIATION edge.

Unlike /search (vector similarity), /by_topic retrieves by EXACT tag match over
a cheap .get() (pure SQLite, no embedder), ranked by association strength
(shared-tag count) then recency. Because it never touches the HNSW index, it's
immune to the "segment not flushed" flakiness the vector path guards against -
so these can seed and immediately read back in the same session, including the
long tier (seeded directly via the store, since long-term writes are
consolidator-gated through the HTTP API).

Mirrors the 9 algorithm cases proven for MemoryStore.query_by_topic, at the
HTTP layer against a real chroma store (FakeEmbedder, tmp_path).
"""
from __future__ import annotations

import pytest

from seren_memory.config import MemoryConfig, ConsolidatorConfig
from seren_memory.models.schemas import LongTermEntry


@pytest.fixture
def client(make_client):
    # Consolidator off: these tests exercise recall, not the dream cycle.
    return make_client(MemoryConfig(
        consolidator=ConsolidatorConfig(enabled=False),
    ))


def _add_short(client, content, topic):
    r = client.post("/short", json={"content": content, "topic": topic})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _add_near(client, intent, topic):
    r = client.post("/near", json={"intent": intent, "topic": topic})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _by_topic(client, topics, **kw):
    body = {"topics": topics, **kw}
    r = client.post("/by_topic", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _ids(resp):
    return [h["id"] for h in resp["hits"]]


# -- core match ---------------------------------------------------------------
def test_single_tag_matches_across_tiers(client):
    s = _add_short(client, "deploy failed, IAM role ARN never passed", "cft, iam")
    n = _add_near(client, "follow up on CFT lambda", "cft, lambda")
    resp = _by_topic(client, ["cft"])
    ids = _ids(resp)
    assert s in ids and n in ids
    for h in resp["hits"]:
        assert "cft" in h["matched_topics"]
        assert h["overlap"] >= 1


def test_no_topic_and_nonmatching_skipped(client):
    _add_short(client, "unrelated lunch note", "food")
    # entry with no topic at all
    r = client.post("/short", json={"content": "no topic entry"})
    assert r.status_code == 200, r.text
    resp = _by_topic(client, ["cft"])
    assert resp["hits"] == []


# -- ranking ------------------------------------------------------------------
def test_multi_tag_overlap_ranks_first(client):
    strong = _add_short(client, "follow up on CFT lambda wiring", "cft, lambda")
    weak = _add_short(client, "how to write a CFT", "cft, howto")
    resp = _by_topic(client, ["cft", "lambda"])
    ids = _ids(resp)
    # Strong (2 shared tags) ranks ahead of weak (1).
    assert ids.index(strong) < ids.index(weak)
    top = resp["hits"][0]
    assert top["id"] == strong and top["overlap"] == 2
    assert sorted(top["matched_topics"]) == ["cft", "lambda"]


# -- exclude ------------------------------------------------------------------
def test_exclude_ids_drops_seen(client):
    s1 = _add_short(client, "cft thing one", "cft")
    s2 = _add_short(client, "cft thing two", "cft")
    resp = _by_topic(client, ["cft"], exclude_ids=[s1])
    ids = _ids(resp)
    assert s1 not in ids and s2 in ids


# -- tier filters -------------------------------------------------------------
def test_completed_near_skipped(client):
    n = _add_near(client, "cft loop", "cft")
    assert client.post(f"/near/{n}/complete").status_code == 200
    resp = _by_topic(client, ["cft"], include_short=False, include_long=False)
    assert n not in _ids(resp)


def test_tier_flags_restrict_scan(client):
    s = _add_short(client, "cft short", "cft")
    _add_near(client, "cft near", "cft")
    resp = _by_topic(client, ["cft"], include_near=False, include_long=False)
    assert resp["searched_tiers"] == ["short"]
    assert all(h["tier"] == "short" for h in resp["hits"])
    assert s in _ids(resp)


def test_superseded_skipped_unless_requested(client):
    # Long-term is consolidator-gated over HTTP; seed via the store directly.
    store = client.app.state.store
    live = LongTermEntry(content="durable cft fact", topic="cft, durable")
    old = LongTermEntry(content="old cft fact", topic="cft")
    store.add_long(live)
    store.add_long(old)
    store.supersede_long(old.id, live.id)

    default = _by_topic(client, ["cft"], include_short=False, include_near=False)
    assert old.id not in _ids(default) and live.id in _ids(default)

    withsup = _by_topic(client, ["cft"], include_short=False, include_near=False,
                        include_superseded=True)
    assert old.id in _ids(withsup)


# -- normalization ------------------------------------------------------------
def test_case_insensitive(client):
    s = _add_short(client, "cft thing", "cft")
    resp = _by_topic(client, ["CFT"])
    assert s in _ids(resp)


def test_empty_topics_returns_empty(client):
    _add_short(client, "cft thing", "cft")
    assert _by_topic(client, [])["hits"] == []
    assert _by_topic(client, ["  ", ""])["hits"] == []


# -- shape --------------------------------------------------------------------
def test_hit_fields_present(client):
    _add_short(client, "cft thing", "cft, iam")
    resp = _by_topic(client, ["cft", "iam"], n_results=1)
    assert resp["hits"], "expected a hit"
    h = resp["hits"][0]
    for field in ("tier", "content", "topic", "matched_topics", "overlap", "id", "metadata"):
        assert field in h, f"missing field: {field}"
    assert h["overlap"] == 2 and sorted(h["matched_topics"]) == ["cft", "iam"]


# -- with a question (26 Nov 2026): the tags decide who is in, the question orders them --------
def test_with_a_question_the_nearest_tagged_entry_leads_whatever_its_tier(client):
    # A match is usually on ONE tag, so everything tied and the date decided alone:
    # short-term, always the newest, won every time. Memory is three stores with one
    # embedder, so inside it a distance is a fair ruler.
    store = client.app.state.store
    core = LongTermEntry(content="the licence moved from GPL to AGPL so nobody can resell the gift", topic="license, history")
    store.add_long(core)
    noise = _add_short(client, "restarted the build box after lunch", "license")
    plain = _by_topic(client, ["license"])
    assert _ids(plain)[:2] == [noise, core.id], "without a question: newest first, as it always was"
    assert all(h["raw_distance"] is None for h in plain["hits"])
    asked = _by_topic(client, ["license"], query="why did the licence move from GPL to AGPL")
    assert _ids(asked)[:2] == [core.id, noise], "with one: the settled core that is about it leads this week's stray note"
    d = {h["id"]: h["raw_distance"] for h in asked["hits"]}
    assert d[core.id] is not None and d[core.id] < d[noise]
    assert {h["id"]: h["matched_topics"] for h in asked["hits"]} == {core.id: ["license"], noise: ["license"]}, \
        "who is in is still the tags' business"


def test_a_tie_goes_to_short_then_long(client):
    store = client.app.state.store
    core = LongTermEntry(content="the same words in both places", topic="tie")
    store.add_long(core)
    short = _add_short(client, "the same words in both places", "tie")
    assert _ids(_by_topic(client, ["tie"], query="the same words")) == [short, core.id]
    short2 = _add_short(client, "another pair with the same words", "tie2")
    core2 = LongTermEntry(content="another pair with the same words", topic="tie2")
    store.add_long(core2)
    assert _ids(_by_topic(client, ["tie2"])) == [core2.id, short2], "no question: the newer one, here the core"
    assert _ids(_by_topic(client, ["tie2"], query="another pair")) == [short2, core2.id], "a question and a tie: short before long"


def test_more_shared_tags_still_lead_a_nearer_entry(client):
    # the order a caller gets when it does not ask for another: the count first
    two = _add_short(client, "nothing to do with the question at all", "alpha, beta")
    near = _add_short(client, "why the licence moved", "alpha")
    assert _ids(_by_topic(client, ["alpha", "beta"], query="why the licence moved")) == [two, near]
    assert _ids(_by_topic(client, ["alpha", "beta"], query="why the licence moved", order="sideways")) == [two, near], \
        "a word it does not know reads as the count"


# -- order "rarity" (26 Nov 2026; asked for, never imposed, since 29 Nov) ------------------------
def test_by_rarity_more_shared_tags_lead_only_when_the_entry_is_also_on_the_subject(client):
    # By the count, two tags on something that has nothing to do with the question beat one
    # tag on the very thing asked. By rarity the tags' weight is multiplied by nearness:
    # about as near, more tags lead; far off, they do not.
    two = _add_short(client, "why the licence moved, and who asked for it", "alpha, beta")
    one = _add_short(client, "why the licence moved, and when it did", "alpha")
    assert _ids(_by_topic(client, ["alpha", "beta"], query="why the licence moved", order="rarity")) == [two, one]
    off = _add_short(client, "nothing to do with the question at all", "gamma, delta")
    near = _add_short(client, "why the licence moved", "gamma")
    assert _ids(_by_topic(client, ["gamma", "delta"], query="why the licence moved", order="rarity")) == [near, off]
    assert _ids(_by_topic(client, ["gamma", "delta"], query="why the licence moved")) == [off, near], "by the count, as shipped"


def test_by_rarity_a_rare_tag_outweighs_three_common_ones(client):
    # By the bare count, three tags that most of the store carries outvoted the one
    # tag the question was about. Each store counts its own tags.
    for i in range(12):
        _add_short(client, f"filler note number {i}", "design, home, roadmap")
    generic = _add_short(client, "something about the roadmap for the design of the home", "design, home, roadmap, misc")
    rare = _add_short(client, "the night of the bishop sacrifice", "chess")
    plain = _by_topic(client, ["design", "home", "roadmap", "chess"], n_results=50)
    assert _ids(plain).index(generic) < _ids(plain).index(rare), "without a question: the count, as it always was"
    asked = _by_topic(client, ["design", "home", "roadmap", "chess"], n_results=50, query="what happened to the bishop", order="rarity")
    assert _ids(asked)[0] == rare, "by rarity: the tag one entry carries leads the three that thirteen do"
    by = {h["id"]: h for h in asked["hits"]}
    assert by[rare]["overlap"] == 1 and by[generic]["overlap"] == 3 and by[rare]["strength"] > by[generic]["strength"]
    assert all(h["strength"] is None for h in plain["hits"])
    counted = _by_topic(client, ["design", "home", "roadmap", "chess"], n_results=50, query="what happened to the bishop")
    assert _ids(counted).index(generic) < _ids(counted).index(rare), "by the count the three common tags still lead"
    assert {h["id"]: h["strength"] for h in counted["hits"]}[rare] == by[rare]["strength"], "the weight is reported either way"


def test_by_rarity_nearness_can_overrule_the_rarer_tag(client):
    # Rarity first was no better than the count: the rarest tag took every seat however
    # far off it sat. The weight is multiplied by nearness, so a common tag on the very
    # thing asked about beats a rare tag on something else.
    for i in range(6):
        _add_short(client, f"another evening in the kitchen, number {i}", "kitchen")
    on_subject = _add_short(client, "the night the kitchen was finished and the first sheet went on the fridge", "kitchen")
    off_subject = _add_short(client, "quarterly tax paperwork for the accountant", "paperwork")
    asked = _by_topic(client, ["kitchen", "paperwork"], n_results=50, order="rarity",
                      query="the night the kitchen was finished and the first sheet went on the fridge")
    by = {h["id"]: h for h in asked["hits"]}
    assert by[off_subject]["strength"] > by[on_subject]["strength"], "the paperwork tag is the rarer one"
    assert _ids(asked)[0] == on_subject, "and the kitchen note still leads: it is the one the question is about"
    assert _ids(asked).index(off_subject) > 0


# -- one name spelled two ways (spelling, 30 Nov 2026) --------------------------
def test_a_tag_spelled_another_way_is_the_same_tag(client):
    lic = _add_short(client, "why the project moved to a copyleft licence", "license")
    sat = _add_short(client, "the episodes riding under a core", "satallite")
    other = _add_short(client, "an unrelated note", "garden")
    got = _by_topic(client, ["licence"])
    assert _ids(got) == [lic], "licence asks, license answers"
    assert got["hits"][0]["matched_topics"] == ["licence"] and got["hits"][0]["matched_as"] == {"licence": "license"}
    assert _ids(_by_topic(client, ["satellite"])) == [sat], "a slip in the stored tag"
    lic2 = _add_short(client, "the same question, tagged the other way", "licence")
    assert set(_ids(_by_topic(client, ["license"]))) == {lic, lic2}, "and the other way round"
    hit = next(h for h in _by_topic(client, ["license"])["hits"] if h["id"] == lic)
    assert hit["matched_as"] is None, "an exact match says nothing extra"
    assert other not in _ids(_by_topic(client, ["licence", "satellite"]))


def test_two_names_that_belong_together_stay_two(client):
    _add_short(client, "the box the services run on", "server")
    assert _by_topic(client, ["service"])["hits"] == [], "server is not service"
    _add_short(client, "a note about the stores", "store")
    assert _by_topic(client, ["stone"])["hits"] == [], "a short word must match exactly"
    _add_short(client, "the facts store", "seren-loci")
    assert _by_topic(client, ["seren-lodi"])["hits"] == [], "a slip in a short word of a longer tag"
    plural = _add_short(client, "two tallies kept side by side", "names-tallys")
    assert _ids(_by_topic(client, ["names tally"])) == [plural], "same words, a plural, the punctuation aside"


def test_exact_spelling_is_what_shipped(client):
    lic = _add_short(client, "why the project moved to a copyleft licence", "license")
    assert _by_topic(client, ["licence"], spelling="exact")["hits"] == []
    assert _ids(_by_topic(client, ["license"], spelling="exact")) == [lic]
    assert _by_topic(client, ["LICENSE"], spelling="exact")["hits"][0]["matched_as"] is None, "case still never mattered"


def test_a_slip_counts_like_a_match_for_the_overlap_and_the_rarity(client):
    both = _add_short(client, "the copyleft licence and its satellites", "license, satellite")
    one = _add_short(client, "only the licence", "licence")
    got = _by_topic(client, ["licence", "satallite"], n_results=50)
    assert _ids(got) == [both, one], "two names matched, one through each slip, beat one"
    assert got["hits"][0]["overlap"] == 2 and got["hits"][0]["matched_as"] == {"licence": "license", "satallite": "satellite"}
    asked = _by_topic(client, ["licence"], n_results=50, query="the licence", order="rarity")
    assert {h["id"] for h in asked["hits"]} == {both, one} and all(h["strength"] > 0 for h in asked["hits"])
