"""
A check can ask about a core (18 Dec 2026).

A short-term that disagrees with a fact is held, because it is about to be let
go. A core is not going anywhere, and it is what a recall leads with: one that
says something different from a fact is worth knowing about from either side,
whichever of the two is the newer. Pinned here:

- a check names a short-term or a LIVE CORE; a satellite and a superseded core
  are refused, and the operation says which tier its memory is in
- "different" marks the core as at odds with the fact, whichever is the newer;
  nothing is held and the core's words are not touched
- any other answer marks nothing
- a recalled core carries its marks; an unmarked one carries none
- the same words against the same fact are one mark, other words another, and
  the core says which words it was asked about (check.part)
- a mark is dropped by hand, one fact at a time or all at once, and only the
  mark goes
- a core that was superseded since is no longer listed; one that is gone when
  the answer comes marks nothing and breaks nothing
- the review shows the core and says that nothing is held
"""
from __future__ import annotations

import json
import time

import pytest

from seren_memory.config import ConsolidatorConfig, LifetimeConfig, MemoryConfig

DAY = 24 * 3600
FACT = "The door is green."
CORE = "The front door of the house is red. The gate at the side squeaks when it rains."
RED = "The front door of the house is red."
GATE = "The gate at the side squeaks when it rains."


@pytest.fixture
def client(make_client):
    return make_client(MemoryConfig(consolidator=ConsolidatorConfig(enabled=False, pruned_safety_days=1),
                                    lifetimes=LifetimeConfig(short_term_seconds=8 * DAY)))


@pytest.fixture
def tools(client):
    pytest.importorskip("mcp")      # the [mcp] extra; CI runs without it too
    from seren_memory.mcp.tools import MemoryToolImpl
    return MemoryToolImpl(client.app.state.store, client.app.state.config)


def _short(client, content, topic="house", age_days=0.0):
    r = client.post("/short", json={"content": content, "topic": topic, "ts": time.time() - age_days * DAY})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _submit(client, ops, expect=200):
    r = client.post("/drafts", json={"summary": "tonight", "operations": ops})
    assert r.status_code == expect, r.text
    return r.json().get("id") if expect == 200 else r.json()


def _review(client, draft_id, decisions, expect=200):
    r = client.post(f"/drafts/{draft_id}/review", json={"decisions": decisions})
    assert r.status_code == expect, r.text
    return r.json()


