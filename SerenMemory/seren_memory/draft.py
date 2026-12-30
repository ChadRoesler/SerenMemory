"""
seren_memory.draft
════════════════════════════════════════════════════════════════════════

The draft: what a consolidation pass proposes, and how the store applies
what the reviewer approves.

THE SHAPE

    A draft is not one synthesis that becomes one long-term entry. A draft
    is a DRAFT: a list of operations on long-term, each reviewed on its
    own by the main model, each carrying its own verdict and critique.

        new_core    a durable statement - a lesson, or just the fun - the
                    retelling; the episodes it was made from are kept
                    under it as its first satellites (kept_episode)
        attach      SUPPORT: the short-terms are evidence for a core that
                    already exists; the episode itself becomes its
                    satellite (or, from an older hippocampus, a summary
                    of it in content), the core's evidence grows. With
                    restated_content it is a REFINE: a small change - a
                    detail, a misspelling, a colour - and the core's
                    point still stands, so it keeps its id and its
                    satellites and is reworded. A satellite can hang on
                    more than one core (also_target_core_ids)
        supersede   REPLACE: the core was wrong. The new core takes over;
                    the old core becomes its satellite (was_core) and every
                    satellite of the old one moves under the new one as
                    history (moved_from) - the trail of what was wrong, why
                    and what fixed it. The new core's evidence is its own:
                    the old episodes were evidence for the old claim
        verbatim    "this deserves its own thing and must not be muddled" -
                    one episode, kept word for word as its own core
        retell      the core's wording becomes the retelling (21 Oct 2026);
                    the old wording hangs under it as its episode, no new
                    evidence, no word-share guard - the reviewer is the guard
        age_out     a short-term at the end of its week, let go (22 Oct
                    2026): archived to pruned like any that ages out, but
                    as a verdict the reviewer saw, not by being left out
        check       a question and not a change (17 Dec 2026): a sentence of
                    a short-term memory set against a fact another store
                    keeps. The review answers it with a label - same,
                    different, neither - and writes nothing to long-term.
                    "different", where the memory is the newer of the two,
                    holds the memory in short-term until the fact has been
                    looked at: it may be the only place the newer word is

    Long-term is a core and its surroundings. Recall returns cores.
    Satellites (kind=satellite, core_id=<core>) are the supporting episodes
    with their dates; a superseded core keeps superseded_by pointing forward.
    A core's own sources land under it as satellites. Before that they went 
    to pruned, which recall never sees, so the only place an episode's detail 
    survived promotion was the core's text - and cores came out as long as the 
    episodes they were made from.

WHO DOES WHAT

    The hippocampus (the small model, the Inside Out workers) writes the
    draft from the short-terms the brief steered it to, POST /drafts.
    The main model reviews it through Memory's MCP tools or POST
    /drafts/{id}/review, approving or denying PER OPERATION with a
    critique. THIS module applies approved operations, so the store stays
    consistent and the worker stays stateless. Denied operations go back
    to the hippocampus's tend loop, which resubmits a new draft in the
    same chain (cluster_id, attempt, previous_draft_ids). The last
    permitted attempt is submitted with terminal=true, and only then may
    an approval carry edits (edited_content, edited_kind,
    edited_target_core_id, edited_restated_content) - the editor's release
    valve, never the loop's shortcut. At the last attempt the reviewer
    takes the best of the bunch, edits as needed and approves (the map of
    the cycle): a denial there drops the operation.

WHAT AN APPROVAL CONSUMES
    An approved operation archives the short-terms it names in
    source_short_ids, and only those. The hippocampus names a fragment only
    when the operation's text carries every sentence of it (covered_fragments,
    after a two-subject fragment lost its second subject on 3 Oct 2026); the
    ones it cited but left out ride along as left_short_ids. A small model
    writes short, so a long fragment is often left out of every attempt. It
    stays in short-term beside its long-term copy, and each sleep drafts it
    again. So an approval on ANY attempt may carry edited_source_short_ids: 
    the reviewer saying "this carries those". Unlike the edits above it 
    changes no text, and the loop cannot fix it - a redraft comes back no 
    longer. Nothing tidies short-term against long-term instead: a short-term 
    ranks above long-term in recall, and one shaped like a core can hold the 
    detail the core lost; it leaves by an approval that names it, or by aging out.

A RESTATE CANNOT WIPE A CORE
    An attach may carry restated_content: new wording for the core.
    Approving it REPLACES the core's text. On 1 Oct 2026 the small model put
    the episode's own text there, a woken reviewer approved without
    comparing, and two cores were overwritten with their satellites. So the
    review checks it (restate_problem): text that is the episode itself, or
    that drops most of the core, is refused. The reviewer approves with
    "restate": false to attach the episode and leave the core's wording
    alone, or "restate": true having compared them.

THE WAY BACK IS GATED TOO
    A core that was restated wrongly can go back to its earlier wording, but
    not by a call that rewrites it on the spot: that would be the scalpel
    the no-delete rule refuses. The restore is gated, a call that lives next
    to the no-delete rule. And it is the model's call, not a person's: there
    is no HTTP route for it, only the MCP tool. The gate is there so the
    person cannot reach in, for the same reason delete is not let in: the
    memory is the model's own.
    It works the way forget does. flag_undo_restate records a request with a
    reason; the hippocampus's tick executes it (/tidy with purge - the step
    that executes flags); the wording that was replaced, the reason and the
    time stay on the core. The only text it can write is text a review
    already approved for that core.

A SATELLITE CAN FIND ANOTHER HOME (23 Oct 2026)
    A satellite used to stay where it was born. An episode that also
    supports a core made later, or one filed under the wrong core, had no
    way across: a measurement on one persona store found half the
    satellites sitting nearer another core than their own, some misfiled,
    some real two-core stories. Two doors, both the reviewer's call and
    never a similarity threshold's (everything about one person sits near
    everything else about them):
      - at review: a pending core that is new or reworded shows
        nearby_satellites, the existing episodes that sit closest to it,
        and an approval may carry link_satellite_ids to hang them under it
        as well. Any attempt: it changes no text.
      - afterwards: flag_relink (the link_satellite / unlink_satellite
        tools) records a request with a reason, and the tick executes it
        (/tidy with purge), the same gate as undo-restate. A satellite
        always keeps at least one core; a move is a link and an unlink.
    A link is evidence for the core it adds, an unlink takes that back, and
    every change is logged on the satellite (relinks).

FORGET IS NOT HERE. A purge is a separate path (MemoryStore.purge_long):
    a person's flag, executed with a tombstone and a cascade. Nothing in a
    draft deletes from long-term; age_out only lets a short-term go the way
    aging out always has.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

from .models.schemas import CHECK_LABELS
from .models.schemas import (
    Draft, DraftOperation, DraftOpKind, DraftStatus, LongTermEntry, OpStatus, Source,
)


class DraftError(ValueError):
    """A review that cannot be applied: bad verdict, unknown op, wrong state."""


_WORD = re.compile(r"[a-z0-9']+")
RESTATE_KEEP = 0.5          # the share of the core's words a restatement must still carry
_TARGETED = (DraftOpKind.ATTACH, DraftOpKind.SUPERSEDE, DraftOpKind.RETELL)   # the kinds that name a core
# the kinds whose approval leaves a core new or newly worded: where an old episode may also belong
_LINKABLE = (DraftOpKind.NEW_CORE, DraftOpKind.SUPERSEDE, DraftOpKind.RETELL, DraftOpKind.VERBATIM, DraftOpKind.PROMOTE)
NEARBY_N = 5                # how many nearby satellites a review shows beside a new or reworded core
TWIN_SIMILARITY = 0.93      # where_else shows a satellite this close to another as a look-alike (a fold candidate)
# The hippocampus shows its drafting model each core cut short, as
# "<text>...  (N episode(s) already attached)". On 23 Oct 2026 the model handed
# that line back as Seren's story restated: the core cut off mid-word and the
# count pasted where its ending was. It kept 80% of the core's words, so the
# word check let it through; only the reviewer stopped it.
_PROMPT_ECHO = re.compile(r"\(\s*\d+\s+episode\(s\)\s+already attached\s*\)", re.I)


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if len(w) >= 4}


def restate_problem(core: str, restated: str, episode: str = "") -> Optional[str]:
    """Why this restated_content must not replace this core's wording, or None
    when it reads as the core reworded. A restatement is the WHOLE core said
    again with the new detail merged in. Two things it is not: the episode's
    own text (the satellite), and something that drops most of what the core
    says. Nor the core as the drafting prompt showed it: cut short, with
    the prompt's own markup in it."""
    r, c = (restated or "").strip(), (core or "").strip()
    if not r or r == c:
        return None
    if episode and r == episode.strip():
        return "is the episode's own text, not the core reworded"
    if _PROMPT_ECHO.search(r):
        # (not quoted: the route reads "already" in an error as a 409)
        return "carries the drafting prompt's markup (its count of attached episodes), not the core reworded"
    cut = cut_short(c, r)
    if cut:
        return f"cuts the core off at '...{cut}' and drops the rest of it"
    cw = _words(c)
    if cw:
        kept = len(cw & _words(r)) / len(cw)
        if kept < RESTATE_KEEP:
            return f"keeps only {round(kept * 100)}% of the core's words"
    if len(r) < 0.5 * len(c):
        return "is less than half the length of the core it replaces"
    return None


def cut_short(core: str, restated: str) -> Optional[str]:
    """Where a rewording stops partway through the core and trails off with
    '...': the words before the dots, when they are the core's own and the
    core goes on past them. None when it does not."""
    for m in re.finditer(r"(?:\.\.\.|…)", restated or ""):
        before = restated[:m.start()].rstrip()[-40:]
        if len(before) < 20:
            continue
        at = core.find(before)
        rest = core[at + len(before):] if at >= 0 else ""
        if rest.lstrip().startswith(("...", "…")):
            continue                                    # the core's own dots, said again
        if at >= 0 and len(rest) > 20:
            return before[-24:]
    return None


def _maybe_json(v: Any) -> Any:
    from .collections import _maybe_json as f
    return f(v)


def _cosine_distance(a: Any, b: Any) -> float:
    """1 - cosine similarity, the distance chroma's cosine space reports; 1.0
    for a zero vector. Used by the pull test on a supersede (_demote_into)."""
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        x, y = float(x), float(y)
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 1.0
    return 1.0 - dot / ((na ** 0.5) * (nb ** 0.5))


def _clean_meta(d: dict[str, Any]) -> dict[str, Any]:
    from .collections import _clean_meta as f
    return f(d)


def _zip_get(res: dict[str, Any], limit: Optional[int]) -> list[dict[str, Any]]:
    from .collections import _zip_get as f
    return f(res, limit)


# ── persistence shape ────────────────────────────────────────────────────────
# One chroma document per draft. The document text is the draft's summary
# (what the embedder sees, what a viewer shows); the operations ride in
# metadata as JSON, which is the only place chroma lets a list live.

def _draft_meta(d: Draft) -> dict[str, Any]:
    return _clean_meta({
        "status": d.status.value,
        "cluster_id": d.cluster_id or d.id,
        "attempt": d.attempt,
        "terminal": d.terminal,
        "previous_draft_ids": d.previous_draft_ids,
        "brief_id_used": d.brief_id_used,
        "created_at": d.created_at,
        "reviewed_at": d.reviewed_at,
        "source": d.source.value,
        "operations": [op.model_dump() for op in d.operations],
        **d.extra,
    })


def _row_to_draft(row: dict[str, Any]) -> Draft:
    meta = dict(row["metadata"])
    ops_raw = meta.pop("operations", []) or []
    if isinstance(ops_raw, str):
        ops_raw = _maybe_json(ops_raw) or []
    prev = meta.pop("previous_draft_ids", None) or meta.pop("previous_docket_ids", []) or []
    if isinstance(prev, str):
        prev = _maybe_json(prev) or []
    known = {"status", "cluster_id", "attempt", "terminal", "brief_id_used",
             "created_at", "reviewed_at", "source"}
    extra = {k: v for k, v in meta.items() if k not in known}
    return Draft(
        id=row["id"],
        summary=row["content"],
        status=DraftStatus(meta.get("status", "pending")),
        cluster_id=meta.get("cluster_id") or row["id"],
        attempt=int(meta.get("attempt", 1) or 1),
        terminal=bool(meta.get("terminal", False)),
        previous_draft_ids=list(prev),
        brief_id_used=meta.get("brief_id_used"),
        created_at=float(meta.get("created_at", 0) or 0),
        reviewed_at=meta.get("reviewed_at"),
        source=Source(meta.get("source", Source.CONSOLIDATOR.value)),
        operations=[DraftOperation(**op) for op in ops_raw],
        extra=extra,
    )


