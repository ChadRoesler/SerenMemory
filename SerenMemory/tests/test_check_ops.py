"""
A draft can ask one question about a memory and a fact (17 Dec 2026).

A memory and a fact can disagree, and when the memory is the newer of the two
it may be the only place the newer word is. A hippocampus that finds such a
pair cannot say which is right, and a small model cannot be trusted to say even
whether they differ, so it ASKS: a draft operation of kind "check" sets one
sentence of a short-term memory against a fact another store keeps, and the
review answers it with a label. Pinned here:

- a check names its memory, its fact and the sentence, and nothing an
  operation on long-term carries; a memory it has been set against says so
- a check waiting for its answer does not keep its memory from aging
- it is answered with a label (same, different, neither), never denied; a
  bare approve takes the small model's guess when there is one
- nothing is written to long-term and nothing is archived
- "different", where the memory is the newer of the two, holds the memory: it
  is not listed as aging and the tidy does not take it, until it is released
- a refused answer changes nothing, and checks are reviewed beside ordinary
  operations in one draft
- the review shows the memory and says what is being asked
- a search asked not to count leaves the recall ledger alone
"""
from __future__ import annotations

import json
import time

import pytest

from seren_memory.config import ConsolidatorConfig, LifetimeConfig, MemoryConfig

DAY = 24 * 3600
FACT = "The door is green."


@pytest.fixture
def client(make_client):
    return make_client(MemoryConfig(consolidator=ConsolidatorConfig(enabled=False, pruned_safety_days=1),
                                    lifetimes=LifetimeConfig(short_term_seconds=8 * DAY)))


def _short(client, content, topic="house", age_days=0.0):
    r = client.post("/short", json={"content": content, "topic": topic, "ts": time.time() - age_days * DAY})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _check(memory_id, sentence, key="door", **chk):
    return {"kind": "check", "content": sentence,
            "check": {"memory_id": memory_id, "store": "loci", "project": "house", "key": key, "fact_id": "f-1",
                      "value": FACT, "newer": "memory", **chk}}


def _submit(client, ops, expect=200):
    r = client.post("/drafts", json={"summary": "tonight", "operations": ops})
    assert r.status_code == expect, r.text
    return r.json().get("id") if expect == 200 else r.json()


WHY = "red on Tuesday, where the fact says green"


def _review(client, draft_id, decisions, expect=200):
    r = client.post(f"/drafts/{draft_id}/review", json={"decisions": decisions})
    assert r.status_code == expect, r.text
    return r.json()


def _meta(client, short_id):
    rows = client.get("/short", params={"limit": 1000}).json()["entries"]
    return next(r["metadata"] for r in rows if r["id"] == short_id)


def _aging(client):
    return [r["id"] for r in client.get("/short/aging", params={"within_seconds": 0}).json()["entries"]]


# ── as it arrives ────────────────────────────────────────────────────────────

def test_a_check_names_its_memory_its_fact_and_the_sentence(client):
    m = _short(client, "We painted the door red on Tuesday. The gate still squeaks.")
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.", guess="Different")])
    op = client.get(f"/drafts/{draft}").json()["operations"][0]
    assert op["kind"] == "check" and op["status"] == "pending" and op["source_short_ids"] == []
    assert op["check"]["guess"] == "different" and op["check"]["store"] == "loci" and op["check"]["newer"] == "memory"
    said = _meta(client, m)["checked"]
    assert (json.loads(said) if isinstance(said, str) else said) == ["loci:house/door#f-1"], "the memory says what it was set against"


