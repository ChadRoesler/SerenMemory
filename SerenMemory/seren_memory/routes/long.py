"""
LongTerm routes - /long/*.

THE GATED TIER. Reads are open. Direct writes are NOT exposed - long-term
is written by approved draft operations (and the promote-now escape
hatch on short-term). What IS exposed:

    GET  /long                  - list cores (debugging / dashboard)
    GET  /long/{id}/satellites  - the surroundings of a core
    GET  /long/map              - all of it as a constellation, for the Halls' Map
    GET  /long/at-odds          - the cores a reviewed check found saying
                                  something different from a fact
    DELETE /long/{id}/at-odds   - drop such a mark (the mark, never the memory)
    POST /long/{id}/forget      - FLAG a memory: a purge request, executed at
                                  the hippocampus's next sleep with a tombstone
    POST /long/{id}/purge       - execute the purge now, with the cascade
                                  (the hippocampus at sleep; the emergency door)

There is no route to put a restated core's earlier wording back, either. That
request is the model's alone (the MCP tool undo_restate, a flag the
hippocampus executes): the Lacuna gate. The gate exists so the person cannot
reach in, for the same reason delete is not let in: the memory is the model's
own.

There is deliberately NO POST /long to create and NO DELETE /long/{id} to
remove. If you want to add a long-term memory, you write it to short-term
and let a sleep earn its promotion. If you want one gone, you flag it and
the hippocampus purges it, leaving a tombstone. This is the ethos made mechanical: the system
won't hand you the scalpel.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Request

router = APIRouter(prefix="/long", tags=["long-term"])


@router.get("")
async def list_long(request: Request, include_superseded: bool = False,
                    include_satellites: bool = False):
    """List long-term memories. Hides superseded entries by default (the
    'old favorite color' case) and satellites (a core's surroundings);
    set include_superseded / include_satellites for those."""
    store = request.app.state.store
    rows = store.get_long_all()
    if not include_superseded:
        rows = [r for r in rows if not r["metadata"].get("superseded_by")]
    if not include_satellites:
        rows = [r for r in rows if r["metadata"].get("kind", "core") != "satellite"]
    rows.sort(key=lambda r: r["metadata"].get("last_confirmed", 0), reverse=True)
    return {"count": len(rows), "entries": rows}


@router.get("/map")
async def memory_map(request: Request):
    """Every core and satellite placed in three dimensions by what it means
    (its embedding, by PCA), with the links between them: home, bridge,
    history. Read-only; what the Halls' Map draws."""
    return request.app.state.store.map_view()


@router.get("/hot-satellites")
async def hot_satellites(request: Request, min_hits: int = 3, limit: int = 20):
    """Glitter getting strong: the satellites that keep being the episode a
    core was found through (the recall ledger, seren_memory.hits), most
    recalled first, with their cores and counts. A core's own wording, a
    kept episode, one already promoted and one flagged to forget are left
    out. The hippocampus reads this to propose a promote; the Halls show it."""
    store = request.app.state.store
    entries = store.hot_satellites(min_hits=min_hits, limit=limit)
    return {"min_hits": min_hits, "count": len(entries), "entries": entries}


@router.get("/at-odds")
async def at_odds(request: Request):
    """The live cores marked as at odds with a fact: a reviewed check found
    each one saying something different from a fact another store keeps (18
    Dec 2026). Each row carries its marks as `at_odds`: the fact (`with`, as
    "store:project/key", and `fact_id`), the sentence that differed (`said`),
    which of the two was the later word when it was asked (`newer`), when it
    was marked (`at`) and by which draft. Nothing is held and no words are
    changed: which of the two is right is for whoever lives here."""
    rows = request.app.state.store.cores_at_odds()
    rows.sort(key=lambda r: min(float(m.get("at") or 0) for m in r["at_odds"]))
    return {"count": len(rows), "marks": sum(len(r["at_odds"]) for r in rows), "entries": rows}


@router.delete("/{entry_id}/at-odds")
async def settle_at_odds(request: Request, entry_id: str, fact: Optional[str] = None, part: Optional[str] = None):
    """Drop a core's at-odds marks: all of them, the ones against one fact
    (`fact`, as "store:project/key"), or the one about certain words (`part`).
    The mark goes; the memory is not touched. 404 when there was none."""
    dropped = request.app.state.store.settle_at_odds(entry_id, fact=fact, part=part)
    if not dropped:
        raise HTTPException(404, f"'{entry_id}' carries no such at-odds mark")
    return {"ok": True, "settled": entry_id, "dropped": dropped}


@router.get("/{entry_id}/satellites")
async def satellites(request: Request, entry_id: str):
    """The surroundings of a core: its supporting episodes, oldest first,
    plus the core it superseded (if any). This is the draft around a hit."""
    store = request.app.state.store
    core = store.get_by_id(entry_id)
    if core is None or core.get("tier") != "long":
        raise HTTPException(404, f"no long-term entry '{entry_id}'")
    sats = store.satellites_of(entry_id)
    superseded = core["metadata"].get("supersedes")
    return {"core": core, "satellites": sats, "count": len(sats),
            "supersedes": store.get_by_id(superseded) if superseded else None}


@router.post("/{entry_id}/purge")
async def purge(request: Request, entry_id: str, body: dict = Body(...)):
    """Execute a purge now. Removes the entry, its satellites, the source
    short-terms wherever they still sit, drafts that became it, scrubs the
    draft operations that touched it, and (purge_backups, default true)
    every migration backup beside the store. Writes a tombstone that holds
    the id, the reason and what was removed - never the content.

    This is the forget flag executed. The hippocampus calls it at sleep for
    flagged entries; a person calls it through the model for the emergency
    ('I pasted you my SSH key'). Body: {"reason": "...", "purge_backups": true}
    """
    reason = (body or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(400, "a 'reason' is required to purge a memory")
    store = request.app.state.store
    tomb = store.purge_long(entry_id, reason,
                            purge_backups=bool((body or {}).get("purge_backups", True)))
    if tomb is None:
        raise HTTPException(404, f"no long-term entry '{entry_id}'")
    return {"ok": True, "tombstone": tomb}


@router.post("/{entry_id}/forget")
async def flag_forget(request: Request, entry_id: str, body: dict = Body(...)):
    """Flag a long-term memory for purging. The flag means PURGE: the
    hippocampus executes it at its next sleep with a tombstone and the
    cascade (POST /long/{id}/purge is that execution, and the emergency
    door when it cannot wait). A reason is required and is the only thing
    the tombstone keeps.

    This is not how a fact gets corrected. "I like yellow now" is a new
    memory; the draft supersedes blue with yellow and keeps blue as
    history. Flagging is for what must not exist."""
    reason = (body or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(400, "a 'reason' is required to flag a memory for forgetting")
    store = request.app.state.store
    ok = store.flag_long_forget(entry_id, reason)
    if not ok:
        raise HTTPException(404, f"no long-term entry '{entry_id}'")
    return {
        "ok": True,
        "flagged": entry_id,
        "reason": reason,
        "note": "Recorded. The hippocampus purges it at its next sleep, with a "
                "tombstone. For an emergency, POST /long/{id}/purge executes it now.",
    }