class DraftMixin:
    """Mixed into MemoryStore. Needs self.drafts, self.long, self.short,
    self.pruned, self.add_long, self.archive_pruned, self.delete_short,
    self.supersede_long, self.get_by_id."""

    # -- submit / read ---------------------------------------------------------
    def submit_draft(self, d: Draft) -> Draft:
        if not d.operations:
            raise DraftError("a draft needs at least one operation")
        for i, op in enumerate(d.operations):
            op.index = i
        for i, op in enumerate(d.operations):
            if op.kind == DraftOpKind.CHECK:
                self._check_a_check(i, op)          # a question: no target, no sources, none of what follows
                continue
            if op.check is not None:
                raise DraftError(f"operation {i}: `check` is only for a check, not {op.kind.value}")
            if op.target_op is not None:
                self._check_target_op(d, i, op)
            elif op.kind in _TARGETED and not op.target_core_id:
                raise DraftError(f"operation {i} ({op.kind.value}) needs target_core_id"
                                 + (" (or target_op)" if op.kind != DraftOpKind.RETELL else ""))
            if op.kind in _TARGETED and op.target_op is None:
                target = self._long_row(op.target_core_id)
                if target is None:
                    raise DraftError(f"operation {i}: no long-term entry '{op.target_core_id}'")
                if target["metadata"].get("kind", "core") != "core":
                    raise DraftError(f"operation {i}: '{op.target_core_id}' is a satellite, not a core")
            if op.kind == DraftOpKind.PROMOTE:
                self._promote_row(i, op.target_satellite_id, op)
            elif op.target_satellite_id:
                raise DraftError(f"operation {i}: target_satellite_id is only for a promote, not {op.kind.value}")
            if op.also_target_core_ids:
                if op.kind != DraftOpKind.ATTACH:
                    raise DraftError(f"operation {i}: also_target_core_ids is only for attach, not {op.kind.value}")
                self._check_cores(i, op.also_target_core_ids, "also_target_core_ids")
            if op.kind == DraftOpKind.AGE_OUT:
                if not op.source_short_ids:
                    raise DraftError(f"operation {i} (age_out) names no short-term to let go")
                if op.target_core_id or op.target_op is not None:
                    raise DraftError(f"operation {i}: an age_out writes nothing to long-term and has no target")
            elif not (op.content or "").strip() and op.kind not in (DraftOpKind.ATTACH, DraftOpKind.PROMOTE):
                raise DraftError(f"operation {i} ({op.kind.value}) needs content")
        d.cluster_id = d.cluster_id or d.id
        self.drafts.add(documents=[d.summary or "(no summary)"],
                         metadatas=[_draft_meta(d)], ids=[d.id])
        for op in d.operations:
            if op.kind == DraftOpKind.CHECK:
                self._mark_checked(op)
        return d

    def _promote_row(self, i: int, sat_id: Optional[str], op: Optional[DraftOperation] = None) -> dict[str, Any]:
        """The satellite a promote names, or the reason it cannot be promoted:
        it must be a live satellite, and not a core's own earlier wording or
        kept episode (promoting those would make the core twice)."""
        if op is not None and (op.target_core_id or op.target_op is not None):
            raise DraftError(f"operation {i}: a promote names its satellite in target_satellite_id, not a core")
        if not (sat_id or "").strip():
            raise DraftError(f"operation {i}: a promote needs target_satellite_id")
        row = self._long_row(str(sat_id).strip())
        if row is None:
            raise DraftError(f"operation {i}: no long-term entry '{sat_id}'")
        m = row["metadata"]
        if m.get("kind", "core") != "satellite":
            raise DraftError(f"operation {i}: '{sat_id}' is a core already, not a satellite")
        if m.get("was_core") or m.get("kept_episode"):
            raise DraftError(f"operation {i}: '{sat_id}' is a core's own wording ({'earlier wording' if m.get('was_core') else 'kept episode'}); "
                             "promoting it would make that core twice")
        if m.get("promoted_to"):
            raise DraftError(f"operation {i}: '{sat_id}' was already promoted, to core '{m.get('promoted_to')}'")
        if m.get("forget_flag"):
            raise DraftError(f"operation {i}: '{sat_id}' is flagged to be forgotten")
        return row

    def hot_satellites(self, min_hits: int = 3, limit: int = 20) -> list[dict[str, Any]]:
        """Satellites that keep being the episode a core was found through:
        the recall ledger joined with the rows, most recalled first. A core's
        own wording, a kept episode, one already promoted and one flagged to
        be forgotten are left out. What the hippocampus reads to propose a
        promote, and what the Halls show as 'glitter getting strong'."""
        from .collections import satellite_parents
        out: list[dict[str, Any]] = []
        for sid, h in self.hits.hot(min_hits, max(1, int(limit)) * 4):
            row = self._long_row(sid)
            if row is None:
                continue
            m = row["metadata"]
            if (m.get("kind", "core") != "satellite" or m.get("was_core") or m.get("kept_episode")
                    or m.get("promoted_to") or m.get("forget_flag")):
                continue
            out.append({"id": sid, "content": row["content"], "topic": m.get("topic"),
                        "cores": satellite_parents(m), "hits": int(h.get("n", 0) or 0),
                        "last_hit": h.get("last"), "first_hit": h.get("first"), "created_at": m.get("created_at")})
            if len(out) >= int(limit):
                break
        return out

    def _check_cores(self, i: int, ids: Any, field: str) -> list[str]:
        """A list of live core ids, or the reason it is not one."""
        if not isinstance(ids, list) or not all(isinstance(c, str) and c.strip() for c in ids):
            raise DraftError(f"operation {i}: {field} must be a list of core ids")
        out = list(dict.fromkeys(c.strip() for c in ids))
        for cid in out:
            row = self._long_row(cid)
            if row is None:
                raise DraftError(f"operation {i}: {field} names no long-term entry '{cid}'")
            if row["metadata"].get("kind", "core") != "core":
                raise DraftError(f"operation {i}: {field} names '{cid}', a satellite, not a core")
        return out

    @staticmethod
    def _check_target_op(d: Draft, i: int, op: DraftOperation) -> None:
        """target_op: attach to (or supersede) the core ANOTHER operation in
        this draft creates. A dream told as one new core with its details as
        satellites could not be drafted before - the satellites had no core
        id to name until the core was approved, so they attached to the
        nearest wrong one (seen live 28 Sept 2026, hip-draft-deps)."""
        t = op.target_op
        if op.kind not in (DraftOpKind.ATTACH, DraftOpKind.SUPERSEDE):
            raise DraftError(f"operation {i}: target_op is only for attach or supersede, not {op.kind.value}")
        if op.target_core_id:
            raise DraftError(f"operation {i}: give target_core_id or target_op, not both")
        if not 0 <= t < len(d.operations):
            raise DraftError(f"operation {i}: target_op {t} is not an operation in this draft")
        if t == i:
            raise DraftError(f"operation {i}: target_op points at itself")
        if d.operations[t].kind != DraftOpKind.NEW_CORE:
            raise DraftError(f"operation {i}: target_op {t} is a {d.operations[t].kind.value}, not a new_core")

    def get_draft(self, draft_id: str) -> Optional[Draft]:
        rows = _zip_get(self.drafts.get(ids=[draft_id], include=["documents", "metadatas"]), None)
        return _row_to_draft(rows[0]) if rows else None

    def list_drafts(self, status: Optional[str] = None, limit: int = 20) -> list[Draft]:
        rows = _zip_get(self.drafts.get(include=["documents", "metadatas"]), None)
        out = [_row_to_draft(r) for r in rows]
        if status:
            out = [d for d in out if d.status.value == status]
        out.sort(key=lambda d: d.created_at, reverse=True)
        return out[:limit]

    def draft_chain(self, cluster_id: str) -> list[Draft]:
        rows = _zip_get(self.drafts.get(include=["documents", "metadatas"]), None)
        chain = [_row_to_draft(r) for r in rows if r["metadata"].get("cluster_id") == cluster_id]
        chain.sort(key=lambda d: d.attempt)
        return chain

    def shorts_under_review(self) -> dict[str, str]:
        """short-term id -> the draft that holds it. A short-term is HELD while
        an operation citing it is under review: pending in a pending draft, or
        denied in a reviewed draft whose redraft has not arrived yet (not
        terminal, no later attempt in the chain).

        WHY: review is the gate on long-term. The consolidator promotes what
        is approved, and the gate exists so the model is the one who approves
        its own memories. A memory that is
        mid-review is promoted by that review; promote_memory_now on it went
        around the gate, and left the draft citing something already landed
        (found by a woken reviewer the same day)."""
        held: dict[str, str] = {}
        drafts = self.list_drafts(limit=10 ** 6)
        for d in drafts:
            if d.status == DraftStatus.PENDING:
                for op in d.operations:
                    if op.status == OpStatus.PENDING:
                        for sid in op.source_short_ids:
                            held.setdefault(str(sid), d.id)
            elif d.status == DraftStatus.REVIEWED and not d.terminal:
                denied = [op for op in d.operations if op.status == OpStatus.DENIED]
                if not denied:
                    continue
                cluster = d.cluster_id or d.id
                if any((x.cluster_id or x.id) == cluster and x.attempt > d.attempt for x in drafts):
                    continue                               # the redraft is in; it holds what it cites
                for op in denied:
                    for sid in op.source_short_ids:
                        held.setdefault(str(sid), d.id)
        return held

    def close_draft(self, draft_id: str) -> Draft:
        """The hippocampus's last step: every operation decided and applied
        (or the chain ended terminal), the brief consumed - close the draft
        so no tend examines it again. Only a reviewed draft closes; a pending
        one still owes verdicts."""
        d = self.get_draft(draft_id)
        if d is None:
            raise KeyError(draft_id)
        if d.status == DraftStatus.CLOSED:
            return d
        if d.status != DraftStatus.REVIEWED:
            raise DraftError(f"draft {draft_id} is {d.status.value}; only a reviewed draft closes")
        d.status = DraftStatus.CLOSED
        d.extra["closed_at"] = time.time()
        self._save_draft(d)
        return d

    def _save_draft(self, d: Draft) -> None:
        # replace, not merge: operations is a JSON list that must be rewritten whole
        self.drafts.delete(ids=[d.id])
        self.drafts.add(documents=[d.summary or "(no summary)"],
                         metadatas=[_draft_meta(d)], ids=[d.id])

    # -- review ---------------------------------------------------------------
    def review_draft(self, draft_id: str, decisions: list[dict[str, Any]],
                      note: Optional[str] = None) -> dict[str, Any]:
        """Apply a set of per-operation verdicts.

        decisions: [{"op": <index>, "verdict": "approve"|"deny",
                     "critique": str | None, "edited_content": str | None}]
        Approved operations are applied immediately (long-term changes,
        source shorts archived). Denied ones record the critique for the
        hippocampus to redraft. An operation already decided is refused
        (idempotency over re-doing).

        On a terminal draft only, an approval may carry the reviewer's own
        fixes: edited_content (the text), edited_kind, edited_target_core_id
        (the wrong kind, or aimed at the wrong core), edited_restated_content.

        On any draft, an approved attach may carry "restate": false - attach
        the episode, leave the core's wording alone - or "restate": true -
        the reviewer compared the rewording with the core and wants it. With
        neither, a rewording that would wipe the core is refused (see
        restate_problem).

        On any draft, an approval may carry edited_source_short_ids: the
        short-terms it carries, replacing the drafted list (see WHAT AN
        APPROVAL CONSUMES); and, on an attach, edited_also_core_ids: the
        other cores the same episode supports.

        On any draft, an approval that leaves a core new or newly worded (a
        new_core, supersede, retell, verbatim, or an attach that restates)
        may carry link_satellite_ids: existing satellites to hang under that
        core as well (see nearby_satellites in the review view).
        """
        d = self.get_draft(draft_id)
        if d is None:
            raise KeyError(draft_id)
        if d.status == DraftStatus.REVIEWED:
            raise DraftError(f"draft '{draft_id}' is already reviewed")
        # Every decision is checked before any is applied. Checking as it went,
        # a bad third decision raised after the first two were already in
        # long-term, with the draft still showing them pending - approve them
        # again and they applied twice.
        plan: list[tuple[int, Any, str, dict[str, Any]]] = []
        seen: set[int] = set()
        for dec in decisions:
            try:
                idx = int(dec["op"])
                op = d.operations[idx]
            except (KeyError, ValueError, TypeError, IndexError):
                raise DraftError(f"no operation {dec.get('op')!r} on draft '{draft_id}'")
            if op.status != OpStatus.PENDING:
                raise DraftError(f"operation {idx} is already {op.status.value}")
            if idx in seen:
                raise DraftError(f"operation {idx} is decided twice in one review")
            seen.add(idx)
            verdict = str(dec.get("verdict", "")).lower()
            if op.kind == DraftOpKind.CHECK:
                # answered, not approved or denied: the label is the whole review,
                # and the basis says what the label rests on (every answer has one)
                plan.append((idx, op, "approve", {**dec, "_label": self._check_label(idx, op, verdict, dec),
                                                  "_basis": self._check_basis(idx, dec)}))
                continue
            if dec.get("basis") is not None:
                raise DraftError(f"operation {idx}: \"basis\" is what a check's label rests on, and operation {idx} "
                                 f"is {op.kind.value}, not a check; an approval says nothing more, a denial says it "
                                 "in its critique")
            if verdict == "approve":
                edited = dec.get("edited_content")
                if edited is not None:
                    if not d.terminal:
                        raise DraftError("edited_content is only allowed on a terminal draft; "
                                          "deny with a critique and let the hippocampus redraft")
                    if not str(edited).strip():
                        raise DraftError("edited_content must be non-empty; omit it to apply as-is")
                    # On an attach, edited_content is the SATELLITE's text. The
                    # core's new wording is edited_restated_content. On 29 Oct
                    # 2026 a reviewer put the corrected core in edited_content
                    # with "restate": true, and it landed as a satellite under
                    # the wrong wording, which stayed. Say so before it lands.
                    kind_now = dec.get("edited_kind") or op.kind.value
                    if (str(kind_now).strip().lower() == DraftOpKind.ATTACH.value and dec.get("restate") is True
                            and dec.get("edited_restated_content") is None and not (op.restated_content or "").strip()):
                        raise DraftError(
                            f"operation {idx}: \"restate\": true with edited_content and no rewording to approve. "
                            "On an attach, edited_content is the episode that hangs UNDER the core; the core's new "
                            "wording goes in edited_restated_content. Give edited_restated_content (the core as it "
                            "should read; the old wording is kept, undo_restate brings it back), or drop "
                            "\"restate\": true to attach the episode as written.")
                dec = {**dec, "_final": self._final_shape(d, idx, op, dec)}
            elif verdict == "deny":
                if not str(dec.get("critique") or "").strip():
                    raise DraftError(f"operation {idx}: a critique is required to deny")
            else:
                raise DraftError(f"operation {idx}: verdict must be approve or deny")
            plan.append((idx, op, verdict, dec))

        # An op on a core this draft creates lands only with, or after, that core.
        approving = {idx for idx, _, verdict, _ in plan if verdict == "approve"}
        for idx, op, verdict, _ in plan:
            if verdict != "approve" or op.target_op is None:
                continue
            t = d.operations[op.target_op]
            if (t.status == OpStatus.APPROVED and t.long_term_id) or op.target_op in approving:
                continue
            verb = "attaches to" if op.kind == DraftOpKind.ATTACH else "supersedes"
            if t.status == OpStatus.DENIED:
                raise DraftError(f"operation {idx} {verb} operation {t.index}'s new core, and operation "
                                 f"{t.index} was denied, so that core does not exist; deny operation {idx}")
            raise DraftError(f"operation {idx} {verb} operation {t.index}'s new core; approve operation "
                             f"{t.index} too, or deny operation {idx}")
        # the cores first, so their ids exist when the ops on them apply
        plan.sort(key=lambda p: p[1].target_op is not None)

        applied: list[dict[str, Any]] = []
        try:
            for idx, op, verdict, dec in plan:
                if op.kind == DraftOpKind.CHECK:
                    result = self._apply_check(d, op, dec["_label"], from_guess=dec.get("label") is None,
                                               basis=dec.get("_basis"))
                    op.status = OpStatus.APPROVED
                    op.note = dec.get("note") or None
                    op.reviewed_at = time.time()
                    applied.append({"op": idx, **result})
                    continue
                if verdict == "approve":
                    if dec.get("edited_content") is not None:
                        op.edited_content = str(dec["edited_content"])
                    self._take_final_shape(op, dec["_final"])
                    if op.target_op is not None:
                        op.target_core_id = d.operations[op.target_op].long_term_id
                    result = self._apply_operation(d, op)
                    links = dec["_final"]["link_satellite_ids"]
                    if links and result.get("long_term_id"):
                        why = f"linked on review of draft {d.id} operation {idx}"
                        op.linked_satellite_ids = [s for s in links
                                                   if self._link_satellite(s, result["long_term_id"], why)]
                        result["linked_satellite_ids"] = op.linked_satellite_ids
                    op.status = OpStatus.APPROVED
                    op.long_term_id = result.get("long_term_id")
                    # an operation's own note only; the review's note is the
                    # draft's (review_note), not pasted onto every operation -
                    # on 23 Oct 2026 one note about ops 0, 3 and 4 sat on all five
                    op.note = dec.get("note") or None
                    applied.append({"op": idx, **result})
                else:
                    op.status = OpStatus.DENIED
                    op.critique = str(dec.get("critique")).strip()
                    out: dict[str, Any] = {"op": idx, "denied": True}
                    if d.terminal and op.kind == DraftOpKind.VERBATIM:
                        # A verbatim mark pins: the memory never ages out and
                        # every sleep proposes it again, so a final denial would
                        # come back for ever. The denial releases the mark and
                        # the next sleep decides it like any other memory.
                        out["released_verbatim"] = [
                            r["id"] for r in self._shorts_present(list(op.source_short_ids))
                            if self.update_short_metadata(r["id"], {"verbatim": None, "pinned": None})]
                    applied.append(out)
                op.reviewed_at = time.time()
        except Exception:
            # an apply that fails part way (a target core purged meanwhile)
            # still records what DID land, so nothing is applied twice
            self._save_draft(d)
            raise
        if (note or "").strip():
            d.extra["review_note"] = note.strip()
        if all(op.status != OpStatus.PENDING for op in d.operations):
            d.status = DraftStatus.REVIEWED
            d.reviewed_at = time.time()
        self._save_draft(d)
        return {
            "draft_id": d.id, "status": d.status.value,
            "approved": sum(1 for op in d.operations if op.status == OpStatus.APPROVED),
            "denied": sum(1 for op in d.operations if op.status == OpStatus.DENIED),
            "pending": sum(1 for op in d.operations if op.status == OpStatus.PENDING),
            "results": applied,
        }

    # -- a check: a question about a memory and a fact --------------------------
    def _check_a_check(self, i: int, op: DraftOperation) -> None:
        """A check as it must arrive: the memory (a short-term, or a live
        core), the fact, the sentence, and nothing an operation on long-term
        carries."""
        chk = op.check if isinstance(op.check, dict) else None
        if not chk or not str(chk.get("memory_id") or "").strip() or not str(chk.get("key") or "").strip():
            raise DraftError(f"operation {i} (check) needs check.memory_id and check.key: the memory, and the fact "
                             "it is set against")
        if not (op.content or "").strip():
            raise DraftError(f"operation {i} (check) needs content: the sentence of the memory that is being checked")
        if (op.source_short_ids or op.target_core_id or op.target_op is not None or op.target_satellite_id
                or op.also_target_core_ids):
            raise DraftError(f"operation {i}: a check consumes no short-term and has no target; it asks one question")
        guess = chk.get("guess")
        if guess is not None and str(guess).strip().lower() not in CHECK_LABELS:
            raise DraftError(f"operation {i}: check.guess must be one of {', '.join(CHECK_LABELS)} (or left out)")
        if chk.get("newer") not in (None, "memory", "fact"):
            raise DraftError(f"operation {i}: check.newer says which is the later word: 'memory' or 'fact'")
        part = str(chk.get("part") or "").strip()
        if len(part) > 64 or any(c.isspace() for c in part):
            raise DraftError(f"operation {i}: check.part is a short mark for the words that were asked about (64 "
                             "characters at most, no spaces), not the words themselves")
        tier = self._check_tier(i, str(chk["memory_id"]))
        op.check = {**chk, "memory_id": str(chk["memory_id"]), "tier": tier, "store": str(chk.get("store") or "loci"),
                    "project": str(chk.get("project") or "*"), "key": str(chk["key"]), "part": part or None,
                    "guess": str(guess).strip().lower() if guess is not None else None}

    def _check_tier(self, i: int, memory_id: str) -> str:
        """Where the memory a check asks about lives: "short", or "long" for a
        live core (18 Dec 2026). A satellite is an episode under a core and a
        superseded core is history: neither is asked about."""
        if self._shorts_present([memory_id]):
            return "short"
        row = self._long_row(memory_id)
        if row is None:
            raise DraftError(f"operation {i}: no short-term or core '{memory_id}' to check")
        meta = row.get("metadata") or {}
        if meta.get("superseded_by"):
            raise DraftError(f"operation {i}: core '{memory_id}' was superseded; a check asks about a live core")
        if meta.get("kind", "core") != "core":
            raise DraftError(f"operation {i}: '{memory_id}' is a satellite, an episode under a core; a check asks "
                             "about a short-term or a core")
        return "long"

    @staticmethod
    def _check_address(chk: dict[str, Any]) -> str:
        return f"{chk.get('store') or 'loci'}:{chk.get('project') or '*'}/{chk.get('key')}"

    def _mark_checked(self, op: DraftOperation) -> None:
        """Say on the memory that it has been set against this value of this
        fact, so the next sleep does not ask the same question again. A new
        value of the fact is another question. So are other words of the same
        memory, when the asker says which words it asked about (check.part):
        a core is reworded as it grows, and the sentence that was asked about
        may not be the one that is there next month."""
        import json
        chk = op.check or {}
        mid = str(chk.get("memory_id"))
        long = chk.get("tier") == "long"
        row = self._long_row(mid) if long else (self._shorts_present([mid]) or [None])[0]
        if row is None:
            return
        was = _maybe_json((row.get("metadata") or {}).get("checked")) or []
        token = (self._check_address(chk) + (f"#{chk['fact_id']}" if chk.get("fact_id") else "")
                 + (f"~{chk['part']}" if chk.get("part") else ""))
        seen = sorted({str(x) for x in (was if isinstance(was, list) else [was])} | {token})
        self._apply_metadata_updates(self.long if long else self.short, row["id"], {"checked": json.dumps(seen)})

    @staticmethod
    def _check_label(idx: int, op: DraftOperation, verdict: str, dec: dict[str, Any]) -> str:
        """The label a decision gives a check: its own, or the small model's
        guess on a bare approve. A check is never denied: there is nothing to
        redraft, and "neither" is always there to say."""
        if verdict == "deny":
            raise DraftError(f"operation {idx} is a check: it is answered with \"label\" "
                             f"({', '.join(CHECK_LABELS)}), not denied. neither is the answer when it is not one of the others")
        label = dec.get("label")
        if label is None:
            if verdict != "approve":
                raise DraftError(f"operation {idx} is a check: give \"label\" ({', '.join(CHECK_LABELS)})")
            label = (op.check or {}).get("guess")
            if label is None:
                raise DraftError(f"operation {idx} is a check with no guess to approve: give \"label\" "
                                 f"({', '.join(CHECK_LABELS)})")
        label = str(label).strip().lower()
        if label not in CHECK_LABELS:
            raise DraftError(f"operation {idx}: label must be one of {', '.join(CHECK_LABELS)}")
        return label

    BASIS_MAX_CHARS = 600

    @classmethod
    def _check_basis(cls, idx: int, dec: dict[str, Any]) -> str:
        """What a check's label rests on, in the reviewer's words (20 Dec
        2026). Chad's ask: a label alone teaches the small model WHAT was
        answered and not why, and the why is what lets it tell a same-topic
        neighbour from a real disagreement next time.

        Every answer carries one (22 Dec 2026), all three labels and a bare
        approve of the guess as well: an answer nobody can say the basis of is
        a guess, and the same line is what whoever settles a held memory or a
        core at odds reads first. It is the evidence in the pair: for
        "different" what each one says, for "same" the claim they share, for
        "neither" what the sentence is about instead."""
        basis = dec.get("basis")
        if basis is not None and not isinstance(basis, str):
            raise DraftError(f"operation {idx}: basis is a line of text, what the label rests on")
        basis = " ".join((basis or "").split())
        if not basis:
            raise DraftError(f"operation {idx} is a check: say what the label rests on in \"basis\", a line. For "
                             "\"different\", what each one says; for \"same\", the claim they share; for \"neither\", "
                             "what the sentence is about instead. A bare approve of the guess needs one too")
        if len(basis) > cls.BASIS_MAX_CHARS:
            raise DraftError(f"operation {idx}: basis is a line or two ({cls.BASIS_MAX_CHARS} characters at most), "
                             f"not {len(basis)}: what the label rests on, not the whole argument")
        return basis

    def _apply_check(self, d: Draft, op: DraftOperation, label: str, from_guess: bool,
                     basis: Optional[str] = None) -> dict[str, Any]:
        """Keep the answer on the operation. When a short-term says something
        different and is the newer of the two, hold it: it may be the only
        place the newer word is, and it must not age out before the fact has
        been looked at (release_hold lets it go).

        A core that says something different is MARKED as at odds with the
        fact, whichever is the newer (mark_at_odds). Nothing is held: a core
        does not age out. But a core is what a recall leads with, so one that
        disagrees with a fact is worth knowing about from either side."""
        chk = dict(op.check or {})
        long = chk.get("tier") == "long"
        held = marked = False
        if label == "different" and long:
            marked = self.mark_at_odds(str(chk.get("memory_id")), {
                "with": self._check_address(chk), "fact_id": chk.get("fact_id"), "said": op.content,
                "part": chk.get("part"), "newer": chk.get("newer"), "memory_at": chk.get("memory_at"),
                "at": time.time(), "draft": d.id, **({"basis": basis} if basis else {})})
        elif label == "different" and chk.get("newer") == "memory":
            held = self.update_short_metadata(str(chk.get("memory_id")), {
                "held_for": self._check_address(chk), "held_at": time.time(), "held_by_draft": d.id})
        chk.update({"label": label, "held": bool(held)})
        out = {"long_term_id": None, "kind": "check", "label": label, "held": bool(held)}
        if long:
            chk["marked"] = out["marked"] = bool(marked)
        if basis:
            chk["basis"] = out["basis"] = basis
        if from_guess:
            chk["label_from"] = "guess"
        op.check = chk
        return out

    # -- the shape an approval lands in ----------------------------------------
    def _final_shape(self, d: Draft, idx: int, op: DraftOperation, dec: dict[str, Any]) -> dict[str, Any]:
        """What an approved operation will be once the reviewer's fixes are
        in: its kind, target and restatement. Checked here, before anything
        is applied, so a refused decision changes nothing."""
        ek, et, er = dec.get("edited_kind"), dec.get("edited_target_core_id"), dec.get("edited_restated_content")
        if (ek is not None or et is not None or er is not None) and not d.terminal:
            raise DraftError(f"operation {idx}: edited_kind, edited_target_core_id and edited_restated_content are "
                             "only allowed on a terminal draft; deny with a critique and let the hippocampus redraft")
        kind = op.kind
        if ek is not None:
            try:
                kind = DraftOpKind(str(ek).strip().lower())
            except ValueError:
                raise DraftError(f"operation {idx}: edited_kind must be one of "
                                 f"{', '.join(k.value for k in DraftOpKind)}")
        if kind == DraftOpKind.CHECK:
            raise DraftError(f"operation {idx}: an operation cannot be edited into a check; a check is a question "
                             "the hippocampus asks, with a memory and a fact of its own")
        target, target_op = op.target_core_id, op.target_op
        if kind in (DraftOpKind.NEW_CORE, DraftOpKind.VERBATIM, DraftOpKind.AGE_OUT, DraftOpKind.PROMOTE):
            target, target_op = None, None
        elif et is not None:
            target, target_op = str(et).strip(), None
        core_text: Optional[str] = None
        if kind in _TARGETED:
            if target_op is not None:
                t = d.operations[target_op]
                core_text = t.edited_content if t.edited_content is not None else t.content
            else:
                if not target:
                    raise DraftError(f"operation {idx}: a {kind.value} needs a core; give edited_target_core_id")
                row = self._long_row(target)
                if row is None:
                    raise DraftError(f"operation {idx}: no long-term entry '{target}'")
                if row["metadata"].get("kind", "core") != "core":
                    raise DraftError(f"operation {idx}: '{target}' is a satellite, not a core")
                core_text = row["content"]
        sat_id: Optional[str] = None
        if kind == DraftOpKind.PROMOTE:
            es = dec.get("edited_target_satellite_id")
            sat_id = str(es).strip() if es is not None else op.target_satellite_id
            sat_row = self._promote_row(idx, sat_id)
            sat_id = sat_row["id"]
        content = dec.get("edited_content") if dec.get("edited_content") is not None else op.content
        if kind == DraftOpKind.PROMOTE and not str(content or "").strip():
            content = sat_row["content"]              # the episode's own words stand as the core until retold
        if kind not in (DraftOpKind.ATTACH, DraftOpKind.AGE_OUT) and not str(content or "").strip():
            raise DraftError(f"operation {idx}: a {kind.value} needs content; give edited_content")
        sources = self._edited_sources(idx, op, dec.get("edited_source_short_ids"))
        if kind == DraftOpKind.AGE_OUT and not sources:
            raise DraftError(f"operation {idx}: an age_out names no short-term to let go")
        also = op.also_target_core_ids if kind == DraftOpKind.ATTACH else []
        if dec.get("edited_also_core_ids") is not None:
            # like the sources, a judgement that changes no text: any attempt
            if kind != DraftOpKind.ATTACH:
                raise DraftError(f"operation {idx}: edited_also_core_ids is only for an attach")
            also = self._check_cores(idx, dec["edited_also_core_ids"], "edited_also_core_ids")
        also = [c for c in also if c != target]
        if kind == DraftOpKind.RETELL and str(content or "").strip() == (core_text or "").strip():
            raise DraftError(f"operation {idx}: a retell that keeps the core's wording changes nothing; "
                             "give edited_content, or deny it")
        restated = (str(er) if er is not None else op.restated_content) if kind == DraftOpKind.ATTACH else None
        restated = (restated or "").strip() or None
        choice = dec.get("restate")
        if choice is False:
            restated = None
        if kind == DraftOpKind.ATTACH and not restated and not str(content or "").strip() and not sources:
            raise DraftError(f"operation {idx}: an attach with no episode, no text and no rewording does nothing; "
                             "give edited_content or edited_source_short_ids, or deny it")
        if restated and choice is not True:
            why = restate_problem(core_text or "", restated, str(content or ""))
            if why:
                raise DraftError(
                    f"operation {idx}: approving this would REPLACE the wording of core {target or 'in this draft'} "
                    f"with text that {why}. Approve with \"restate\": false to attach the episode and keep the "
                    f"core's wording, or with \"restate\": true if you have compared the two and want the "
                    f"rewording, or deny it.")
        links: list[str] = []
        if dec.get("link_satellite_ids") is not None:
            # like the sources, a judgement that changes no text: any attempt
            if not (kind in _LINKABLE or (kind == DraftOpKind.ATTACH and restated)):
                raise DraftError(f"operation {idx}: link_satellite_ids is for an approval that leaves a core new or "
                                 f"newly worded (new_core, supersede, retell, verbatim, an attach that restates), "
                                 f"not a {kind.value}{' that keeps the wording' if kind == DraftOpKind.ATTACH else ''}")
            links = self._check_satellites(idx, dec["link_satellite_ids"], "link_satellite_ids")
        return {"kind": kind, "target_core_id": target, "target_op": target_op, "restated_content": restated,
                "source_short_ids": sources, "also_target_core_ids": also, "link_satellite_ids": links,
                "target_satellite_id": sat_id}

    def _check_satellites(self, i: int, ids: Any, field: str) -> list[str]:
        """A list of live satellite ids, or the reason it is not one."""
        if not isinstance(ids, list) or not all(isinstance(s, str) and s.strip() for s in ids):
            raise DraftError(f"operation {i}: {field} must be a list of satellite ids")
        out = list(dict.fromkeys(s.strip() for s in ids))
        for sid in out:
            row = self._long_row(sid)
            if row is None:
                raise DraftError(f"operation {i}: {field} names no long-term entry '{sid}'")
            if row["metadata"].get("kind", "core") != "satellite":
                raise DraftError(f"operation {i}: {field} names '{sid}', a core, not a satellite")
        return out

    def _edited_sources(self, idx: int, op: DraftOperation, edited: Any) -> list[str]:
        """The short-terms an approval consumes: the drafted list, or the
        reviewer's. A name the op did not already carry must be in short-term
        now - a typo would archive nothing and say nothing."""
        if edited is None:
            return list(op.source_short_ids)
        if not isinstance(edited, list) or not all(isinstance(s, str) and s.strip() for s in edited):
            raise DraftError(f"operation {idx}: edited_source_short_ids must be a list of short-term ids")
        ids = list(dict.fromkeys(s.strip() for s in edited))
        new = [s for s in ids if s not in op.source_short_ids]
        present = {r["id"] for r in self._shorts_present(new)}
        gone = [s for s in new if s not in present]
        if gone:
            raise DraftError(f"operation {idx}: not in short-term: {', '.join(gone)} "
                             "(a typo, or it was promoted or aged out)")
        return ids

    @staticmethod
    def _take_final_shape(op: DraftOperation, final: dict[str, Any]) -> None:
        """Put the checked shape on the operation; what was drafted is kept
        in review_edits for the audit."""
        for field in ("kind", "target_core_id", "target_op", "restated_content", "source_short_ids",
                      "also_target_core_ids", "target_satellite_id"):
            was, now = getattr(op, field), final[field]
            if was != now:
                op.review_edits[field] = was.value if isinstance(was, DraftOpKind) else was
                setattr(op, field, now)

    # -- what the reviewer needs in front of them ------------------------------
    def review_view(self, draft_id: str) -> Optional[dict[str, Any]]:
        """A draft as its reviewer should see it: each operation beside the
        core it would change, a restatement already checked against that
        core, and - on a redraft - every earlier version of the operation
        with the critique that sent it back. On the last attempt the reviewer
        takes the best of these, edits as needed and approves."""
        d = self.get_draft(draft_id)
        if d is None:
            return None
        chain = {x.attempt: x for x in self.draft_chain(d.cluster_id or d.id)}
        out = d.model_dump()
        # WHAT A CHECK ASKS IS SAID ONCE (28 Dec 2026). Each waiting check used
        # to carry the whole of it, nine hundred characters a time, and a night's
        # thirty of them made a draft no reviewer could read in one piece (33
        # operations, 101,046 characters, on 21 Dec 2026). The draft says it once
        # (checks_how); each check says only what is its own: the guess, and what
        # "different" would do here. A memory asked about twice is shown once.
        waiting = [op for op in d.operations if op.kind == DraftOpKind.CHECK and op.status == OpStatus.PENDING]
        if waiting:
            tiers = {(op.check or {}).get("tier") or "short" for op in waiting}
            how = ("A check is a question, and it changes nothing in long-term: does the sentence (content) say the "
                   "same as the fact (check.value), something different, or neither? Answer with \"label\": \"same\", "
                   "\"different\" or \"neither\", and with \"basis\": a line saying what the label rests on, which every "
                   "answer needs (for different, what each one says; for same, the claim they share; for neither, what "
                   "the sentence is about instead). A bare approve takes the small model's guess where there is one, "
                   "and still says its basis. neither is the answer for a question, a plan, or a sentence that is about "
                   "the same thing and neither agrees nor disagrees. Which of the two is right is not decided here: "
                   "that is yours to settle, in the store that keeps the fact.")
            if "short" in tiers:
                how += (" A check about a short-term memory: different, when the memory is the newer of the two "
                        "(check.newer), holds the memory in short-term until the fact has been looked at.")
            if "long" in tiers:
                how += (" A check about a core (memory.tier \"long\") changes none of the core's words: different marks "
                        "the core as at odds with the fact, whichever of the two is the newer; nothing is held, because "
                        "a core does not age out. A core is changed by a new memory that rewords it.")
            out["checks_how"] = how
        shown: dict[str, int] = {}
        for op, view in zip(d.operations, out["operations"]):
            if op.kind == DraftOpKind.CHECK:
                chk = op.check or {}
                long = chk.get("tier") == "long"
                mid = str(chk.get("memory_id"))
                row = (self._long_row(mid) if long else (self._shorts_present([mid]) or [None])[0])
                rmeta = (row.get("metadata") or {}) if row else {}
                view["memory"] = {"id": chk.get("memory_id"), "content": row["content"] if row else None,
                                  "ts": (rmeta.get("restated_at") or rmeta.get("created_at")) if long else rmeta.get("ts"),
                                  "gone": row is None}
                if row is not None and mid in shown:
                    # the same memory as an earlier check in this draft: its words are there
                    view["memory"]["content"] = None
                    view["memory"]["content_in_op"] = shown[mid]
                elif row is not None:
                    shown[mid] = op.index
                if long:
                    view["memory"]["tier"] = "long"
                if op.status == OpStatus.PENDING:
                    newer = chk.get("newer")
                    view["check_check"] = (
                        ("a question about a core" if long else "a question") + ": label and basis (see checks_how)"
                        + (f"; a bare approve takes the small model's guess, {chk.get('guess')!r}. " if chk.get("guess") else
                           "; there is no guess to take, so it needs a label. ")
                        + (f"different would mark this core as at odds with the fact (check.newer is {newer!r}); "
                           "nothing is held." if long else
                           f"different would hold this memory: it is the newer of the two (check.newer is {newer!r})."
                           if newer == "memory" else
                           f"different would hold nothing here (check.newer is {newer!r}: the memory is not known to "
                           "be the newer word)."))
                continue
            core_text = None
            if op.kind in _TARGETED:
                if op.target_op is not None and 0 <= op.target_op < len(d.operations):
                    core_text = d.operations[op.target_op].content
                    view["target_core"] = {"op": op.target_op, "content": core_text}
                elif op.target_core_id:
                    row = self._long_row(op.target_core_id)
                    core_text = row["content"] if row else None
                    view["target_core"] = {"id": op.target_core_id, "content": core_text,
                                           "gone": row is None}
            if op.kind == DraftOpKind.ATTACH and (op.restated_content or "").strip() and op.status == OpStatus.PENDING:
                why = restate_problem(core_text or "", op.restated_content or "", op.content)
                view["restate_check"] = (
                    f"REFUSED as it stands: the rewording {why}. Approve with \"restate\": false to keep the "
                    f"core's wording." if why else
                    "approving REPLACES target_core's wording with restated_content: compare them first")
            if op.kind == DraftOpKind.RETELL and op.status == OpStatus.PENDING and core_text is not None:
                old_w, new_w = _words(core_text), _words(op.content or "")
                kept = round(100 * len(old_w & new_w) / len(old_w)) if old_w else 100
                view["retell_check"] = (
                    f"approving REPLACES the core's wording ({len(core_text) // 4} tokens) with content "
                    f"({len(op.content or '') // 4} tokens, keeping {kept}% of its words); the old wording hangs "
                    "under the core as its episode, and undo_restate brings it back. Read both: a retelling keeps "
                    "the names, dates, numbers and quotes that matter and adds nothing. Approve with edited_content "
                    "to retell it yourself, or deny it.")
            if op.kind == DraftOpKind.SUPERSEDE and op.status == OpStatus.PENDING:
                view["replace_check"] = self._replace_check(op, core_text)
            rewords = op.kind == DraftOpKind.ATTACH and (op.restated_content or "").strip()
            if op.status == OpStatus.PENDING and (op.kind in _LINKABLE or rewords):
                near = self.nearby_satellites(op.restated_content if rewords else op.content, op.topic,
                                              exclude_core_ids=[op.target_core_id] if op.target_core_id else [])
                if near:
                    view["nearby_satellites"] = near
                    view["link_check"] = (
                        "these existing episodes sit closest to this core. If one is part of this story too, approve "
                        "with link_satellite_ids to hang it under this core as well; it keeps the cores it hangs on "
                        "now. Sitting close is not the same as belonging: name only the ones that do.")
            if op.kind == DraftOpKind.PROMOTE and op.status == OpStatus.PENDING:
                srow = self._long_row(op.target_satellite_id or "")
                if srow is None:
                    view["target_satellite"] = {"id": op.target_satellite_id, "gone": True}
                else:
                    from .collections import satellite_parents
                    hit = self.hits.get(srow["id"]) or {}
                    view["target_satellite"] = {"id": srow["id"], "content": srow["content"],
                                                "cores": satellite_parents(srow["metadata"]),
                                                "recall_hits": int(hit.get("n", 0) or 0), "last_hit": hit.get("last")}
                    own = not str(op.content or "").strip() or str(op.content).strip() == (srow["content"] or "").strip()
                    view["promote_check"] = (
                        "approving makes this episode a core of its own: content becomes the new core's text, and the "
                        "episode stays a satellite under the core it grew under AND under the new core (the link both "
                        "ways; the old core loses nothing). "
                        + ("content is the episode's own words: a core is the retelling, so deny with 'retell it', or on "
                           "the last attempt approve with edited_content." if own else
                           "Read the retelling against the episode: names, dates, numbers and quotes kept, nothing added.")
                        + " If it should not be a core at all, deny with 'do not promote' and why: it stays the "
                          "satellite it is and is not drafted again.")
            if op.kind == DraftOpKind.AGE_OUT and op.status == OpStatus.PENDING:
                gone = self._shorts_present(list(op.source_short_ids))
                view["letting_go"] = [{"id": r["id"], "content": r["content"],
                                       "ts": (r.get("metadata") or {}).get("ts")} for r in gone]
                view["age_out_check"] = (
                    "approving lets these short-terms go: archived to pruned, then gone at the sweep. Keep one only "
                    "if it is a fact that will be needed again or a moment that would be missed; to keep it, "
                    "deny with where it belongs (a core to support, or a new core); on the last attempt approve "
                    "with edited_kind instead (attach + edited_target_core_id keeps the memory itself under that "
                    "core; new_core needs edited_content).")
            if op.kind in (DraftOpKind.NEW_CORE, DraftOpKind.SUPERSEDE) and op.status == OpStatus.PENDING:
                same = [r["id"] for r in self._shorts_present(list(op.source_short_ids))
                        if (r.get("content") or "").strip() == (op.content or "").strip()]
                if same:
                    view["core_check"] = (
                        f"content is the episode's own words ({', '.join(same)}). A core is the retelling; the "
                        "episode itself is kept under it as a satellite when this lands. Deny with 'retell it' "
                        "unless these words are the point, or on the last attempt approve with edited_content.")
            earlier, at, ref = [], d.attempt - 1, op.redraft_of
            while ref is not None and at in chain and 0 <= ref < len(chain[at].operations):
                prev = chain[at].operations[ref]
                earlier.append({"attempt": at, "kind": prev.kind.value, "target_core_id": prev.target_core_id,
                                "content": prev.content, "source_short_ids": list(prev.source_short_ids),
                                "critique": prev.critique})
                at, ref = at - 1, prev.redraft_of
            if earlier:
                view["earlier_attempts"] = earlier
            if op.status == OpStatus.DENIED and d.attempt + 1 in chain:
                # The other direction: where a denied operation went. Read alone,
                # attempt 1 shows it denied and nothing after (23 Oct 2026, when a
                # woken me took a landed episode for a lost one).
                nxt = chain[d.attempt + 1]
                later = [{"draft_id": nxt.id, "attempt": nxt.attempt, "op": x.index, "kind": x.kind.value,
                          "status": x.status.value, "target_core_id": x.target_core_id,
                          **({"long_term_id": x.long_term_id} if x.long_term_id else {})}
                         for x in nxt.operations if x.redraft_of == op.index]
                view["redrafted_in"] = later or [{"draft_id": nxt.id, "attempt": nxt.attempt,
                                                  "withdrawn": "the redraft carried nothing for this operation"}]
            if (op.status == OpStatus.PENDING and op.kind != DraftOpKind.AGE_OUT
                    and not (op.kind in (DraftOpKind.RETELL, DraftOpKind.PROMOTE) and not op.source_short_ids)):
                self._sources_check(op, earlier, view)       # a retell or a promote cites no short-term, by design
            if op.status == OpStatus.PENDING and op.source_short_ids:
                self._orbit_check(op, view)
        if d.terminal and d.status == DraftStatus.PENDING:
            # The reviewer holds the pen here, and the old note ("land each one,
            # deny only what should not be in memory at all") read as keep
            # everything - on the one attempt where nothing pushes back. Design
            # note, 22 Oct 2026: the bar does not move with the pen, and a
            # moment is kept on its own, since moments do not repeat the way
            # facts do.
            stays = ("its memories stay in short-term and the next sleep decides them again, so denying "
                     "only puts the question off" if d.extra.get("sleep_flow") == "aging" else
                     "its memory stays in short-term, where a memory at the end of its week ages out anyway, "
                     "so denying an age_out does not keep it")
            out["last_attempt"] = (
                "This is the last attempt, and the pen is yours: approve each operation, approve it with your "
                "fixes (edited_content, edited_kind, edited_target_core_id, edited_restated_content with "
                "\"restate\": true to reword the core yourself on an attach, \"restate\": false, "
                "edited_source_short_ids, edited_also_core_ids), taking the best wording from earlier_attempts, "
                "or deny it. Holding the pen does not lower the bar. Keep a memory only if it is a fact that "
                "will be needed again, or a moment that would be missed - a joke, a first, something fun - "
                "which needs no other memories behind it. Whatever is neither goes, and when in doubt it goes: "
                f"approving an age_out lands it. A denied operation is dropped: {stays}.")
        return out

    @staticmethod
    def _replace_check(op: DraftOperation, core_text: Optional[str]) -> str:
        """What a replace has to show: the sentence of the old core it proves
        wrong. Without one it is support or a refine, not a replace."""
        quote = (op.contradicts or "").strip()
        lead = ("approving makes the old core a satellite of this one and moves its satellites under it as "
                "history; the new core's evidence is its own. ")
        if not quote:
            return lead + ("It quotes NO sentence of the old core as wrong: if the old core still gets the "
                           "main point right, this is support or a refine, not a replace.")
        qw, cw = _words(quote), _words(core_text or "")
        found = quote.lower() in (core_text or "").lower() or (bool(qw) and len(qw & cw) / len(qw) >= 0.8)
        return lead + (f"It says the old core is wrong where it says: \"{quote}\"" +
                       ("" if found else " - which is NOT in the core as written; check it before approving."))

    def _sources_check(self, op: DraftOperation, earlier: list[dict[str, Any]], view: dict[str, Any]) -> None:
        """What a pending operation leaves in short-term: the fragments the
        hippocampus cited but found its text does not carry, and the ones an
        earlier attempt cited, that are still there. Shown in full, since
        whether the text carries them is the reviewer's call."""
        cited = [*op.left_short_ids, *(s for e in earlier for s in e["source_short_ids"])]
        left = self._shorts_present([s for s in cited if s not in op.source_short_ids])
        if not left and op.source_short_ids:
            return
        if left:
            view["left_in_short_term"] = [{"id": r["id"], "content": r["content"]} for r in left]
        lead = ("names no short-term: approving it archives nothing, so what it was drafted from stays in "
                "short-term and a later sleep drafts it again" if not op.source_short_ids else
                "leaves fragments it cited in short-term")
        view["sources_check"] = (
            f"{lead}. left_in_short_term has the ones still there. If your approval carries one - every "
            "sentence of it, in content or edited_content - approve with edited_source_short_ids listing it "
            "with the rest; if not, leave it for a later sleep." if left else f"{lead}.")

    def _orbit_check(self, op: DraftOperation, view: dict[str, Any]) -> None:
        """Where the fragments already belong (config.OrbitConfig): the cores
        each source short orbits, with the distance, and a word when the
        operation goes against it. The orbit is the attach hint the drafter
        and the reviewer should both see (on 20 Oct 2026 a draft aimed three
        attaches at the wrong core; on 29 Oct nine proposed satellites that
        already existed). A short orbiting nothing is the new-core candidate;
        one orbiting two cores is a shared episode (also_core_ids)."""
        rows = self._shorts_present(list(op.source_short_ids))
        orbits: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            o = self.orbit_of(r["metadata"])
            if o:
                orbits[r["id"]] = [{"core_id": c, **({"distance": d} if d is not None else {})} for c, d in o]
        if not orbits and not rows:
            return
        view["orbit"] = orbits
        cores = list(dict.fromkeys(c for o in orbits.values() for c in [x["core_id"] for x in o]))
        targets = [t for t in [op.target_core_id, *op.also_target_core_ids] if t]
        notes: list[str] = []
        if op.kind == DraftOpKind.ATTACH and op.target_core_id and cores and op.target_core_id not in cores:
            notes.append(f"the episode orbits {', '.join(cores)} and this attach aims at {op.target_core_id}, which "
                         "it does not orbit: check the target (edited_target_core_id on the last attempt, or deny "
                         "with where it belongs)")
        if op.kind == DraftOpKind.ATTACH and len(cores) > 1 and [c for c in cores if c not in targets]:
            notes.append("the episode orbits more than one core: if it supports both, approve with "
                         "edited_also_core_ids naming the other")
        if op.kind in (DraftOpKind.NEW_CORE, DraftOpKind.VERBATIM) and cores:
            notes.append(f"its source orbits {', '.join(cores)}: an attach there may be the better shape, unless "
                         "this is a story of its own")
        if op.kind == DraftOpKind.AGE_OUT and cores:
            notes.append(f"its source orbits {', '.join(cores)}: letting it go lets a connected short go. Fine when "
                         "the connection is weak (see the distance); otherwise deny with 'attach to <core>'")
        if not orbits and op.kind == DraftOpKind.ATTACH:
            notes.append("its source orbits no core: nothing in the store sits close to it. A real attach is "
                         "still possible (the orbit is a hint, not a rule), but look twice at the target")
        if notes:
            view["orbit_check"] = "; ".join(notes) + "."

    def _shorts_present(self, ids: list[str]) -> list[dict[str, Any]]:
        """The short-terms among these ids, in the order given."""
        ids = list(dict.fromkeys(ids))
        if not ids:
            return []
        rows = {r["id"]: r for r in _zip_get(self.short.get(ids=ids, include=["documents", "metadatas"]), None)}
        return [rows[s] for s in ids if s in rows]

    # -- apply ----------------------------------------------------------------
    def _long_row(self, entry_id: str) -> Optional[dict[str, Any]]:
        rows = _zip_get(self.long.get(ids=[entry_id], include=["documents", "metadatas"]), None)
        return rows[0] if rows else None

    def _archive_sources(self, ids: list[str], d: Optional[Draft] = None, op: Optional[DraftOperation] = None,
                         into: Optional[str] = None, satellites: Optional[list[str]] = None) -> int:
        """The short-terms an approved operation was made from go to the
        pruned archive, each saying what it became (see archive_pruned)."""
        if not ids:
            return 0
        existing = self.short.get(ids=ids, include=["documents", "metadatas"])
        rows = _zip_get(existing, None)
        if rows:
            why = None
            if d is not None and op is not None:
                why = {"consumed_by_draft": d.id, "consumed_by_op": op.index, "consumed_as": op.kind.value,
                       **({"consumed_into": into} if into else {}),
                       **({"consumed_satellites": list(satellites)} if satellites else {})}
            self.archive_pruned(rows, why)
            self.delete_short([r["id"] for r in rows])
        return len(rows)

    def _apply_operation(self, d: Draft, op: DraftOperation) -> dict[str, Any]:
        content = op.edited_content if op.edited_content is not None else op.content
        base_extra = {"from_draft_id": d.id, "draft_op": op.index,
                      "cluster_id": d.cluster_id or d.id,
                      "source_short_ids": list(op.source_short_ids)}
        if op.edited_content is not None:
            base_extra["edited_on_review"] = True
            base_extra["original_op_content"] = op.content
        # the pictures the source episodes carry: what is made from them keeps them
        inherited = self.sources_eidetic(list(op.source_short_ids))
        if inherited:
            base_extra["eidetic"] = inherited

        if op.kind == DraftOpKind.NEW_CORE:
            entry = LongTermEntry(content=content, topic=op.topic, kind="core",
                                  evidence_count=max(1, op.evidence_count),
                                  source=Source.CONSOLIDATOR, extra=base_extra)
            self.add_long(entry)
            kept = self._keep_episodes(d, op, entry.id, entry.content, entry.topic)
            archived = self._archive_sources(op.source_short_ids, d, op, entry.id, kept)
            return {"long_term_id": entry.id, "kind": "core", "satellite_ids": kept, "shorts_archived": archived}

        if op.kind == DraftOpKind.AGE_OUT:
            # Let go: what aging out always did, but as a verdict the reviewer saw.
            archived = self._archive_sources(op.source_short_ids, d, op)
            return {"long_term_id": None, "kind": "age_out", "shorts_archived": archived}

        if op.kind == DraftOpKind.VERBATIM:
            entry = LongTermEntry(content=content, topic=op.topic, kind="core",
                                  evidence_count=1, source=Source.CONSOLIDATOR,
                                  extra={**base_extra, "preserved_verbatim": True})
            self.add_long(entry)
            archived = self._archive_sources(op.source_short_ids, d, op, entry.id)
            return {"long_term_id": entry.id, "kind": "core", "shorts_archived": archived}

        if op.kind == DraftOpKind.ATTACH:
            core = self._long_row(op.target_core_id)
            if core is None:
                raise DraftError(f"core '{op.target_core_id}' is gone")
            # the other cores the same episode supports; one purged meanwhile is skipped
            also = []
            for cid in dict.fromkeys(op.also_target_core_ids):
                row = self._long_row(cid) if cid != op.target_core_id else None
                if row is not None and row["metadata"].get("kind", "core") == "core":
                    also.append(cid)
            sat_ids: list[str] = []
            if (content or "").strip():
                sat = LongTermEntry(content=content, topic=op.topic or core["metadata"].get("topic"),
                                    kind="satellite", core_id=op.target_core_id, also_core_ids=also,
                                    evidence_count=max(1, op.evidence_count),
                                    source=Source.CONSOLIDATOR, extra=base_extra)
                self.add_long(sat)
                sat_ids.append(sat.id)
            else:
                # SUPPORT: the memory itself becomes the satellite - its own
                # words and its date, not a small model's summary of it
                sat_ids = self._keep_episodes(d, op, op.target_core_id, core["content"],
                                              op.topic or core["metadata"].get("topic"), also=also)
            # the core grows: evidence, freshness, its pictures, and possibly its wording
            meta = dict(core["metadata"])
            meta["evidence_count"] = int(meta.get("evidence_count", 1) or 1) + max(1, op.evidence_count)
            meta["last_confirmed"] = time.time()
            if inherited:
                meta["eidetic"] = self.merge_eidetic(self.eidetic_in(meta), inherited)
            restated = op.restated_content
            if restated and restated.strip() and restated.strip() != core["content"]:
                self._restate_long(op.target_core_id, restated.strip(), meta)       # REFINE
            else:
                self.long.update(ids=[op.target_core_id], metadatas=[_clean_meta(meta)])
            for cid in also:
                self._grow_core(cid, max(1, op.evidence_count))
            archived = self._archive_sources(op.source_short_ids, d, op, op.target_core_id, sat_ids)
            return {"long_term_id": op.target_core_id, "satellite_id": sat_ids[0] if sat_ids else None,
                    "satellite_ids": sat_ids, "also_core_ids": also,
                    "kind": "attach", "restated": bool(restated),
                    "evidence_count": meta["evidence_count"], "shorts_archived": archived}

        if op.kind == DraftOpKind.PROMOTE:
            return self._apply_promote(d, op, content, base_extra, inherited)

        if op.kind == DraftOpKind.SUPERSEDE:
            old = self._long_row(op.target_core_id)
            if old is None:
                raise DraftError(f"core '{op.target_core_id}' is gone")
            # the old core's pictures come forward with the new one; the old keeps its own
            carried = self.merge_eidetic(self.eidetic_in(old["metadata"]), inherited)
            # Its evidence is its own: the old core's episodes were evidence for
            # the claim that turned out wrong (refine-vs-replace, 22 Oct 2026).
            entry = LongTermEntry(content=content, topic=op.topic or old["metadata"].get("topic"),
                                  kind="core", evidence_count=max(1, op.evidence_count),
                                  source=Source.CONSOLIDATOR,
                                  extra={**base_extra, "supersedes": op.target_core_id,
                                         **({"contradicts": op.contradicts} if op.contradicts else {}),
                                         **({"eidetic": carried} if carried else {})})
            self.add_long(entry)
            moved, carried = self._demote_into(old, entry.id)
            orbits_moved, orbits_released = getattr(self, "_last_orbit_retest", (0, 0))
            kept = self._keep_episodes(d, op, entry.id, entry.content, entry.topic)
            archived = self._archive_sources(op.source_short_ids, d, op, entry.id, kept)
            return {"long_term_id": entry.id, "kind": "core", "superseded": op.target_core_id,
                    "satellite_ids": kept, "moved_satellites": moved, "carried": carried,
                    "history": moved - carried, "orbits_moved": orbits_moved,
                    "orbits_released": orbits_released, "shorts_archived": archived}

        if op.kind == DraftOpKind.RETELL:
            core = self._long_row(op.target_core_id)
            if core is None:
                raise DraftError(f"core '{op.target_core_id}' is gone")
            old_text = (core["content"] or "").strip()
            meta = dict(core["metadata"])
            sat_id = None
            # the old wording becomes the core's episode - once; a core that was
            # overwritten with its own satellite's text (seen 1 Oct 2026) is not doubled
            already = any((s.get("content") or "").strip() == old_text for s in self.satellites_of(op.target_core_id))
            if old_text and not already:
                own = self.eidetic_in(meta)
                sat = LongTermEntry(content=old_text, topic=meta.get("topic"), kind="satellite",
                                    core_id=op.target_core_id, evidence_count=1, source=Source.CONSOLIDATOR,
                                    created_at=float(meta.get("created_at") or time.time()),
                                    extra={**base_extra, "kept_episode": True, "was_core": True,
                                           "carry": True,   # the same story, told longer: it keeps its pull
                                           **({"eidetic": own} if own else {})})
                self.add_long(sat)
                sat_id = sat.id
            if inherited:
                meta["eidetic"] = self.merge_eidetic(self.eidetic_in(meta), inherited)
            # the wording changes; the evidence does not - a retelling is not new evidence
            self._restate_long(op.target_core_id, (content or "").strip(), meta)
            archived = self._archive_sources(op.source_short_ids, d, op, op.target_core_id)
            return {"long_term_id": op.target_core_id, "kind": "retell", "satellite_id": sat_id,
                    "shorts_archived": archived}

        raise DraftError(f"unknown operation kind {op.kind!r}")

    def _apply_promote(self, d: Draft, op: DraftOperation, content: str, base_extra: dict[str, Any],
                       inherited: Any) -> dict[str, Any]:
        """Glitter strong enough becomes a core (the lifecycle design, 21 Oct 2026). The
        satellite becomes a core of its own with `content` as its retelling;
        the episode itself stays where it hung AND hangs under the new core
        too (a shared satellite, the link both ways), so the old core loses
        nothing and the new one starts with its first episode in place."""
        from .collections import satellite_parents
        sat = self._promote_row(op.index, op.target_satellite_id)
        smeta = dict(sat["metadata"])
        parents = satellite_parents(smeta)
        hit = self.hits.get(sat["id"]) or {}
        text = str(content or "").strip() or (sat["content"] or "")
        core = LongTermEntry(content=text, topic=op.topic or smeta.get("topic"), kind="core",
                             evidence_count=max(1, op.evidence_count), source=Source.CONSOLIDATOR,
                             extra={**base_extra, "promoted_from_satellite": sat["id"], "grew_under": list(parents),
                                    "recall_hits_at_promotion": int(hit.get("n", 0) or 0)})
        pics = self.eidetic_in(smeta)
        if pics:
            core.extra["eidetic"] = self.merge_eidetic(pics, inherited or [])
        elif inherited:
            core.extra["eidetic"] = inherited
        self.add_long(core)
        # the episode hangs under the new core as well, and remembers what it became
        self._set_parents(sat, [*parents, core.id], {"promote": core.id, "reason": "promoted to a core of its own"})
        row = self._long_row(sat["id"])
        if row is not None:
            m = dict(row["metadata"])
            m["promoted_to"] = core.id
            self.long.update(ids=[sat["id"]], metadatas=[_clean_meta(m)])
        return {"long_term_id": core.id, "kind": "core", "promoted_from": sat["id"], "grew_under": list(parents),
                "satellite_ids": [sat["id"]], "shorts_archived": 0}

    def _keep_episodes(self, d: Draft, op: DraftOperation, core_id: str, core_text: str,
                       topic: Optional[str], also: Optional[list[str]] = None) -> list[str]:
        """The episodes an operation was made from become satellites of its
        core - a new core's first ones, or a supported core's newest - each
        with its own date, topic and pictures, so the core can be the
        retelling and the detail still has somewhere to live. A source whose
        text IS the core's (verbatim; mechanical mode keeping the longest
        fragment whole) is not doubled under it."""
        ids = list(dict.fromkeys(op.source_short_ids))
        if not ids:
            return []
        rows = _zip_get(self.short.get(ids=ids, include=["documents", "metadatas"]), None)
        rows.sort(key=lambda r: float((r.get("metadata") or {}).get("ts") or 0))
        core_text = (core_text or "").strip()
        kept: list[str] = []
        for r in rows:
            text = (r.get("content") or "").strip()
            if not text or text == core_text:
                continue
            meta = r.get("metadata") or {}
            own = self.eidetic_in(meta)
            sat = LongTermEntry(content=text, topic=topic or meta.get("topic"), kind="satellite",
                                core_id=core_id, also_core_ids=list(also or []),
                                evidence_count=1, source=Source.CONSOLIDATOR,
                                created_at=float(meta.get("ts") or time.time()),
                                extra={"from_draft_id": d.id, "draft_op": op.index,
                                       "cluster_id": d.cluster_id or d.id, "source_short_ids": [r["id"]],
                                       "kept_episode": True, **({"eidetic": own} if own else {})})
            self.add_long(sat)
            kept.append(sat.id)
        return kept

    def _grow_core(self, core_id: str, by: int) -> None:
        """A core one more episode stands behind: its evidence and freshness."""
        row = self._long_row(core_id)
        if row is None:
            return
        meta = dict(row["metadata"])
        meta["evidence_count"] = int(meta.get("evidence_count", 1) or 1) + max(1, by)
        meta["last_confirmed"] = time.time()
        self.long.update(ids=[core_id], metadatas=[_clean_meta(meta)])

    def _demote_into(self, old: dict[str, Any], new_id: str) -> tuple[int, int]:
        """REPLACE, the core lifecycle (design note, 22 Oct 2026): the old
        core becomes a satellite of the core that replaced it, and every
        satellite of the old one moves under the new one, so the trail - what
        was believed, why it changed, what fixed it - hangs together under
        what is true now. superseded_by still points forward. A satellite
        that also supports another core keeps that home. The moved ones are
        history, not evidence: the new core's evidence_count is its own.

        THE PULL (29 Oct 2026): a planet that is superseded loses its
        gravitational pull. Each satellite that moves is tested against the
        core that replaced it: one at least as near to the new core as it was
        to the old still supports what is true now and keeps its pull
        (`carry: true`, it may lift the new core in recall); one that was about
        the old state hangs on as history with a broken pull (`carry: false`,
        never lifts). The distances ride on the satellite (pull_old, pull_new)
        so a reviewer can see why. Measured before it was built: history that
        lifted the new core cost Vellmarch's episode class 0.82 to 0.46 on
        20 Oct 2026; history that hangs without lifting cost nothing and took
        the update class to 1.00. The demoted core itself is always history.

        THE SHORTS IN ORBIT get the same test (retest_orbits): a short
        orbiting the old core moves its orbit to the new one if it is at
        least as near, and is a plain short again if not. Never inherited.
        Returns (satellites moved, of which carried); the orbit counts ride
        on the store as _last_orbit_retest for the supersede's result."""
        from .collections import _retrieval_text, satellite_parents
        old_id = old["id"]
        new = self._long_row(new_id) or {}
        keys = [_retrieval_text(old.get("content") or "", (old.get("metadata") or {}).get("topic")),
                _retrieval_text(new.get("content") or "", (new.get("metadata") or {}).get("topic"))]
        sats = self.satellites_of(old_id)
        pulls: list[tuple[Optional[float], Optional[float]]] = [(None, None)] * len(sats)
        v_old = v_new = None
        try:
            vecs = self.long._embedding_function(keys + [_retrieval_text(s["content"] or "", s["metadata"].get("topic"))
                                                         for s in sats])
            v_old, v_new, v_sats = vecs[0], vecs[1], vecs[2:]
            pulls = [(_cosine_distance(v, v_old), _cosine_distance(v, v_new)) for v in v_sats]
        except Exception:  # noqa: BLE001 - no reading: everything moved is history, the safe side
            pass
        self._last_orbit_retest = (0, 0)
        if v_old is not None and v_new is not None:
            try:
                self._last_orbit_retest = self.retest_orbits(old_id, new_id, v_old, v_new)
            except Exception:  # noqa: BLE001 - the orbit is a hint; a supersede never fails on it
                pass
        else:
            try:
                self._last_orbit_retest = (0, self.release_orbits([old_id]))
            except Exception:  # noqa: BLE001
                pass
        moved = carried = 0
        for s, (d_old, d_new) in zip(sats, pulls):
            parents = [new_id if p == old_id else p for p in satellite_parents(s["metadata"])]
            parents = list(dict.fromkeys(parents))
            smeta = dict(s["metadata"])
            smeta["core_id"], smeta["also_core_ids"] = parents[0], parents[1:]
            smeta["moved_from"] = old_id
            carry = d_old is not None and d_new is not None and d_new <= d_old + 1e-9
            smeta["carry"] = carry
            if d_old is not None:
                smeta["pull_old"], smeta["pull_new"] = round(d_old, 4), round(d_new, 4)
            self.long.update(ids=[s["id"]], metadatas=[_clean_meta(smeta)])
            moved += 1
            carried += int(carry)
        meta = dict(old["metadata"])
        meta.update({"kind": "satellite", "core_id": new_id, "superseded_by": new_id,
                     "was_core": True, "carry": False, "demoted_at": time.time()})
        self.long.update(ids=[old_id], metadatas=[_clean_meta(meta)])
        return moved, carried

    def _restate_long(self, entry_id: str, new_content: str, meta: dict[str, Any]) -> None:
        """Replace a core's wording. The distilled retrieval key is re-embedded
        the way a live write embeds it; the old wording is kept in metadata."""
        prior = meta.get("restated_from")
        meta["restated_from"] = prior if prior else self._long_row(entry_id)["content"]
        meta["restated_at"] = time.time()
        self._write_long_text(entry_id, new_content, meta)

    def _earlier_wording(self, entry_id: str) -> tuple[dict[str, Any], str]:
        row = self._long_row(entry_id)
        if row is None:
            raise KeyError(entry_id)
        prior = str(row["metadata"].get("restated_from") or "").strip()
        if not prior or prior == row["content"].strip():
            raise DraftError(f"core '{entry_id}' has no earlier wording to return to")
        return row, prior

    def flag_undo_restate(self, entry_id: str, reason: str) -> dict[str, Any]:
        """Ask for a core's earlier wording back (metadata.restated_from: what
        it said before a restate replaced it - the FIRST wording, if it was
        restated more than once). A request, not the act: the hippocampus's
        tick executes it. A reason is required and is kept."""
        if not (reason or "").strip():
            raise DraftError("a reason is required to ask for a core's earlier wording back")
        row, prior = self._earlier_wording(entry_id)
        meta = dict(row["metadata"])
        meta["undo_restate_flag"] = reason.strip()
        self.long.update(ids=[entry_id], metadatas=[_clean_meta(meta)])
        return {"id": entry_id, "flagged_reason": reason.strip(), "will_read": prior, "reads_now": row["content"]}

    def flagged_restates(self) -> list[dict[str, Any]]:
        return [r for r in self.get_long_all() if r["metadata"].get("undo_restate_flag")]

    def undo_restate(self, entry_id: str) -> dict[str, Any]:
        """Execute a flagged request: the earlier wording goes back, and the
        wording it replaces, the reason and the time stay on the core
        (restate_undone, restate_undone_reason, restate_undone_at). Refused
        without a flag - there is no unflagged way to rewrite a core. The
        replaced text is usually still there as the satellite the same
        approval attached."""
        row, prior = self._earlier_wording(entry_id)
        meta = dict(row["metadata"])
        reason = str(meta.get("undo_restate_flag") or "").strip()
        if not reason:
            raise DraftError(f"core '{entry_id}' is not flagged; flag it with a reason first")
        meta["restate_undone"] = row["content"]
        meta["restate_undone_reason"] = reason
        meta["restate_undone_at"] = time.time()
        meta["undo_restate_flag"] = ""                     # done; chroma merges metadata, so cleared, not dropped
        meta["restated_from"] = prior                      # equal to the content again: nothing left to undo
        self._write_long_text(entry_id, prior, meta)
        return {"id": entry_id, "reason": reason, "restored_at": meta["restate_undone_at"]}

    def _write_long_text(self, entry_id: str, new_content: str, meta: dict[str, Any]) -> None:
        from .collections import _retrieval_text
        try:
            vec = self.long._embedding_function([_retrieval_text(new_content, meta.get("topic"))])[0]
            self.long.update(ids=[entry_id], documents=[new_content],
                             embeddings=[[float(x) for x in vec]], metadatas=[_clean_meta(meta)])
        except Exception:  # noqa: BLE001 - let chroma embed the document rather than lose the restate
            self.long.update(ids=[entry_id], documents=[new_content], metadatas=[_clean_meta(meta)])

    # -- another home for a satellite -------------------------------------------
    def _similar(self, text: str, topic: Optional[str], n: int) -> list[tuple[dict[str, Any], float]]:
        """Long-term entries nearest this text, with cosine similarity, matched
        the way recall matches: on the topic-anchored retrieval key."""
        from .collections import _retrieval_text
        if not (text or "").strip():
            return []
        return [(h, round(1.0 - float(h["distance"]), 3))
                for h in self.query("long", _retrieval_text(text, topic), n)]

    def _excerpt(self, core_id: str) -> dict[str, Any]:
        row = self._long_row(core_id)
        return {"id": core_id, "content": (row["content"][:200] if row else None), "gone": row is None}

    def nearby_satellites(self, text: str, topic: Optional[str] = None,
                          exclude_core_ids: Optional[list[str]] = None, n: int = NEARBY_N) -> list[dict[str, Any]]:
        """The existing satellites that sit closest to this text, and the cores
        each one hangs on now - the candidates for link_satellite_ids. Ones
        already under an excluded core are left out, and so is a demoted core
        (was_core): it is the history of the core that replaced it."""
        from .collections import satellite_parents
        skip = set(exclude_core_ids or [])
        out: list[dict[str, Any]] = []
        for hit, sim in self._similar(text, topic, n * 6):
            meta = hit["metadata"] or {}
            if meta.get("kind") != "satellite" or meta.get("was_core"):
                continue
            parents = satellite_parents(meta)
            if skip & set(parents):
                continue
            out.append({"id": hit["id"], "content": hit["content"], "similarity": sim,
                        "hangs_on": [self._excerpt(p) for p in parents]})
            if len(out) >= n:
                break
        return out

    def where_else(self, entry_id: str, n: int = NEARBY_N) -> dict[str, Any]:
        """Where else a long-term entry might belong. For a core: the satellites
        elsewhere that sit closest to it. For a satellite: how close it sits to
        each core it hangs on now, and the nearest cores it does not - a
        misfile reads as its own core far below a stranger."""
        from .collections import satellite_parents
        row = self._long_row(entry_id)
        if row is None:
            raise KeyError(entry_id)
        meta = row["metadata"]
        if meta.get("kind", "core") == "core":
            return {"id": entry_id, "kind": "core", "content": row["content"],
                    "nearby_satellites": self.nearby_satellites(row["content"], meta.get("topic"),
                                                                exclude_core_ids=[entry_id], n=n)}
        parents = satellite_parents(meta)
        hits = self._similar(row["content"], meta.get("topic"), max(60, n * 10))
        score = {h["id"]: sim for h, sim in hits}
        others = [{"id": h["id"], "content": h["content"][:200], "similarity": sim}
                  for h, sim in hits
                  if (h["metadata"] or {}).get("kind", "core") == "core" and h["id"] not in parents
                  and not (h["metadata"] or {}).get("superseded_by")][:n]
        # the same episode kept twice reads as a near-identical satellite: the fold candidates
        # - or as the same words outright: each satellite is embedded with its
        # core's topic, so a copy under another core can sit further off than it is
        words = (row["content"] or "").strip()
        same = [r for r in self.get_long_all() if r["id"] != entry_id and r["metadata"].get("kind") == "satellite"
                and (r["content"] or "").strip() == words]
        twins = [{"id": r["id"], "content": r["content"][:200], "similarity": 1.0, "same_words": True,
                  "hangs_on": satellite_parents(r["metadata"])} for r in same]
        seen = {t["id"] for t in twins}
        twins += [{"id": h["id"], "content": h["content"][:200], "similarity": sim,
                   "hangs_on": satellite_parents(h["metadata"] or {})}
                  for h, sim in hits
                  if h["id"] != entry_id and h["id"] not in seen and (h["metadata"] or {}).get("kind") == "satellite"
                  and sim >= TWIN_SIMILARITY]
        twins = twins[:5]
        return {"id": entry_id, "kind": "satellite", "content": row["content"],
                "hangs_on": [{**self._excerpt(p), "similarity": score.get(p)} for p in parents],
                "nearest_other_cores": others,
                **({"look_alikes": twins} if twins else {}),
                "pending_relink": _maybe_json(meta.get("relink_flag")) or None,
                "pending_fold": _maybe_json(meta.get("fold_flag")) or None}

    def _set_parents(self, row: dict[str, Any], parents: list[str], change: dict[str, Any]) -> None:
        meta = dict(row["metadata"])
        meta["core_id"], meta["also_core_ids"] = parents[0], parents[1:]
        log = _maybe_json(meta.get("relinks")) or []
        meta["relinks"] = [*(log if isinstance(log, list) else []), {**change, "at": time.time()}]
        self.long.update(ids=[row["id"]], metadatas=[_clean_meta(meta)])

    def _link_satellite(self, sat_id: str, core_id: str, reason: str) -> bool:
        """Hang a satellite under one more core; the core gains it as evidence.
        False when there is nothing to do (it is gone, or already there)."""
        from .collections import satellite_parents
        row, core = self._long_row(sat_id), self._long_row(core_id)
        if row is None or core is None or core["metadata"].get("kind", "core") != "core":
            return False
        parents = satellite_parents(row["metadata"])
        if core_id in parents:
            return False
        self._set_parents(row, [*parents, core_id], {"link": core_id, "reason": reason})
        self._grow_core(core_id, 1)
        return True

    def _unlink_satellite(self, sat_id: str, core_id: str, reason: str) -> bool:
        """Take a satellite off one of its cores; that core's evidence gives it
        back. Never its last: a satellite always hangs somewhere."""
        from .collections import satellite_parents
        row = self._long_row(sat_id)
        if row is None:
            return False
        parents = satellite_parents(row["metadata"])
        if core_id not in parents:
            return False
        left = [p for p in parents if p != core_id]
        if not left:
            raise DraftError(f"'{sat_id}' hangs only on '{core_id}'; link it to its other core first")
        self._set_parents(row, left, {"unlink": core_id, "reason": reason})
        core = self._long_row(core_id)
        if core is not None:
            cmeta = dict(core["metadata"])
            cmeta["evidence_count"] = max(1, int(cmeta.get("evidence_count", 1) or 1) - 1)
            self.long.update(ids=[core_id], metadatas=[_clean_meta(cmeta)])
        return True

    def flag_relink(self, sat_id: str, *, link: Optional[list[str]] = None, unlink: Optional[list[str]] = None,
                    reason: str) -> dict[str, Any]:
        """Ask for a satellite to hang on another core, or come off one. A
        request, not the act: the tick executes it, the way it executes a
        forget or an undo-restate. Requests on one satellite add up until the
        tick, so a move is a link and an unlink; what they would leave is
        checked now, and a satellite must keep at least one core."""
        from .collections import satellite_parents
        if not (reason or "").strip():
            raise DraftError("a reason is required to move a satellite")
        row = self._long_row(sat_id)
        if row is None:
            raise KeyError(sat_id)
        meta = row["metadata"]
        if meta.get("kind", "core") != "satellite":
            raise DraftError(f"'{sat_id}' is a core, not a satellite")
        parents = satellite_parents(meta)
        flag = _maybe_json(meta.get("relink_flag")) or {}
        flag = flag if isinstance(flag, dict) else {}
        adds = list(dict.fromkeys([*(flag.get("link") or []), *(link or [])]))
        drops = list(dict.fromkeys([*(flag.get("unlink") or []), *(unlink or [])]))
        if set(adds) & set(drops):
            raise DraftError(f"'{sat_id}': the same core is asked to be linked and unlinked")
        for cid in link or []:
            target = self._long_row(cid)
            if target is None:
                raise DraftError(f"no long-term entry '{cid}' to link to")
            if target["metadata"].get("kind", "core") != "core":
                raise DraftError(f"'{cid}' is a satellite, not a core")
        if any(c in parents for c in link or []):
            raise DraftError(f"'{sat_id}' already hangs on {', '.join(c for c in link or [] if c in parents)}")
        if any(c not in parents for c in unlink or []):
            raise DraftError(f"'{sat_id}' does not hang on {', '.join(c for c in unlink or [] if c not in parents)}")
        after = [p for p in [*parents, *adds] if p not in drops]
        if not after:
            raise DraftError(f"'{sat_id}' would hang on no core; link it to its other core first")
        reasons = [*(flag.get("reasons") or []), reason.strip()]
        new_meta = dict(meta)
        new_meta["relink_flag"] = {"link": adds, "unlink": drops, "reasons": reasons}
        self.long.update(ids=[sat_id], metadatas=[_clean_meta(new_meta)])
        return {"id": sat_id, "hangs_on_now": parents, "will_hang_on": list(dict.fromkeys(after)),
                "flagged_reason": reason.strip()}

    def flagged_relinks(self) -> list[dict[str, Any]]:
        return [r for r in self.get_long_all() if _maybe_json(r["metadata"].get("relink_flag"))]

    def relink(self, sat_id: str) -> dict[str, Any]:
        """Execute a flagged request: the links first, then the unlinks, each
        logged on the satellite with its reason. A core purged meanwhile is
        passed by. Refused without a flag."""
        row = self._long_row(sat_id)
        if row is None:
            raise KeyError(sat_id)
        flag = _maybe_json(row["metadata"].get("relink_flag"))
        if not isinstance(flag, dict) or not flag:
            raise DraftError(f"'{sat_id}' is not flagged; flag it with a reason first")
        why = "; ".join(flag.get("reasons") or [])
        linked = [c for c in flag.get("link") or [] if self._link_satellite(sat_id, c, why)]
        unlinked, kept = [], []
        for c in flag.get("unlink") or []:
            try:
                if self._unlink_satellite(sat_id, c, why):
                    unlinked.append(c)
            except DraftError:
                kept.append(c)          # its new home was purged meanwhile: it stays where it was
        row = self._long_row(sat_id)
        meta = dict(row["metadata"])
        meta["relink_flag"] = ""                           # done; chroma merges metadata, so cleared, not dropped
        self.long.update(ids=[sat_id], metadatas=[_clean_meta(meta)])
        return {"id": sat_id, "linked": linked, "unlinked": unlinked, "reason": why,
                **({"kept_on": kept} if kept else {})}

    # -- two satellites that are one episode -----------------------------------
    # The 22 Oct survey found the same episode kept twice - identical words
    # under two cores, or twice under one - and relinking cannot fix that: both
    # copies count as evidence, and both answer every search. A fold makes them
    # one, through the same gate as a relink (23 Oct 2026).
    def _fold_pair(self, dup_id: str, into_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        dup, into = self._long_row(dup_id), self._long_row(into_id)
        if dup is None:
            raise KeyError(dup_id)
        if into is None:
            raise DraftError(f"no long-term entry '{into_id}' to fold into")
        if dup_id == into_id:
            raise DraftError("a satellite cannot fold into itself")
        for row in (dup, into):
            if row["metadata"].get("kind", "core") != "satellite":
                raise DraftError(f"'{row['id']}' is a core, not a satellite; a fold is of two satellites")
        if dup["metadata"].get("was_core"):
            raise DraftError(f"'{dup_id}' is a core's earlier wording (was_core), kept as history; "
                             "fold the other one into it instead")
        return dup, into

    def flag_fold(self, dup_id: str, into_id: str, reason: str) -> dict[str, Any]:
        """Ask for a satellite to fold into another that holds the same
        episode. A request, not the act: the tick executes it. Checked now:
        both are satellites, the one that goes is not a core's earlier wording,
        and neither is already flagged to fold away."""
        from .collections import satellite_parents
        if not (reason or "").strip():
            raise DraftError("a reason is required to fold a satellite")
        dup, into = self._fold_pair(dup_id, into_id)
        if _maybe_json(into["metadata"].get("fold_flag")):
            raise DraftError(f"'{into_id}' is itself flagged to fold away; fold into what it folds into")
        if _maybe_json(dup["metadata"].get("fold_flag")):
            raise DraftError(f"'{dup_id}' is already flagged to fold")
        meta = dict(dup["metadata"])
        meta["fold_flag"] = {"into": into_id, "reason": reason.strip()}
        self.long.update(ids=[dup_id], metadatas=[_clean_meta(meta)])
        after = list(dict.fromkeys([*satellite_parents(into["metadata"]), *satellite_parents(dup["metadata"])]))
        same = (dup["content"] or "").strip() == (into["content"] or "").strip()
        return {"id": dup_id, "into": into_id, "will_hang_on": after, "same_words": same,
                "flagged_reason": reason.strip(),
                **({} if same else {"note": "the words differ; the folded one's are kept in the survivor's folds"})}

    def flagged_folds(self) -> list[dict[str, Any]]:
        return [r for r in self.get_long_all() if _maybe_json(r["metadata"].get("fold_flag"))]

    def fold(self, dup_id: str) -> dict[str, Any]:
        """Execute a flagged fold. The survivor hangs on every core either
        hung on; a core both stood under gives back the evidence it counted
        twice; the folded one's pictures come along, and its words, date and
        the reason stay in the survivor's folds. Then it goes. A survivor
        purged before the tick leaves it where it was."""
        from .collections import satellite_parents
        row = self._long_row(dup_id)
        if row is None:
            raise KeyError(dup_id)
        flag = _maybe_json(row["metadata"].get("fold_flag"))
        if not isinstance(flag, dict) or not flag.get("into"):
            raise DraftError(f"'{dup_id}' is not flagged; flag it with a reason first")
        into_id, why = flag["into"], str(flag.get("reason") or "")
        try:
            dup, into = self._fold_pair(dup_id, into_id)
        except DraftError as e:
            meta = dict(row["metadata"])
            meta["fold_flag"] = ""                          # cleared, so it does not come back every tick
            self.long.update(ids=[dup_id], metadatas=[_clean_meta(meta)])
            return {"id": dup_id, "into": into_id, "folded": False, "kept": str(e)}
        mine, theirs = satellite_parents(into["metadata"]), satellite_parents(dup["metadata"])
        for cid in [c for c in theirs if c in mine]:       # counted twice: once is the truth
            core = self._long_row(cid)
            if core is not None:
                cmeta = dict(core["metadata"])
                cmeta["evidence_count"] = max(1, int(cmeta.get("evidence_count", 1) or 1) - 1)
                self.long.update(ids=[cid], metadatas=[_clean_meta(cmeta)])
        parents = list(dict.fromkeys([*mine, *theirs]))
        meta = dict(into["metadata"])
        meta["core_id"], meta["also_core_ids"] = parents[0], parents[1:]
        pics = self.merge_eidetic(self.eidetic_in(meta), self.eidetic_in(dup["metadata"]))
        if pics:
            meta["eidetic"] = pics
        same = (dup["content"] or "").strip() == (into["content"] or "").strip()
        log = _maybe_json(meta.get("folds")) or []
        meta["folds"] = [*(log if isinstance(log, list) else []),
                         {"from": dup_id, "reason": why, "at": time.time(),
                          "created_at": dup["metadata"].get("created_at"),
                          "hung_on": theirs, **({} if same else {"content": dup["content"]})}]
        self.long.update(ids=[into_id], metadatas=[_clean_meta(meta)])
        self.long.delete(ids=[dup_id])
        self.hits.merge(dup_id, into_id)              # the recall counts add up on the one kept
        return {"id": dup_id, "into": into_id, "folded": True, "hangs_on": parents, "reason": why}

    # -- the map -----------------------------------------------------------------
    def map_view(self) -> dict[str, Any]:
        """All of long-term as a constellation, for the Halls' Map (23 Oct
        2026, the user: "heres the cores, heres the sats, and heres how they all
        hook to eachother"). Read-only. Every entry is placed by what it
        means: its stored embedding, cut to three dimensions by PCA, so
        memories that are about the same thing sit near each other whatever
        they hang on. The links are the structure: a satellite to its first
        core (home), to every other core it supports (bridge), and a core's
        earlier wording to the core that replaced it (history)."""
        import numpy as np
        from .collections import _retrieval_text, satellite_parents
        try:
            got = self.long.get(include=["documents", "metadatas", "embeddings"])
            embs = got.get("embeddings")
        except Exception:  # noqa: BLE001 - the index is not on disk yet (see _query_brute)
            got = self.long.get(include=["documents", "metadatas"])
            embs = None
        ids = list(got.get("ids") or [])
        if not ids:
            return {"nodes": [], "links": [], "counts": {"cores": 0, "satellites": 0, "bridges": 0}}
        docs, metas = got.get("documents") or [], got.get("metadatas") or []
        if embs is None or len(embs) != len(ids):
            # Unreadable for a moment after a write: place every entry by the key
            # every write embeds, so the map answers instead of a 500.
            embs = self.long._embedding_function([_retrieval_text(d or "", (m or {}).get("topic"))
                                                  for d, m in zip(docs, metas)])
        x = np.asarray(embs, dtype=float)
        x = x - x.mean(axis=0)
        if len(ids) >= 3:
            _, _, vt = np.linalg.svd(x, full_matrices=False)
            pos = x @ vt[:3].T
        else:
            pos = np.zeros((len(ids), 3))
        pos = pos / (np.abs(pos).max() or 1.0) * 400.0     # the scene's units: a sphere about 800 across
        present = set(ids)
        nodes, links = [], []
        for i, eid in enumerate(ids):
            m = metas[i] or {}
            kind = m.get("kind", "core")
            node = {"id": eid, "kind": kind, "text": docs[i] or "", "topic": m.get("topic"),
                    "created_at": m.get("created_at"), "evidence": int(m.get("evidence_count", 1) or 1),
                    "pos": [round(float(v), 2) for v in pos[i]]}
            if m.get("was_core"):
                node["was_core"] = True
            if m.get("preserved_verbatim"):
                node["verbatim"] = True
            if m.get("superseded_by"):
                node["superseded_by"] = m.get("superseded_by")
            if self.eidetic_in(m):
                node["pictures"] = len(self.eidetic_in(m))
            if kind == "satellite":
                parents = [p for p in satellite_parents(m) if p in present]
                node["cores"] = parents
                for j, p in enumerate(parents):
                    links.append({"source": eid, "target": p,
                                  "kind": "history" if m.get("was_core") and j == 0 else ("home" if j == 0 else "bridge")})
            nodes.append(node)
        counts = {"cores": sum(1 for n in nodes if n["kind"] == "core"),
                  "satellites": sum(1 for n in nodes if n["kind"] == "satellite"),
                  "bridges": sum(1 for lk in links if lk["kind"] == "bridge")}
        return {"nodes": nodes, "links": links, "counts": counts}

    # -- the surroundings -------------------------------------------------------
    def satellites_of(self, core_id: str) -> list[dict[str, Any]]:
        """Everything that hangs under a core, its shared satellites included."""
        from .collections import satellite_parents
        rows = _zip_get(self.long.get(include=["documents", "metadatas"]), None)
        sats = [r for r in rows if core_id in satellite_parents(r["metadata"])]
        sats.sort(key=lambda r: r["metadata"].get("created_at", 0))
        return sats