@pytest.mark.parametrize("op, why", [
    ({"kind": "check", "content": "a sentence", "check": {"key": "door"}}, "needs check.memory_id and check.key"),
    ({"kind": "check", "content": "a sentence"}, "needs check.memory_id and check.key"),
    ({"kind": "check", "content": " ", "check": {"memory_id": "M", "key": "door"}}, "needs content"),
    ({"kind": "check", "content": "a sentence", "source_short_ids": ["M"], "check": {"memory_id": "M", "key": "door"}},
     "consumes no short-term and has no target"),
    ({"kind": "check", "content": "a sentence", "check": {"memory_id": "M", "key": "door", "guess": "maybe"}}, "check.guess must be"),
    ({"kind": "check", "content": "a sentence", "check": {"memory_id": "M", "key": "door", "newer": "both"}}, "check.newer says"),
    ({"kind": "check", "content": "a sentence", "check": {"memory_id": "no-such-memory", "key": "door"}}, "no short-term"),
    ({"kind": "age_out", "source_short_ids": ["M"], "check": {"memory_id": "M", "key": "door"}}, "only for a check"),
])
def test_a_check_that_is_not_one_is_refused(client, op, why):
    m = _short(client, "We painted the door red on Tuesday.")
    text = json.dumps(op).replace('"M"', json.dumps(m))
    assert why in json.dumps(_submit(client, [json.loads(text)], expect=400))
    assert "checked" not in _meta(client, m), "and nothing was marked"


def test_a_check_waiting_for_its_answer_does_not_keep_its_memory_from_aging(client):
    old = _short(client, "We painted the door red on Tuesday.", age_days=9)
    _submit(client, [_check(old, "We painted the door red on Tuesday.")])
    assert _aging(client) == [old], "a question holds nothing: only an answer can"


# ── answered ─────────────────────────────────────────────────────────────────

def test_different_and_newer_holds_the_memory_until_it_is_released(client):
    old = _short(client, "We painted the door red on Tuesday.", age_days=9)
    other = _short(client, "The gate squeaks when it rains.", age_days=9)
    draft = _submit(client, [_check(old, "We painted the door red on Tuesday.")])
    got = _review(client, draft, [{"op": 0, "label": "different", "basis": WHY}])
    assert got["status"] == "reviewed" and got["results"] == [{"op": 0, "long_term_id": None, "kind": "check",
                                                               "label": "different", "held": True, "basis": WHY}]
    meta = _meta(client, old)
    assert meta["held_for"] == "loci:house/door" and meta["held_by_draft"] == draft and meta["held_at"] > 0
    assert _aging(client) == [other], "held: it is not listed as aging"
    held = client.get("/short/held").json()
    assert held["count"] == 1 and held["entries"][0]["id"] == old

    assert client.post("/tidy").status_code == 200
    left = [r["id"] for r in client.get("/short", params={"limit": 1000}).json()["entries"]]
    assert left == [old], "the tidy took the other one, as old and not held, and left this one"
    assert client.get("/long", params={"include_satellites": True}).json()["entries"] == [], "nothing went to long-term"

    assert client.delete(f"/short/{old}/hold").json() == {"ok": True, "released": old}
    assert "held_for" not in _meta(client, old) and _aging(client) == [old], "released: it ages like any other again"
    assert client.delete(f"/short/{old}/hold").status_code == 404, "once"
    assert client.get("/short/held").json()["count"] == 0


@pytest.mark.parametrize("label, newer", [("same", "memory"), ("neither", "memory"), ("different", "fact"), ("different", None)])
def test_any_other_answer_holds_nothing(client, label, newer):
    old = _short(client, "We painted the door red on Tuesday.", age_days=9)
    draft = _submit(client, [_check(old, "We painted the door red on Tuesday.", newer=newer)])
    got = _review(client, draft, [{"op": 0, "verdict": "approve", "label": label, "basis": WHY}])
    assert got["results"][0]["label"] == label and got["results"][0]["held"] is False
    assert "held_for" not in _meta(client, old) and _aging(client) == [old]
    op = client.get(f"/drafts/{draft}").json()["operations"][0]
    assert op["status"] == "approved" and op["check"]["label"] == label and op["check"]["held"] is False
    assert "label_from" not in op["check"]


def test_a_bare_approve_takes_the_guess_and_says_so(client):
    m = _short(client, "We painted the door red on Tuesday.")
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.", guess="different")])
    got = _review(client, draft, [{"op": 0, "verdict": "approve", "basis": WHY}])
    assert got["results"][0]["label"] == "different" and got["results"][0]["held"] is True
    assert client.get(f"/drafts/{draft}").json()["operations"][0]["check"]["label_from"] == "guess"