def _core(client, statement=CORE, episode="We painted the front door red on Tuesday, and oiled nothing."):
    draft = _submit(client, [{"kind": "new_core", "topic": "house", "content": statement,
                              "source_short_ids": [_short(client, episode)]}])
    return _review(client, draft, [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]


def _check(memory_id, sentence, key="door", **chk):
    return {"kind": "check", "content": sentence,
            "check": {"memory_id": memory_id, "store": "loci", "project": "house", "key": key, "fact_id": "f-1",
                      "value": FACT, "newer": "memory", **chk}}


def _long(client, entry_id):
    rows = client.get("/long", params={"include_satellites": True, "include_superseded": True}).json()["entries"]
    return next(r for r in rows if r["id"] == entry_id)


def _checked(row):
    got = (row.get("metadata") or {}).get("checked")
    return json.loads(got) if isinstance(got, str) else got


def _at_odds(client):
    return client.get("/long/at-odds").json()


WHY = "red on Tuesday, where the fact says green"


def _answer(client, memory_id, sentence, label="different", **chk):
    draft = _submit(client, [_check(memory_id, sentence, **chk)])
    return draft, _review(client, draft, [{"op": 0, "label": label, "basis": WHY}])


# ── as it arrives ────────────────────────────────────────────────────────────

def test_a_check_can_ask_about_a_core_and_says_which_tier(client):
    core = _core(client)
    draft = _submit(client, [_check(core, RED, part="a1b2c3d4")])
    op = client.get(f"/drafts/{draft}").json()["operations"][0]
    assert op["status"] == "pending" and op["check"]["tier"] == "long" and op["check"]["part"] == "a1b2c3d4"
    assert _checked(_long(client, core)) == ["loci:house/door#f-1~a1b2c3d4"], "the core says what it was set against, and which words"
    assert _at_odds(client)["count"] == 0, "a question marks nothing: only an answer can"

    short = _short(client, "We painted the door red on Tuesday.")
    op = client.get(f"/drafts/{_submit(client, [_check(short, 'We painted the door red on Tuesday.')])}").json()["operations"][0]
    assert op["check"]["tier"] == "short" and op["check"]["part"] is None, "a short-term is asked about as it always was"


def test_a_satellite_or_a_superseded_core_is_not_asked_about(client):
    core = _core(client)
    (sat,) = [r["id"] for r in client.get("/long", params={"include_satellites": True}).json()["entries"]
              if (r.get("metadata") or {}).get("kind") == "satellite"]
    assert "is a satellite" in json.dumps(_submit(client, [_check(sat, "We painted the front door red on Tuesday.")], expect=400))
    assert client.app.state.store.supersede_long(core, "the-core-that-replaced-it")
    assert "was superseded" in json.dumps(_submit(client, [_check(core, RED)], expect=400))
    assert "checked" not in _long(client, core)["metadata"], "and nothing was marked"


@pytest.mark.parametrize("part", ["two words", "x" * 65])
def test_a_part_is_a_short_mark_and_not_the_words(client, part):
    core = _core(client)
    assert "check.part is a short mark" in json.dumps(_submit(client, [_check(core, RED, part=part)], expect=400))


# ── answered ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("newer", ["memory", "fact", None])
def test_different_marks_the_core_whichever_is_the_newer(client, newer):
    core = _core(client)
    before = time.time()
    draft, got = _answer(client, core, RED, newer=newer, part="a1b2c3d4", memory_at=1234.5)
    assert got["status"] == "reviewed"
    assert got["results"] == [{"op": 0, "long_term_id": None, "kind": "check", "label": "different",
                               "held": False, "marked": True, "basis": WHY}]
    listed = _at_odds(client)
    assert listed["count"] == 1 and listed["marks"] == 1 and listed["entries"][0]["id"] == core
    (mark,) = listed["entries"][0]["at_odds"]
    assert mark["at"] >= before
    assert {k: v for k, v in mark.items() if k != "at"} == {
        "with": "loci:house/door", "fact_id": "f-1", "said": RED, "part": "a1b2c3d4", "newer": newer,
        "memory_at": 1234.5, "draft": draft, "basis": WHY}
    assert client.get("/short/held").json()["count"] == 0, "nothing is held: a core does not age out"
    assert _long(client, core)["content"] == CORE, "and its words are not touched"
    op = client.get(f"/drafts/{draft}").json()["operations"][0]
    assert op["status"] == "approved" and op["check"]["label"] == "different" and op["check"]["marked"] is True


def test_a_mark_carries_what_the_answer_rested_on(client):
    core = _core(client)
    draft = _submit(client, [_check(core, RED)])
    _review(client, draft, [{"op": 0, "label": "different", "basis": "red, where the fact says green"}])
    (mark,) = _at_odds(client)["entries"][0]["at_odds"]
    assert mark["basis"] == "red, where the fact says green", "whoever settles it sees why it was raised"


@pytest.mark.parametrize("label", ["same", "neither"])
def test_any_other_answer_marks_nothing(client, label):
    core = _core(client)
    draft, got = _answer(client, core, RED, label=label)
    assert got["results"][0] == {"op": 0, "long_term_id": None, "kind": "check", "label": label,
                                 "held": False, "marked": False, "basis": WHY}
    assert _at_odds(client)["count"] == 0 and not _long(client, core)["metadata"].get("at_odds")
    assert client.get(f"/drafts/{draft}").json()["operations"][0]["check"]["marked"] is False


def test_a_short_term_answer_reads_as_it_always_did(client):
    short = _short(client, "We painted the door red on Tuesday.", age_days=9)
    _, got = _answer(client, short, "We painted the door red on Tuesday.")
    assert got["results"] == [{"op": 0, "long_term_id": None, "kind": "check", "label": "different", "held": True, "basis": WHY}]
    assert _at_odds(client)["count"] == 0


def test_a_recalled_core_carries_its_marks(client):
    core = _core(client)
    other = _core(client, "The shed roof was patched with tar paper in the autumn.",
                  "Patched the shed roof with tar paper before the rain came.")

    def surroundings(query, entry_id):
        hits = client.post("/search", json={"query": query, "include_short": False, "include_near": False,
                                            "count": False}).json()["hits"]
        return next(h for h in hits if h["id"] == entry_id)["surroundings"]

    assert "at_odds" not in surroundings(CORE, core), "an unmarked core says nothing about it"
    _answer(client, core, RED, newer="fact")
    assert surroundings(CORE, core)["at_odds"] == [{"with": "loci:house/door", "said": RED, "newer": "fact"}]
    assert "at_odds" not in surroundings("The shed roof was patched with tar paper in the autumn.", other)


def test_the_same_words_are_one_mark_and_other_words_another(client):
    core = _core(client)
    _answer(client, core, RED, part="red00001")
    second, _ = _answer(client, core, RED, part="red00001")
    (mark,) = _at_odds(client)["entries"][0]["at_odds"]
    assert mark["draft"] == second, "asked again about the same words: the later mark replaces the first"
    _answer(client, core, GATE, part="gate0001")
    assert [m["part"] for m in _at_odds(client)["entries"][0]["at_odds"]] == ["red00001", "gate0001"]
    assert _checked(_long(client, core)) == ["loci:house/door#f-1~gate0001", "loci:house/door#f-1~red00001"]


def test_a_mark_is_dropped_by_hand_and_only_the_mark_goes(client):
    core = _core(client)
    _answer(client, core, RED, key="door")
    _answer(client, core, GATE, key="gate")
    assert _at_odds(client)["marks"] == 2
    got = client.delete(f"/long/{core}/at-odds", params={"fact": "loci:house/door"}).json()
    assert got["ok"] is True and [m["with"] for m in got["dropped"]] == ["loci:house/door"]
    assert [m["with"] for m in _at_odds(client)["entries"][0]["at_odds"]] == ["loci:house/gate"]
    assert client.delete(f"/long/{core}/at-odds", params={"fact": "loci:house/door"}).status_code == 404, "once"
    assert len(client.delete(f"/long/{core}/at-odds").json()["dropped"]) == 1, "with no fact named: all that are left"
    assert _at_odds(client) == {"count": 0, "marks": 0, "entries": []}
    row = _long(client, core)
    assert row["content"] == CORE and _checked(row) == ["loci:house/door#f-1", "loci:house/gate#f-1"], \
        "the memory and what it was asked about stay: the same question is not asked again"
    assert client.delete(f"/long/{core}/at-odds").status_code == 404


def test_a_core_superseded_since_is_no_longer_listed(client):
    core = _core(client)
    _answer(client, core, RED)
    assert _at_odds(client)["count"] == 1
    assert client.app.state.store.supersede_long(core, "the-core-that-replaced-it")
    assert _at_odds(client)["count"] == 0


def test_a_core_gone_when_the_answer_comes_marks_nothing(client):
    core = _core(client)
    draft = _submit(client, [_check(core, RED)])
    assert client.post(f"/long/{core}/purge", json={"reason": "must not exist"}).status_code == 200
    left = client.get(f"/drafts/{draft}").json()
    if left["operations"][0]["status"] == "pending":
        got = _review(client, draft, [{"op": 0, "label": "different", "basis": WHY}])
        assert got["results"][0]["marked"] is False and got["results"][0]["held"] is False
    assert _at_odds(client)["count"] == 0


# ── as the reviewer sees it, and as the inhabitant does ──────────────────────

def test_the_review_shows_the_core_and_says_nothing_is_held(client):
    core = _core(client)
    draft = _submit(client, [_check(core, RED, guess="different", newer="fact")])
    view = client.get(f"/drafts/{draft}", params={"review": True}).json()["operations"][0]
    assert view["memory"] == {"id": core, "content": CORE, "ts": view["memory"]["ts"], "gone": False, "tier": "long"}
    assert view["memory"]["ts"], "when its words were written"
    said = view["check_check"]
    assert "a question about a core" in said and "nothing is held" in said and "'fact'" in said
    assert "a bare approve takes the small model's guess, 'different'" in said
    how = client.get(f"/drafts/{draft}", params={"review": True}).json()["checks_how"]
    assert "changes none of the core's words" in how and "a core does not age out" in how
    assert "holds the memory in short-term" not in how, "no short-term is asked about in this draft"


def test_the_tools_list_the_cores_at_odds_and_settle_them(client, tools):
    core = _core(client)
    assert tools.cores_at_odds() == {"count": 0, "marks": 0, "cores": []}
    _answer(client, core, RED)
    got = tools.cores_at_odds()
    assert got["count"] == 1 and got["cores"][0]["id"] == core and got["cores"][0]["content"] == CORE
    assert got["cores"][0]["at_odds"][0]["said"] == RED and got["cores"][0]["topic"] == "house"
    assert tools.settle_at_odds(core, fact="loci:house/gate")["ok"] is False, "no mark against that fact"
    settled = tools.settle_at_odds(core)
    assert settled["ok"] is True and settled["dropped"][0]["with"] == "loci:house/door"
    assert tools.settle_at_odds(core)["ok"] is False and tools.cores_at_odds()["count"] == 0


def test_the_tools_list_the_held_memories(client, tools):
    assert tools.held_memories() == {"count": 0, "memories": []}
    m = _short(client, "We painted the door red on Tuesday.")
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.")])
    _review(client, draft, [{"op": 0, "label": "different", "basis": WHY}])
    got = tools.held_memories()
    assert got["count"] == 1
    (row,) = got["memories"]
    assert (row["id"], row["content"], row["held_for"], row["held_by_draft"]) == (
        m, "We painted the door red on Tuesday.", "loci:house/door", draft)
    assert row["held_at"] and row["topic"] == "house"
    assert client.delete(f"/short/{m}/hold").status_code == 200
    assert tools.held_memories()["count"] == 0, "let go: nothing is waiting on a fact"


def test_the_features_say_so(client):
    assert "core_checks" in client.get("/health").json()["features"]