@pytest.mark.parametrize("decision, why", [
    ({"op": 0, "verdict": "approve"}, "no guess to approve"),
    ({"op": 0, "verdict": "deny", "critique": "wrong"}, "not denied"),
    ({"op": 0}, "give \\\"label\\\""),
    ({"op": 0, "label": "maybe"}, "label must be one of"),
    ({"op": 0, "label": "different"}, "say what the label rests on"),
    ({"op": 0, "label": "different", "basis": "  \n "}, "say what the label rests on"),
    ({"op": 0, "label": "same", "basis": ["a", "list"]}, "basis is a line of text"),
    ({"op": 0, "label": "same", "basis": "x" * 601}, "600 characters at most"),
])
def test_an_answer_that_is_not_one_is_refused_and_changes_nothing(client, decision, why):
    m = _short(client, "We painted the door red on Tuesday.", age_days=9)
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.")])
    assert why in json.dumps(_review(client, draft, [decision], expect=400))
    assert client.get(f"/drafts/{draft}").json()["operations"][0]["status"] == "pending"
    assert "held_for" not in _meta(client, m)


def test_an_answer_keeps_what_its_label_rests_on(client):
    m = _short(client, "We painted the door red on Tuesday.", age_days=9)
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.")])
    why = "the fact says the door is green;\n   the sentence says it was painted red on Tuesday"
    got = _review(client, draft, [{"op": 0, "label": "different", "basis": why}])
    said = "the fact says the door is green; the sentence says it was painted red on Tuesday"
    assert got["results"][0]["basis"] == said, "kept on one line"
    assert client.get(f"/drafts/{draft}").json()["operations"][0]["check"]["basis"] == said


def test_a_bare_approve_says_its_basis_too(client):
    m = _short(client, "We painted the door red on Tuesday.")
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.", guess="different")])
    said = _review(client, draft, [{"op": 0, "verdict": "approve"}], expect=400)
    assert "A bare approve of the guess needs one too" in json.dumps(said)
    _review(client, draft, [{"op": 0, "verdict": "approve", "basis": "red against green"}])
    chk = client.get(f"/drafts/{draft}").json()["operations"][0]["check"]
    assert chk["label"] == "different" and chk["label_from"] == "guess" and chk["basis"] == "red against green"


def test_a_basis_belongs_to_a_check_only(client):
    errand = _short(client, "Dropped the library books back.", age_days=9)
    draft = _submit(client, [{"kind": "age_out", "source_short_ids": [errand]}])
    said = _review(client, draft, [{"op": 0, "verdict": "approve", "basis": "an errand"}], expect=400)
    assert "is age_out, not a check" in json.dumps(said)


def test_checks_are_reviewed_beside_ordinary_operations(client):
    red = _short(client, "We painted the door red on Tuesday.", age_days=9)
    errand = _short(client, "Dropped the library books back.", age_days=9)
    draft = _submit(client, [{"kind": "age_out", "source_short_ids": [errand]},
                             _check(red, "We painted the door red on Tuesday.", guess="different")])
    first = _review(client, draft, [{"op": 1, "label": "different", "basis": WHY}])
    assert first["status"] == "pending" and first["pending"] == 1, "the age_out still owes a verdict"
    done = _review(client, draft, [{"op": 0, "verdict": "approve"}])
    assert done["status"] == "reviewed" and done["approved"] == 2 and done["denied"] == 0
    left = [r["id"] for r in client.get("/short", params={"limit": 1000}).json()["entries"]]
    assert left == [red], "the errand was let go; the held memory stays"


def test_an_operation_cannot_be_edited_into_a_check(client):
    m = _short(client, "Dropped the library books back.", age_days=9)
    draft = client.post("/drafts", json={"summary": "last", "terminal": True, "attempt": 3,
                                         "operations": [{"kind": "age_out", "source_short_ids": [m]}]}).json()["id"]
    said = _review(client, draft, [{"op": 0, "verdict": "approve", "edited_kind": "check"}], expect=400)
    assert "cannot be edited into a check" in json.dumps(said)


# ── as the reviewer sees it ──────────────────────────────────────────────────

def test_the_review_shows_the_memory_and_says_what_is_asked(client):
    m = _short(client, "We painted the door red on Tuesday. The gate still squeaks.")
    with_guess = _submit(client, [_check(m, "We painted the door red on Tuesday.", guess="different")])
    whole = client.get(f"/drafts/{with_guess}", params={"review": True}).json()
    view = whole["operations"][0]
    assert view["memory"]["content"].startswith("We painted the door red") and view["memory"]["gone"] is False
    assert "a bare approve takes the small model's guess, 'different'" in view["check_check"]
    assert "different would hold this memory" in view["check_check"] and "'memory'" in view["check_check"]
    how = whole["checks_how"]
    assert "changes nothing in long-term" in how and "\"basis\"" in how and "holds the memory in short-term" in how
    assert "about a core" not in how, "no core is asked about in this draft, so nothing is said of them"
    assert len(view["check_check"]) < 260, "what every check shares is said once, on the draft"
    no_guess = _submit(client, [_check(m, "The gate still squeaks.", key="gate")])
    assert "no guess to take" in client.get(f"/drafts/{no_guess}", params={"review": True}).json()["operations"][0]["check_check"]
    _review(client, no_guess, [{"op": 0, "label": "neither", "basis": "a gate, not the door"}])
    done = client.get(f"/drafts/{no_guess}", params={"review": True}).json()
    answered = done["operations"][0]
    assert "check_check" not in answered and answered["memory"]["gone"] is False, "answered: nothing left to ask"
    assert "checks_how" not in done, "and nothing left to explain"
    said = _meta(client, m)["checked"]
    assert (json.loads(said) if isinstance(said, str) else said) == ["loci:house/door#f-1", "loci:house/gate#f-1"]


def test_a_memory_asked_about_twice_is_shown_once(client):
    m = _short(client, "We painted the door red on Tuesday. The gate still squeaks.")
    other = _short(client, "The shed roof was patched with tar paper.")
    draft = _submit(client, [_check(m, "We painted the door red on Tuesday.", newer="fact"),
                             _check(other, "The shed roof was patched with tar paper.", key="shed", newer=None),
                             _check(m, "The gate still squeaks.", key="gate")])
    first, second, third = client.get(f"/drafts/{draft}", params={"review": True}).json()["operations"]
    assert first["memory"]["content"].startswith("We painted the door red") and "content_in_op" not in first["memory"]
    assert second["memory"]["content"].startswith("The shed roof")
    assert third["memory"]["content"] is None and third["memory"]["content_in_op"] == 0 and third["memory"]["gone"] is False
    assert third["content"] == "The gate still squeaks.", "the sentence asked about is always its own"
    assert "would hold nothing here" in first["check_check"] and "'fact'" in first["check_check"]
    assert "would hold nothing here" in second["check_check"] and "would hold this memory" in third["check_check"]


# ── a search that does not count ─────────────────────────────────────────────

def test_a_search_asked_not_to_count_leaves_the_recall_ledger_alone(client):
    store = client.app.state.store
    episode = _short(client, "Planted the tomato seedlings along the south fence and staked each one.", topic="garden")
    draft = _submit(client, [{"kind": "new_core", "topic": "garden", "source_short_ids": [episode],
                              "content": "The garden's south fence is where the tomatoes grow."}])
    _review(client, draft, [{"op": 0, "verdict": "approve"}])
    (sat,) = [r for r in client.get("/long", params={"include_satellites": True}).json()["entries"]
              if (r.get("metadata") or {}).get("kind") == "satellite"]

    def ask(**kw):
        hits = client.post("/search", json={"query": "Planted the tomato seedlings along the south fence and staked each one.",
                                            "include_short": False, "include_near": False, **kw}).json()["hits"]
        return [h for h in hits if (h.get("matched_via") or {}).get("id") == sat["id"]]

    def counted():
        return int((store.hits.get(sat["id"]) or {}).get("n", 0) or 0)

    assert ask(count=False), "the core is found through its episode"
    assert counted() == 0, "and asked not to count, it did not"
    assert ask() and counted() == 1, "an ordinary search counts, as it always has"
    assert ask(count=False) and counted() == 1


def test_the_features_say_so(client):
    assert {"check_ops", "holds", "quiet_search", "check_basis", "check_basis_required"} <= set(client.get("/health").json()["features"])
