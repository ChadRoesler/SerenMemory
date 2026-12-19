"""
seren_memory.collections
════════════════════════════════════════════════════════════════════════

The chroma abstraction. Wraps a single PersistentClient and exposes the
three tiers (+ briefs + pruned) as named collections. All the "talk to
chroma" logic lives here so routes and the consolidator never touch the
raw client.

WHY ONE CLIENT, MANY COLLECTIONS:
    Chroma's PersistentClient holds one on-disk store. Collections are
    cheap logical partitions inside it. Three collections = three tiers,
    one store, one client, one process. This is the whole reason
    SerenMemory bundles its own chroma instead of shelling out: direct
    in-process access, no subprocess dance, no sqlite shim gymnastics.

METADATA FLATTENING:
    Chroma metadata values must be str/int/float/bool - no nested dicts or
    lists. Our Pydantic models have an `extra: dict` and some have list
    fields. We flatten on write (prefix nested keys, JSON-encode lists) and
    unflatten on read. The flattening rules live here so they're consistent.

METADATA REMOVAL:
    chroma's update() and upsert() both MERGE metadata (checked against
    1.5.9): a key you leave out survives, and None is rejected, so no key
    could ever be removed through this store. _replace_metadata does the
    only thing that works - delete + re-add with the stored vector - and the
    update_* seams treat a None value as "remove this key".

DISTANCE SPACE:
    Every collection is created on cosine (rebuild.COLLECTION_METADATA). A
    collection created before 2026-09-23 got chroma's L2 default while the
    brute-force fallback below scored cosine; the same entry scored ~2x
    differently depending on whether the HNSW segment had flushed. On boot a
    non-cosine collection is rebuilt onto cosine with its vectors copied.
"""
from __future__ import annotations

import inspect
import json
import logging
import math
import time
from typing import Any, Optional
from pathlib import Path

import chromadb
from chromadb.config import Settings

from .config import MemoryConfig

_log = logging.getLogger("seren_memory.store")
from .draft import DraftMixin
from .tag_names import same_tag
from .words import Kept, Watched, WordLane
from .models.schemas import (
    DraftStatus,
    OpStatus,
    LongTermEntry,
    NearTermEntry,
    ShortTermEntry,
    DailyBrief,
    Source,
)

# Chroma metadata can't hold None. We drop None-valued keys on write and
# treat their absence as None on read. This sentinel marks "this key was
# explicitly empty string" vs "this key was absent" if we ever need the
# distinction (we mostly don't).
def _clean_meta(d: dict[str, Any]) -> dict[str, Any]:
    """Flatten + sanitize a metadata dict for chroma.

    - Drops None values (chroma rejects them)
    - JSON-encodes list/dict values (chroma only takes scalars)
    - Leaves str/int/float/bool as-is
    """
    out: dict[str, Any] = {}
    for k, v in d.items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            out[k] = v
        elif isinstance(v, (list, dict)):
            out[k] = json.dumps(v)
        else:
            out[k] = str(v)
    return out


def odds_in(meta: Optional[dict[str, Any]]) -> list[dict[str, Any]]:
    """The facts a core is marked as at odds with (metadata.at_odds), as a
    list of marks; empty when there are none. Read from a row as chroma keeps
    it (a JSON string) or as _zip_get hands it back (already a list)."""
    got = (meta or {}).get("at_odds")
    if isinstance(got, str) and got.strip():
        try:
            got = json.loads(got)
        except ValueError:
            return []
    return [m for m in got if isinstance(m, dict)] if isinstance(got, list) else []


def _maybe_json(v: Any) -> Any:
    """Reverse of the list/dict encoding in _clean_meta. If a string looks
    like JSON, decode it; otherwise return as-is. Best-effort - a plain
    string that happens to start with [ or { is rare in our data."""
    if isinstance(v, str) and v[:1] in ("[", "{"):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def satellite_parents(meta: dict[str, Any]) -> list[str]:
    """Every core a satellite hangs under: its first home (core_id), then the
    other cores it also supports (also_core_ids). Empty for a core."""
    out: list[str] = []
    if meta.get("core_id"):
        out.append(str(meta["core_id"]))
    also = _maybe_json(meta.get("also_core_ids"))
    if isinstance(also, list):
        out += [str(c) for c in also if c and str(c) not in out]
    return out


def _split_topics(topic: Optional[str]) -> list[str]:
    """Split a comma-joined topic string into normalized lowercase tags.
    Topics are stored as ONE comma-joined metadata string ("a, b, c" - the
    `remember` tool takes comma-separated tags); this turns that back into the
    individual tags an exact match works on. Used by query_by_topic - the
    read-side use of the same tags the consolidator clusters on."""
    if not topic:
        return []
    return [t.strip().lower() for t in topic.split(",") if t.strip()]


# How many chars of a memory's content feed its RETRIEVAL KEY (the thing we
# embed, NOT the content we return). A long blob embeds to a muddy centroid
# vector that out-cosines sharp one-line facts on fact-queries; a topic-anchored
# head embeds sharp. Tune with brain_eval.py (BrainEval/) once the cluster's
# back — same "let the bytes pick the value" loop we used for fusion weights.
# <=0 disables (embed full content; legacy behavior). See BrainEval/distill-short-term.md.
_RETRIEVAL_KEY_MAX_CHARS = 512


def _retrieval_text(content: str, topic: Optional[str],
                    cap: int = _RETRIEVAL_KEY_MAX_CHARS) -> str:
    """The string we EMBED for a memory — deliberately NOT the content we
    return. documents=[full content] still holds the whole memory; only the
    MATCH key is distilled. Topic-prefixed so the vector anchors to what the
    memory is *about*, not just its opening words."""
    body = content if cap <= 0 else content[:cap]
    return f"{topic}. {body}" if topic else body


class MemoryStore(DraftMixin):
    """Owns the chroma client and the tier collections. The draft
    (submit / review / apply) is mixed in from seren_memory.draft.
    `eidetic` is the blob store the pictures kept with entries live in
    (seren_sinew.blobs.BlobStore); None = this store keeps none."""

    def __init__(self, config: MemoryConfig, embedding_function: Any = None,
                 _allow_reset: bool = False, eidetic: Any = None):
        self._config = config
        self.eidetic = eidetic
        persist = str(config.resolved_persist_dir())

        # anonymized_telemetry=False: we're a local homelab tool, no phoning
        # home. allow_reset is False in production; tests pass True so the
        # client can be torn down cleanly without leaving SQLite handles open.
        self._allow_reset = _allow_reset
        self._client = chromadb.PersistentClient(
            path=persist,
            settings=Settings(anonymized_telemetry=False,
                              allow_reset=_allow_reset),
        )

        s = config.storage
        # Embedding function resolution:
        #   - explicit embedding_function arg wins (tests, custom embedders)
        #   - else the configured storage.embedding_model (resolved to a
        #     SentenceTransformer EF); None/"" -> chroma's default all-MiniLM.
        # We pass it to every collection so they share one embedding space -
        # critical for the unified /search to compare across tiers meaningfully.
        # NOTE: changing embedding_model on a store that already has data
        # silently corrupts recall (incompatible vector spaces). The startup
        # guard in __main__/app (check_store_state) catches that BEFORE we get
        # here; by the time MemoryStore is built, the model is either fresh,
        # matching, or post-migration - always consistent with the data.
        from .embedder import resolve_embedding_function, read_stamp, write_stamp
        ef_kwargs = {}
        if embedding_function is not None:
            ef_kwargs["embedding_function"] = embedding_function
        else:
            resolved_ef = resolve_embedding_function(s.embedding_model)
            if resolved_ef is not None:
                ef_kwargs["embedding_function"] = resolved_ef

        # A rebuild (migration or the cosine fix) a crash interrupted is
        # finished or discarded FIRST - get_or_create below would otherwise
        # stand an empty original beside a complete copy. See rebuild.py.
        from .rebuild import reconcile, space_of, rebuild_collection, COLLECTION_METADATA
        reconcile(self._client)

        def _open(name: str) -> Any:
            col = self._client.get_or_create_collection(
                name, metadata=dict(COLLECTION_METADATA), **ef_kwargs)
            if space_of(col) != "cosine":
                # Created before the space was pinned: same vectors, new
                # index. Copy, never re-embed - the model has not changed.
                rebuild_collection(self._client, name,
                                   ef=ef_kwargs.get("embedding_function"), reembed=False)
                col = self._client.get_or_create_collection(
                    name, metadata=dict(COLLECTION_METADATA), **ef_kwargs)
            return col

        # get_or_create so first boot just works. Each tier is handed out
        # behind Watched (seren_memory.words): every call goes straight to the
        # collection, and one that writes marks that tier's words stale, so the
        # word lane reads them again the next time it is asked. Nothing is read
        # until a search asks for words, which none does while the lane is off.
        self.words = WordLane(self._tier_rows)
        # Each tier's TAGS are kept the same way, for the lookup by topic
        # (query_by_topic), which read every row of every tier on each call
        # until 3 Dec 2026 and is asked about three times per federated search.
        self.tags = Kept(self._tier_tags)
        # And what hangs on what (each core's satellites, each satellite's cores),
        # which every search that returned a core read the whole long tier to
        # work out, documents and all, until 8 Dec 2026.
        self.shape = Kept(self._tier_shape)
        self._asked: dict[str, list[float]] = {}        # a question -> its vector, the last few asked
        self._asked_by: Any = None                      # the embedder those vectors came from
        self.short = Watched(_open(s.short_collection), lambda: self._written("short"))
        self.near = Watched(_open(s.near_collection), lambda: self._written("near"))
        self.long = Watched(_open(s.long_collection), lambda: self._written("long"))
        self.briefs = _open(s.brief_collection)
        # Pruned safety net - aged-out short-term entries land here for a
        # configurable window before true deletion. Insurance against a
        # bad consolidation heuristic.
        self.pruned = _open("seren_pruned")
        # The retired in-process consolidator's queue. Never opened for
        # writing and never created; kept reachable only so a PURGE can still
        # scrub a leaked secret out of an old draft. Its run log
        # (seren_consolidator_runs) is left on disk untouched.
        # chromadb < 0.6 lists Collection objects, later versions list names
        existing = {getattr(c, "name", c) for c in self._client.list_collections()}
        self.legacy_drafts = (self._client.get_collection(s.draft_collection, **ef_kwargs)
                              if s.draft_collection in existing else None)
        # Drafts - what the hippocampus proposes, reviewed per operation.
        # Named seren_dockets until 25 Sept 2026: rename it in place, once.
        if "seren_dockets" in existing and "seren_drafts" not in existing:
            self._client.get_collection("seren_dockets", **ef_kwargs).modify(name="seren_drafts")
        self.drafts = _open("seren_drafts")
        # the recall ledger for satellites (seren_memory.hits): how often each one was the
        # episode that brought its core into a packet. In the persist dir, so a snapshot carries it.
        from pathlib import Path as _Path
        from .hits import HitLedger
        self.hits = HitLedger(_Path(persist) / "satellite_hits.json")

        # Stamp which embedder built this store (sidecar JSON in the persist
        # dir), so the next startup's guard can detect an embedder change. Only
        # write when we're NOT using a test-injected EF (those are ephemeral
        # and shouldn't claim the store was built with the configured model).
        # Idempotent: re-stamping with the same value each boot is harmless.
        if embedding_function is None:
            write_stamp(Path(persist), s.embedding_model)

    def close(self) -> None:
        """Release the ChromaDB client and all collection references. In tests
        (allow_reset=True) also resets the database so SQLite WAL files are
        fully flushed before the temp directory is removed. Safe to call more
        than once.
        """
        try:
            if self._allow_reset:
                self._client.reset()
        except Exception:  # noqa: BLE001
            pass
        # Drop collection refs so GC can collect the underlying objects.
        for attr in ("short", "near", "long", "briefs", "pruned", "runs", "drafts", "drafts"):
            try:
                delattr(self, attr)
            except AttributeError:
                pass

    # ------------------------------------------------------------------
    #  ShortTerm
    # ------------------------------------------------------------------
    def add_short(self, entry: ShortTermEntry) -> ShortTermEntry:
        meta = _clean_meta({
            "topic": entry.topic,
            "source": entry.source.value,
            "ts": entry.ts,
            "pinned": entry.pinned,
            **entry.extra,
        })
        # Embed a DISTILLED key, not the full blob (see _retrieval_text): the
        # full content still rides in documents[] so recall returns the whole
        # memory — only the MATCH vector is sharpened. If precompute fails for
        # any reason, degrade gracefully to chroma embedding the full content
        # (legacy behavior) so a hiccup never loses the write.
        try:
            key = _retrieval_text(entry.content, entry.topic)
            vec = self.short._embedding_function([key])[0]
            orbit = self._orbit_for(key, vec)
            if orbit:
                meta = _clean_meta({**meta, "orbit": [c for c, _ in orbit],
                                    "orbit_distances": {c: d for c, d in orbit}})
            self.short.add(documents=[entry.content], embeddings=[vec],
                           metadatas=[meta], ids=[entry.id])
        except Exception:  # noqa: BLE001 - a precompute hiccup must not lose the write
            self.short.add(documents=[entry.content], metadatas=[meta], ids=[entry.id])
        return entry

    # ------------------------------------------------------------------
    #  Low core orbit (config.OrbitConfig). A short written close to a core
    #  is marked as orbiting it: a hint the store keeps on the short's
    #  metadata (orbit: [core ids], orbit_distances: {core id: distance}),
    #  resolved against the cores at read time (a core gone or superseded
    #  since is skipped), re-tested on a supersede and released on a forget.
    # ------------------------------------------------------------------
    @staticmethod
    def orbit_of(meta: dict[str, Any]) -> list[tuple[str, Optional[float]]]:
        """The cores a short orbits, nearest first, with the distance each was
        marked at (None for an orbit written without one)."""
        ids = _maybe_json(meta.get("orbit")) if meta else None
        if not isinstance(ids, list):
            return []
        dists = _maybe_json(meta.get("orbit_distances"))
        dists = dists if isinstance(dists, dict) else {}
        out = []
        for c in ids:
            if not c:
                continue
            d = dists.get(str(c))
            out.append((str(c), float(d) if isinstance(d, (int, float)) else None))
        out.sort(key=lambda t: (t[1] is None, t[1] if t[1] is not None else 0.0))
        return out

    def _orbit_for(self, key: str, vec: Any) -> list[tuple[str, float]]:
        """The live cores within orbit.max_distance of a retrieval key,
        nearest first, at most orbit.max_cores. Never raises: a short is
        written whether or not the cores could be read."""
        cfg = getattr(self._config, "orbit", None)
        if cfg is None or not cfg.enabled or cfg.max_cores <= 0:
            return []
        try:
            if self.long.count() == 0:
                return []
            want = min(max(cfg.max_cores * 4, 8), self.long.count())
            try:
                res = self.long.query(query_embeddings=[[float(x) for x in vec]], n_results=want,
                                      include=["metadatas", "distances"])
                rows = [(i, m or {}, float(d)) for i, m, d in zip(res["ids"][0], res["metadatas"][0], res["distances"][0])]
            except Exception:  # noqa: BLE001 - the index not on disk yet: the brute path answers
                rows = [(h["id"], h["metadata"], h["distance"]) for h in self._query_brute(self.long, key, want)]
        except Exception:  # noqa: BLE001
            return []
        out: list[tuple[str, float]] = []
        for cid, meta, dist in rows:
            if meta.get("kind", "core") != "core" or meta.get("superseded_by"):
                continue
            if dist > cfg.max_distance:
                continue
            out.append((cid, round(dist, 4)))
        out.sort(key=lambda t: t[1])
        return out[: cfg.max_cores]

    def reorbit_shorts(self) -> dict[str, int]:
        """Mark every short-term's orbit again from the cores as they are now.
        For a store that predates orbits (every short written before 30 Oct
        2026), a seeded store whose shorts landed before its cores, or a
        changed threshold. Returns {shorts, orbiting}."""
        rows = self.get_short_all()
        orbiting = 0
        for r in rows:
            meta = r.get("metadata") or {}
            try:
                key = _retrieval_text(r.get("content") or "", meta.get("topic"))
                vec = self.short._embedding_function([key])[0]
                orbit = self._orbit_for(key, vec)
            except Exception:  # noqa: BLE001
                orbit = []
            self._set_orbit(r["id"], orbit)
            orbiting += int(bool(orbit))
        return {"shorts": len(rows), "orbiting": orbiting}

    def shorts_orbiting(self, core_id: str) -> list[dict[str, Any]]:
        """The short-terms that orbit a core."""
        return [r for r in self.get_short_all()
                if core_id in [c for c, _ in self.orbit_of(r["metadata"])]]

    def _set_orbit(self, short_id: str, orbit: list[tuple[str, Optional[float]]]) -> bool:
        if not orbit:
            return self.update_short_metadata(short_id, {"orbit": None, "orbit_distances": None})
        return self.update_short_metadata(short_id, {
            "orbit": [c for c, _ in orbit],
            "orbit_distances": {c: d for c, d in orbit if d is not None} or None})

    def release_orbits(self, core_ids: list[str]) -> int:
        """Take these cores out of every short's orbit (a forget: the short
        is released, not forgotten). Returns how many shorts changed."""
        gone = set(core_ids)
        n = 0
        for r in self.get_short_all():
            orbit = self.orbit_of(r["metadata"])
            kept = [(c, d) for c, d in orbit if c not in gone]
            if len(kept) != len(orbit):
                self._set_orbit(r["id"], kept)
                n += 1
        return n

    def retest_orbits(self, old_id: str, new_id: str, v_old: Any, v_new: Any) -> tuple[int, int]:
        """The pull, applied to shorts (the lifecycle drawing, 30 Oct 2026): when a
        core is superseded, each short orbiting it is tested against the
        replacing core. At least as near to the new core as it was to the
        old: the orbit moves to the new core. Farther: the orbit breaks, and
        the short is a plain short again (it is not history, it is working
        memory that was about the old state). An orbit is never inherited.
        Returns (moved, released)."""
        from .draft import _cosine_distance
        moved = released = 0
        for r in self.shorts_orbiting(old_id):
            orbit = self.orbit_of(r["metadata"])
            rest = [(c, d) for c, d in orbit if c not in (old_id, new_id)]
            d_old = d_new = None
            try:
                v = self.short._embedding_function([_retrieval_text(r["content"] or "", r["metadata"].get("topic"))])[0]
                d_old, d_new = _cosine_distance(v, v_old), _cosine_distance(v, v_new)
            except Exception:  # noqa: BLE001 - no reading: the orbit breaks, the safe side
                pass
            if d_old is not None and d_new is not None and d_new <= d_old + 1e-9:
                rest.append((new_id, round(d_new, 4)))
                moved += 1
            else:
                released += 1
            self._set_orbit(r["id"], rest)
        return moved, released

    def get_short_all(self, limit: Optional[int] = None) -> list[dict[str, Any]]:
        """All short-term entries as dicts. Used by the consolidator. No
        similarity search - just yank everything (cheap; chroma.get with no
        query is a disk read, not a vector op)."""
        res = self.short.get(include=["documents", "metadatas"])
        return _zip_get(res, limit)

    def delete_short(self, ids: list[str]) -> None:
        if ids:
            self.short.delete(ids=ids)
            self.sweep_eidetic()

    # ------------------------------------------------------------------
    #  Eidetic - pictures kept with entries (seren_sinew.blobs). The rows
    #  ride in metadata under "eidetic" (a JSON list: chroma's one way to
    #  hold a list); the bytes sit in the eidetic folder under their hash (an eidetic memory is one you can still see).
    #  Whatever an entry becomes - promoted, drafted into a core, archived
    #  to pruned - carries them (see promote_short_to_long, draft.py), and
    #  the bytes go when no entry in any tier names them (sweep_eidetic).
    # ------------------------------------------------------------------
    @staticmethod
    def eidetic_in(meta: dict[str, Any]) -> list[dict[str, Any]]:
        """The eidetic picture rows on an entry's metadata (decoded or not)."""
        rows = _maybe_json(meta.get("eidetic")) if meta else None
        return [r for r in rows if isinstance(r, dict) and r.get("digest")] if isinstance(rows, list) else []

    @staticmethod
    def merge_eidetic(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The union, by digest, first seen first."""
        seen: dict[str, dict[str, Any]] = {}
        for rows in lists:
            for r in rows or []:
                if isinstance(r, dict) and r.get("digest") and r["digest"] not in seen:
                    seen[r["digest"]] = r
        return list(seen.values())

    def _tier_col(self, tier: str) -> Any:
        return {"short": self.short, "near": self.near, "long": self.long, "pruned": self.pruned}[tier]

    def keep_with(self, entry_id: str, src: Any, caption: Optional[str] = None,
                  source: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Keep a picture with an entry in short, near or long: the bytes
        into the blob store, the row onto the entry. None when no recall
        tier holds that id (a pruned entry is on its way out: not here).
        Raises what the blob store raises (BlobTooLarge, BlobStoreFull) and
        ValueError for bytes that are not something Memory keeps - before
        anything is written."""
        if self.eidetic is None:
            raise ValueError("this store keeps no pictures (eidetic.enabled is off)")
        from seren_sinew.blobs import file_name, head_of, kind_kept
        row = self.get_by_id(entry_id)
        if row is None or row["tier"] == "pruned":
            return None
        mime = kind_kept(head_of(src))
        if mime is None:
            raise ValueError("not a picture, clip, sound or PDF by its first bytes - words are the memory itself, "
                             "and nothing here trusts a filename")
        blob = self.eidetic.put(src)
        k = {"digest": blob.digest, "bytes": blob.bytes, "mime": mime, "caption": (caption or "").strip() or None,
             "source": (source or "").strip() or None, "kept_at": time.time(),
             "file": file_name("eidetic", blob.digest, mime)}
        k = {kk: v for kk, v in k.items() if v is not None}
        rows = [r for r in self.eidetic_in(row["metadata"]) if r.get("digest") != blob.digest] + [k]
        self._apply_metadata_updates(self._tier_col(row["tier"]), entry_id, {"eidetic": rows})
        return k

    def drop_from(self, entry_id: str, digest: str) -> bool:
        """Take one picture off an entry. The bytes go too when no entry in
        any tier names them. True when the row was there."""
        row = self.get_by_id(entry_id)
        if row is None:
            return False
        rows = self.eidetic_in(row["metadata"])
        kept = [r for r in rows if r.get("digest") != digest]
        if len(kept) == len(rows):
            return False
        self._apply_metadata_updates(self._tier_col(row["tier"]), entry_id,
                                     {"eidetic": kept if kept else None})
        self.sweep_eidetic()
        return True

    def open_eidetic(self, entry_id: str, digest: str):
        """(row, open file) for a picture an entry keeps, or None. The bytes
        are only ever handed out through an entry that keeps them."""
        if self.eidetic is None:
            return None
        row = self.get_by_id(entry_id)
        if row is None:
            return None
        k = next((r for r in self.eidetic_in(row["metadata"]) if r.get("digest") == digest), None)
        if k is None or not self.eidetic.has(digest):
            return None
        return k, self.eidetic.open(digest)

    def referenced_digests(self) -> set[str]:
        """Every digest an entry in any tier names (pruned included: an
        archived short keeps its pictures until it is swept)."""
        out: set[str] = set()
        for col in (self.short, self.near, self.long, self.pruned):
            for r in _zip_get(col.get(include=["metadatas"]), None):
                out.update(k["digest"] for k in self.eidetic_in(r["metadata"]))
        return out

    def sweep_eidetic(self, grace: float = 3600.0) -> list[str]:
        """Remove the bytes no entry names any more (after a grace period, so
        a picture whose row is on its way is not swept from under it)."""
        if self.eidetic is None:
            return []
        return self.eidetic.sweep(self.referenced_digests(), grace=grace)

    def eidetic_totals(self) -> dict[str, int]:
        """How many rows name a picture, across the recall tiers, and how
        much disk the folder takes. Content-blind."""
        n = 0
        for col in (self.short, self.near, self.long):
            for r in _zip_get(col.get(include=["metadatas"]), None):
                n += len(self.eidetic_in(r["metadata"]))
        return {"count": n, "bytes": self.eidetic.total_bytes() if self.eidetic is not None else 0}

    # The fields of an entry the gallery shows beside a picture. Not its `eidetic`
    # list: the picture is already the subject, and every other picture the entry
    # keeps is in the gallery on its own.
    _GALLERY_META = ("kind", "core_id", "topic", "created_at", "ts", "superseded_by", "evidence_count", "pinned")

    def eidetic_gallery(self, include_pruned: bool = False) -> list[dict[str, Any]]:
        """Picture first: every picture once, the newest kept first, each with
        every entry that keeps it. A picture rides on more than one entry by
        design - a core drafted from short-terms inherits their pictures, an
        attach gives the core its satellite's, a supersession carries them
        forward - so the gallery is keyed by the picture, and what it is
        attached to is a list. A satellite brings the core it hangs under.

        `via` is the entry the bytes are fetched through (they are only handed
        out through an entry that keeps them, open_eidetic): a live one ahead of
        the archive. `missing` says the bytes are gone from the folder."""
        tiers = [("short", self.short), ("near", self.near), ("long", self.long)]
        if include_pruned:
            tiers.append(("pruned", self.pruned))
        pics: dict[str, dict[str, Any]] = {}
        core_ids: set[str] = set()
        for tier, col in tiers:
            for r in _zip_get(col.get(include=["documents", "metadatas"]), None):
                meta = r["metadata"] or {}
                rows = self.eidetic_in(meta)
                if not rows:
                    continue
                entry = {"id": r["id"], "tier": tier, "content": r["content"],
                         "metadata": {k: meta[k] for k in self._GALLERY_META if meta.get(k) not in (None, "")}}
                if meta.get("kind") == "satellite" and meta.get("core_id"):
                    core_ids.add(str(meta["core_id"]))
                for k in rows:
                    p = pics.setdefault(k["digest"], {"digest": k["digest"], "mime": k.get("mime"),
                                                      "bytes": k.get("bytes"), "file": k.get("file"),
                                                      "caption": None, "source": None, "kept_at": None,
                                                      "via": None, "entries": []})
                    p["caption"] = p["caption"] or k.get("caption")
                    p["source"] = p["source"] or k.get("source")
                    if k.get("kept_at") and (p["kept_at"] is None or k["kept_at"] < p["kept_at"]):
                        p["kept_at"] = k["kept_at"]
                    if p["via"] is None and tier != "pruned":
                        p["via"] = r["id"]
                    p["entries"].append(entry)
        cores = ({r["id"]: r["content"] for r in _zip_get(self.long.get(ids=sorted(core_ids), include=["documents", "metadatas"]), None)}
                 if core_ids else {})
        out = []
        for p in pics.values():
            for e in p["entries"]:
                cid = e["metadata"].get("core_id")
                if e["metadata"].get("kind") == "satellite" and cid in cores:
                    e["core"] = {"id": cid, "content": cores[cid]}
            if p["via"] is None:
                p["via"] = p["entries"][0]["id"]              # only the archive keeps it
            p["missing"] = self.eidetic is None or not self.eidetic.has(p["digest"])
            out.append(p)
        out.sort(key=lambda p: (p["kept_at"] or 0, p["digest"]), reverse=True)
        return out

    def sources_eidetic(self, ids: list[str]) -> list[dict[str, Any]]:
        """The pictures a set of short-terms carry (in short, or already
        archived to pruned): what a core made from them inherits."""
        if not ids:
            return []
        found: list[list[dict[str, Any]]] = []
        for col in (self.short, self.pruned):
            for r in _zip_get(col.get(ids=list(ids), include=["metadatas"]), None):
                found.append(self.eidetic_in(r["metadata"]))
        return self.merge_eidetic(*found)

    def update_short_metadata(self, entry_id: str, updates: dict[str, Any]) -> bool:
        """Update metadata on a short-term entry. Returns True if found.

        Short-term is documented as 'free read/write' - this isn't the
        Lacuna boundary protecting long-term. Used by preserve_verbatim to
        flip the verbatim flag, and is a general-purpose seam if other
        lightweight short-term tweaks come up later. A None value REMOVES
        that key (see _apply_metadata_updates).
        """
        return self._apply_metadata_updates(self.short, entry_id, updates)

    def _apply_metadata_updates(self, col: Any, entry_id: str,
                                updates: dict[str, Any]) -> bool:
        """Merge `updates` into an entry's metadata; a None value means
        "remove this key". Plain merges go through chroma's own update()
        (one call, atomic); a removal has to go through _replace_metadata,
        because chroma's update() and upsert() merge and cannot drop a key."""
        existing = col.get(ids=[entry_id], include=["metadatas"])
        if not existing.get("ids"):
            return False
        before = dict(existing["metadatas"][0]) if existing.get("metadatas") else {}
        meta = dict(before)
        # A removal is only a removal when the key is THERE. Asking to drop a key the
        # entry never had used to delete and re-add the entry all the same: every
        # reorbit did that to every short-term with no orbit (nearly all of them), each
        # one a read of the stored vector, which chroma cannot always give (24 Nov 2026:
        # "Error creating hnsw segment reader: Nothing found on disk" took the route
        # down), and each one the window in which a crash loses the entry.
        removals = [k for k, v in updates.items() if v is None and k in meta]
        for k in removals:
            meta.pop(k, None)
        meta.update(_clean_meta(updates))
        if meta == before:
            return True                                  # nothing to write
        if removals:
            return self._replace_metadata(col, entry_id, meta)
        col.update(ids=[entry_id], metadatas=[meta])
        return True

    def _replace_metadata(self, col: Any, entry_id: str, meta: dict[str, Any]) -> bool:
        """Set an entry's metadata to EXACTLY `meta`. chroma has no
        replace: update() and upsert() both merge (a key left out survives,
        None is rejected), so the only way to drop a key is delete + re-add.
        The stored vector rides along so nothing is re-embedded; the document
        is untouched. Not atomic - a crash between the two calls loses the
        entry - which is why the merge path is used whenever nothing needs
        removing.

        The stored vector can be unreadable for a moment after a write (chroma
        1.x: "Error creating hnsw segment reader: Nothing found on disk", the
        same window _query_brute answers in). Then the vector is made again
        from the key every write embeds (_retrieval_text), never the bare
        document: without this a release of a verbatim mark or of an orbit
        answered 500 at random, a few times in a few hundred (30 Nov 2026)."""
        try:
            got = col.get(ids=[entry_id], include=["documents", "metadatas", "embeddings"])
            embs = got.get("embeddings")
        except Exception:  # noqa: BLE001 - the index is not on disk yet
            got = col.get(ids=[entry_id], include=["documents", "metadatas"])
            embs = None
        if not got.get("ids"):
            return False
        vec = [float(x) for x in embs[0]] if embs is not None and len(embs) else None
        if vec is None:
            try:
                key = _retrieval_text(got["documents"][0] or "", meta.get("topic"))
                vec = [float(x) for x in col._embedding_function([key])[0]]
            except Exception:  # noqa: BLE001 - no embedder: chroma embeds the document, as before
                vec = None
        clean = _clean_meta(meta)
        col.delete(ids=[entry_id])
        kw: dict[str, Any] = {"ids": [entry_id], "documents": [got["documents"][0]]}
        if clean:
            kw["metadatas"] = [clean]
        if vec is not None:
            kw["embeddings"] = [vec]
        col.add(**kw)
        return True

    def promote_short_to_long(self, entry_id: str) -> Optional[str]:
        """Move a short-term entry to long-term verbatim, immediately.

        Bypasses the hippocampus's clustering/synthesis. Content copied
        AS-IS, source short-term entry removed. Returns the new long-term
        ID, or None if the source doesn't exist.

        This is the 'I know this is durable, don't make me wait for the
        dream cycle' escape hatch. Use sparingly - the hippocampus's
        clustering is usually the right path; this is the override.
        """
        from .models.schemas import LongTermEntry, Source
        existing = self.short.get(ids=[entry_id], include=["documents", "metadatas"])
        if not existing.get("ids"):
            return None
        content = existing["documents"][0]
        meta = dict(existing["metadatas"][0]) if existing.get("metadatas") else {}
        extra: dict[str, Any] = {"promoted_directly": True, "original_short_id": entry_id}
        if self.eidetic_in(meta):
            extra["eidetic"] = self.eidetic_in(meta)          # the pictures go with it
        long_entry = LongTermEntry(
            content=content,
            topic=meta.get("topic"),
            evidence_count=1,
            source=Source.CONSOLIDATOR,
            extra=extra,
        )
        self.add_long(long_entry)
        self.short.delete(ids=[entry_id])
        return long_entry.id

    # ------------------------------------------------------------------
    #  NearTerm
    # ------------------------------------------------------------------
    def add_near(self, entry: NearTermEntry) -> NearTermEntry:
        meta = _clean_meta({
            "topic": entry.topic,
            "source": entry.source.value,
            "trigger_type": entry.trigger_type.value,
            "trigger_value": entry.trigger_value,
            "created_at": entry.created_at,
            "expires_at": entry.expires_at,
            "completed": entry.completed,
            "completed_at": entry.completed_at,
            **entry.extra,
        })
        self.near.add(documents=[entry.intent], metadatas=[meta], ids=[entry.id])
        return entry

    def get_near_all(self) -> list[dict[str, Any]]:
        res = self.near.get(include=["documents", "metadatas"])
        return _zip_get(res, None)

    def what_is_due(self, now: Optional[float] = None) -> dict[str, Any]:
        """The open loops by their triggers (seren_memory.due): due, standing,
        waiting, expired. The route and the MCP tool both read this."""
        from . import due
        return due.bucket(self.get_near_all(), now)

    def update_near(self, entry_id: str, updates: dict[str, Any]) -> bool:
        """Merge `updates` into a near-term entry's metadata. A None value
        removes that key (see _apply_metadata_updates)."""
        return self._apply_metadata_updates(self.near, entry_id, updates)

    def delete_near(self, ids: list[str]) -> None:
        if ids:
            self.near.delete(ids=ids)
            self.sweep_eidetic()

    # ------------------------------------------------------------------
    #  LongTerm - writes are consolidator-only by convention (the route
    #  layer enforces; this layer trusts its callers). Reads open.
    # ------------------------------------------------------------------
    def add_long(self, entry: LongTermEntry) -> LongTermEntry:
        meta = _clean_meta({
            "topic": entry.topic,
            "evidence_count": entry.evidence_count,
            "created_at": entry.created_at,
            "last_confirmed": entry.last_confirmed,
            "superseded_by": entry.superseded_by,
            "kind": entry.kind,
            "core_id": entry.core_id,
            "also_core_ids": entry.also_core_ids or None,
            "forget_flag": entry.forget_flag,
            "source": entry.source.value,
            **entry.extra,
        })
        # Distill the embed key, same as add_short (see _retrieval_text): embed
        # a topic-anchored head, keep documents=[full content] for return. A
        # long-term entry is a consolidated synthesis - already fairly tight -
        # but embedding the WHOLE synthesis still smears its match vector vs a
        # sharp query; the distilled key keeps it crisp and stops it out-
        # cosining one-line Loci facts on fact-queries. Degrade gracefully to
        # full-content embedding if precompute fails so a hiccup never loses
        # the write. (near-term is left full: intents are already one-liners,
        # there's nothing to distill.)
        try:
            key = _retrieval_text(entry.content, entry.topic)
            vec = self.long._embedding_function([key])[0]
            self.long.add(documents=[entry.content], embeddings=[vec],
                          metadatas=[meta], ids=[entry.id])
        except Exception:  # noqa: BLE001 - a precompute hiccup must not lose the write
            self.long.add(documents=[entry.content], metadatas=[meta], ids=[entry.id])
        return entry

    def supersede_long(self, old_id: str, new_id: str) -> bool:
        """Mark old_id as superseded by new_id. The non-destructive update
        path: the old fact stays for history, recall just stops surfacing it
        by default."""
        existing = self.long.get(ids=[old_id], include=["metadatas"])
        if not existing.get("ids"):
            return False
        meta = dict(existing["metadatas"][0]) if existing.get("metadatas") else {}
        meta["superseded_by"] = new_id
        self.long.update(ids=[old_id], metadatas=[meta])
        return True

    def flag_long_forget(self, entry_id: str, reason: str) -> bool:
        """Record a forget-flag on a long-term entry. Does NOT delete: the
        flag is a purge request, executed by the hippocampus (/tidy with
        purge, or /long/{id}/purge) with the cascade and a tombstone.
        Demotion is never this route; it is a supersede operation."""
        existing = self.long.get(ids=[entry_id], include=["metadatas"])
        if not existing.get("ids"):
            return False
        meta = dict(existing["metadatas"][0]) if existing.get("metadatas") else {}
        meta["forget_flag"] = reason
        self.long.update(ids=[entry_id], metadatas=[meta])
        return True

    def get_long_all(self) -> list[dict[str, Any]]:
        res = self.long.get(include=["documents", "metadatas"])
        return _zip_get(res, None)

    # ------------------------------------------------------------------
    #  Cross-tier exact lookup - the dereference for a /search pointer
    # ------------------------------------------------------------------
    def get_by_id(self, entry_id: str) -> Optional[dict[str, Any]]:
        """Hydrate ONE entry by id across the recall tiers (short/near/long),
        then the pruned archive.

        The dereference path for a pointer handed back by /search: recall
        returns an id alongside each hit; this returns the WHOLE entry so a
        caller can inspect it closer or pull the context around it instead
        of re-searching. Returns {id, content, metadata, tier} or None if no
        recall tier holds that id. This is the right brain's twin of Loci's
        get_fact: exact lookup by handle, not ranked similarity search.

        chroma's .get(ids=[...]) returns an empty result (not an error) for a
        missing id, so a miss in one tier just falls through to the next.
        """
        for tier, col in (("short", self.short),
                          ("near", self.near),
                          ("long", self.long),
                          # The archive: a short-term an approved operation consumed
                          # (or that aged out) sits here for pruned_safety_days. On
                          # 3 Oct 2026 a woken reviewer needed one back - a fragment
                          # archived by a core that carried half of it - and had no
                          # way to read it. It reads as tier "pruned": still there,
                          # not recalled, gone at the sweep.
                          ("pruned", self.pruned)):
            rows = _zip_get(
                col.get(ids=[entry_id], include=["documents", "metadatas"]), None)
            if rows:
                row = rows[0]
                row["tier"] = tier
                return row
        return None

    # ------------------------------------------------------------------
    #  Briefs
    # ------------------------------------------------------------------
    def add_brief(self, brief: DailyBrief) -> DailyBrief:
        meta = _clean_meta({
            "completed_intents": brief.completed_intents,
            "promote_hints": brief.promote_hints,
            "noise_hints": brief.noise_hints,
            "created_at": brief.created_at,
        })
        self.briefs.add(documents=[brief.summary], metadatas=[meta], ids=[brief.id])
        return brief

    def get_latest_brief(self, include_consumed: bool = False) -> Optional[dict[str, Any]]:
        rows = self.get_recent_briefs(limit=1, include_consumed=include_consumed)
        return rows[0] if rows else None

    def get_recent_briefs(self, limit: int = 20, include_consumed: bool = False) -> list[dict[str, Any]]:
        """Most recent N briefs by created_at. A brief is the GATE of a sleep:
        the hippocampus checks for one, drafts on it, and marks it consumed
        once the draft it steered has landed in long-term. The default view
        is the open briefs - what a check should see; include_consumed is the
        steering history for the viewer."""
        rows = _zip_get(self.briefs.get(include=["documents", "metadatas"]), None)
        if not include_consumed:
            rows = [r for r in rows if not r["metadata"].get("consumed_at")]
        rows.sort(key=lambda r: r["metadata"].get("created_at", 0), reverse=True)
        return rows[:limit]

    def get_brief(self, brief_id: str) -> Optional[dict[str, Any]]:
        rows = _zip_get(self.briefs.get(ids=[brief_id], include=["documents", "metadatas"]), None)
        return rows[0] if rows else None

    def consume_brief(self, brief_id: str, draft_id: Optional[str] = None) -> bool:
        """Retire a brief: it steered its sleep and the chain has closed. Kept,
        never deleted - it is the record of what mattered that day - but no
        check for an open brief will see it again."""
        updates: dict[str, Any] = {"consumed_at": time.time()}
        if draft_id:
            updates["consumed_by_draft"] = draft_id
        return self._apply_metadata_updates(self.briefs, brief_id, updates)

    # ------------------------------------------------------------------
    #  Pruned safety net
    # ------------------------------------------------------------------
    def archive_pruned(self, rows: list[dict[str, Any]], why: Optional[dict[str, Any]] = None) -> None:
        """Copy aged-out short-term rows to the pruned collection before
        deleting from short-term. Insurance window configured by
        consolidator.pruned_safety_days.

        why says what sent them there, in metadata beside pruned_at: an
        approved operation (consumed_by_draft, consumed_as, consumed_into,
        consumed_satellites), an age-out (aged_out) or a retraction
        (retracted). On 23 Oct 2026 a woken me read a fragment as tier
        "pruned", took it for lost and wrote it again - it had landed as a
        satellite a minute before. Pruned is not lost; this says which."""
        if not rows:
            return
        docs = [r["content"] for r in rows]
        metas = [_clean_meta({**r["metadata"], **(why or {}), "pruned_at": time.time()}) for r in rows]
        ids = [r["id"] for r in rows]
        self.pruned.add(documents=docs, metadatas=metas, ids=ids)

    def sweep_pruned(self, older_than_seconds: int) -> int:
        """True-delete pruned entries past the safety window. Returns count
        deleted."""
        rows = _zip_get(self.pruned.get(include=["metadatas"]), None)
        now = time.time()
        stale = [r["id"] for r in rows
                 if now - r["metadata"].get("pruned_at", now) > older_than_seconds]
        if stale:
            self.pruned.delete(ids=stale)
            self.sweep_eidetic()
        return len(stale)

    # ------------------------------------------------------------------
    #  Query - used by the unified search route
    # ------------------------------------------------------------------
    def _written(self, tier: str) -> None:
        """A tier was written to: what is kept of it is read again when next asked for."""
        self.words.changed(tier)
        self.tags.changed(tier)
        self.shape.changed(tier)

    def _tier_tags(self, tier: str) -> list[tuple[str, dict[str, Any], frozenset[str]]]:
        """Every row of a tier as (id, metadata, the tags it carries), for the
        lookup by topic. Metadata only: no document is read to match a tag."""
        col = {"short": self.short, "near": self.near, "long": self.long}[tier]
        got = col.get(include=["metadatas"])
        out = []
        for rid, raw in zip(got.get("ids") or [], got.get("metadatas") or []):
            meta = {k: _maybe_json(v) for k, v in (raw or {}).items()}
            out.append((rid, meta, frozenset(_split_topics(meta.get("topic")))))
        return out

    def _tier_shape(self, tier: str) -> dict[str, Any]:
        """What hangs on what in a tier, from its kept tags (metadata only, no
        document): `sats`, each core's satellites newest first as (created_at,
        id); `parents`, each satellite's cores; `made`, when each row was made."""
        sats: dict[str, list[tuple[float, str]]] = {}
        parents: dict[str, list[str]] = {}
        made: dict[str, Any] = {}
        for rid, meta, _tags in self.tags.of(tier):
            made[rid] = meta.get("created_at")
            on = satellite_parents(meta)
            if on:
                parents[rid] = on
            for cid in on:
                sats.setdefault(cid, []).append((float(meta.get("created_at", 0) or 0), rid))
        for rows in sats.values():
            rows.sort(reverse=True)
        return {"sats": sats, "parents": parents, "made": made}

    def long_documents(self, ids: list[str]) -> dict[str, str]:
        """The text of these long-term rows, by id: one read, for these and no others."""
        want = list(dict.fromkeys(i for i in ids if i))
        if not want:
            return {}
        got = self.long.get(ids=want, include=["documents"])
        return {i: (d or "") for i, d in zip(got.get("ids") or [], got.get("documents") or [])}

    def _question_vector(self, query: str) -> list[float]:
        """A question's vector, embedded once however many times it is asked in
        a row, and each embedding is a model call. One search asked each tier
        with the question as text, so the store embedded it again for every
        tier and again for the word lane's rows: five times, 0.3s each on a
        small box, 1.5s of a 1.85s search (4 Dec 2026). One federated search
        also asks by topic about three times with the same question."""
        ef = self.short._embedding_function
        if self._asked_by is not ef:                    # another embedder: its vectors are another space
            self._asked.clear()
            self._asked_by = ef
        hit = self._asked.get(query)
        if hit is None:
            hit = [float(x) for x in self._embed_question(query)]
            self._asked[query] = hit
            while len(self._asked) > 16:
                self._asked.pop(next(iter(self._asked)))
        return hit

    def _embed_question(self, query: str) -> Any:
        """The vector the store itself would search with. An embedder may embed
        a question another way than a document, and the store asks it for the
        question's way; so does this, or the distances would not be the ones a
        search by text gives."""
        embed = getattr(self.short, "_embed", None)
        if not callable(embed):
            return self.short._embedding_function([query])[0]
        try:
            asks = "is_query" in inspect.signature(embed).parameters
        except (TypeError, ValueError):
            asks = False
        # an older store embeds a question as it does a document: then so does this
        try:
            return (embed(input=[query], is_query=True) if asks else embed(input=[query]))[0]
        except AttributeError:
            # AN EMBEDDER THAT IS A BARE CALLABLE (6 Dec 2026). The store asks an
            # embedder for a question's vector by a method of its own
            # (embed_query), and one that is only a callable has none: the
            # store's own search by text fails on it, and until 5.13.0 the
            # brute-force fallback rescued that search by embedding with a plain
            # call. 5.13.0 sent the fallback here too, so such an embedder found
            # nothing at all. A plain call is what it has; and with the vector
            # in hand the index answers, so it no longer needs the fallback.
            return self.short._embedding_function([query])[0]

    def _tier_rows(self, tier: str) -> list[tuple[str, str]]:
        """Every row of a tier as (id, text), for the word lane. Documents are
        plain SQLite: readable whether or not the vector index is on disk."""
        col = {"short": self.short, "near": self.near, "long": self.long}[tier]
        got = col.get(include=["documents"])
        return list(zip(got.get("ids") or [], got.get("documents") or []))

    def word_scores(self, tier: str, query_text: str) -> dict[str, float]:
        """{row id: word score} for the rows of a tier that have a word of the
        question (seren_memory.words)."""
        return self.words.scores(tier, query_text)

    def query_ids(self, collection_name: str, query_text: str, ids: list[str]) -> list[dict[str, Any]]:
        """The rows `query` would hand back, for THESE ids only: each with its
        true distance to the question. The word lane finds rows the vector
        search did not return; this is how they get the distance everything
        after a search reads. Falls back to the whole tier by brute force, as
        `query` does, when the index cannot answer."""
        col = {"short": self.short, "near": self.near, "long": self.long}.get(collection_name)
        if col is None:
            raise ValueError(f"unknown collection '{collection_name}'")
        want = list(dict.fromkeys(ids))
        if not want:
            return []
        try:
            res = col.query(query_embeddings=[self._question_vector(query_text)], ids=want, n_results=len(want),
                            include=["documents", "metadatas", "distances"])
            got_ids = res.get("ids", [[]])[0]
            docs = res.get("documents", [[]])[0]
            metas = res.get("metadatas", [[]])[0]
            dists = res.get("distances", [[]])[0]
            return [{"id": got_ids[i], "content": docs[i],
                     "metadata": {k: _maybe_json(v) for k, v in (metas[i] or {}).items()},
                     "distance": float(dists[i])} for i in range(len(got_ids))]
        except Exception:  # noqa: BLE001 - the index is not on disk yet: `query` says so and answers by brute force
            keep = set(want)
            return [h for h in self.query(collection_name, query_text, col.count()) if h["id"] in keep]

    def query(self, collection_name: str, query_text: str, n: int) -> list[dict[str, Any]]:
        """Similarity search against one collection. Returns hits with
        distance. collection_name in {short, near, long}.

        ChromaDB's HNSW index is written asynchronously — count() reads from
        SQLite (always current) but the .bin segment files may not exist yet
        for entries added in the current session. When that happens we fall
        back to a linear brute-force scan: fetch all docs via .get() (SQLite,
        always available) then re-embed the query and rank by cosine distance.
        For a personal memory store the counts are small enough this is fine.
        """
        col = {"short": self.short, "near": self.near, "long": self.long}.get(collection_name)
        if col is None:
            raise ValueError(f"unknown collection '{collection_name}'")
        if col.count() == 0:
            return []
        try:
            res = col.query(
                query_embeddings=[self._question_vector(query_text)],   # embedded once, whichever tier asks
                n_results=min(n, col.count()),
                include=["documents", "metadatas", "distances"],
            )
            hits: list[dict[str, Any]] = []
            ids = res.get("ids", [[]])[0]
            docs = res.get("documents", [[]])[0]
            metas = res.get("metadatas", [[]])[0]
            dists = res.get("distances", [[]])[0]
            for i in range(len(ids)):
                meta = {k: _maybe_json(v) for k, v in (metas[i] or {}).items()}
                hits.append({
                    "id": ids[i],
                    "content": docs[i],
                    "metadata": meta,
                    "distance": float(dists[i]),
                })
            return hits
        except Exception as e:  # noqa: BLE001
            # HNSW segment not flushed to disk yet — fall back to brute-force.
            # SAY SO. The fallback answers correctly but can cost seconds a query
            # (it re-embeds every document when the vectors cannot be read),
            # and a process whose index stays broken pays that on every search:
            # seen 29 Oct 2026, one harness arm at 7s a query for hours while
            # its twin ran at 1.5s, and nothing in the log said why.
            falls = self._brute_falls = getattr(self, "_brute_falls", {})
            falls[collection_name] = falls.get(collection_name, 0) + 1
            if falls[collection_name] in (1, 10, 100, 1000):
                _log.warning("search: the %s tier's index did not answer (%s: %s); answering by brute force "
                             "(%d time%s so far). If this keeps repeating, the index is unreadable and a "
                             "restart or a rebuild is due.", collection_name, type(e).__name__,
                             str(e)[:120], falls[collection_name], "" if falls[collection_name] == 1 else "s")
            return self._query_brute(col, query_text, n)

    def _query_brute(self, col: Any, query_text: str, n: int) -> list[dict[str, Any]]:
        """Linear cosine-similarity fallback used when the HNSW index isn't
        available (entries written but not yet persisted to disk). Re-embeds
        the query using the collection's own embedding function so the vector
        space is guaranteed to match. Cosine here and cosine on the
        collection (rebuild.COLLECTION_METADATA): the two paths score on one
        scale, which they did not while the collection defaulted to L2."""
        # Reading the stored vectors needs the same HNSW segment the query just
        # failed on: chroma 1.x raises "Error creating hnsw segment reader:
        # Nothing found on disk" for a collection whose index has not been
        # written yet, for .get(include=["embeddings"]) too. Seen 28 Sept 2026
        # at ~2% of searches made right after a core landed (mem-search-flake):
        # this fallback raised as well, the search route skipped the whole long
        # tier, and a sleep proposed a duplicate new_core instead of an attach.
        # Documents and metadata are plain SQLite and always readable, so when
        # the vectors are not, re-embed the documents with the collection's EF.
        try:
            raw = col.get(include=["documents", "metadatas", "embeddings"])
            # chroma 1.x hands embeddings back as a numpy array, whose truth
            # value is an error - `or []` here raised on every entry with a
            # vector, so the fallback this method exists for never ran.
            embeddings = raw.get("embeddings")
        except Exception:  # noqa: BLE001 - the index is not on disk yet
            raw = col.get(include=["documents", "metadatas"])
            embeddings = None
        ids = raw.get("ids") or []
        docs = raw.get("documents") or []
        metas = raw.get("metadatas") or []
        if not ids:
            return []
        if embeddings is None or len(embeddings) == 0:
            try:
                embeddings = col._embedding_function([d or "" for d in docs])
            except Exception:  # noqa: BLE001
                return []

        # The question's vector, through the same EF the collection uses.
        try:
            q_vec = self._question_vector(query_text)
        except Exception:  # noqa: BLE001
            return []

        def _cosine_dist(a: list[float], b: list[float]) -> float:
            dot = sum(x * y for x, y in zip(a, b))
            na = math.sqrt(sum(x * x for x in a))
            nb = math.sqrt(sum(x * x for x in b))
            if na == 0.0 or nb == 0.0:
                return 1.0
            return 1.0 - dot / (na * nb)

        scored: list[tuple[float, int]] = []
        for i, emb in enumerate(embeddings):
            if emb is not None:
                scored.append((_cosine_dist(q_vec, emb), i))
        scored.sort(key=lambda t: t[0])

        hits: list[dict[str, Any]] = []
        for dist, i in scored[:n]:
            meta = {k: _maybe_json(v) for k, v in (metas[i] or {}).items()}
            hits.append({
                "id": ids[i],
                "content": docs[i],
                "metadata": meta,
                # a plain float: numpy's float32 is what _cosine_dist hands
                # back, and a route cannot serialise it (the flake behind
                # "Unable to serialize unknown type: numpy.float32")
                "distance": float(dist),
            })
        return hits

    def query_by_topic(self, topics: list[str], n: int, *,
                       include_short: bool = True, include_near: bool = True,
                       include_long: bool = True, include_superseded: bool = False,
                       include_satellites: bool = False,
                       exclude_ids: Optional[list[str]] = None,
                       query: Optional[str] = None,
                       order: str = "count",
                       spelling: str = "tolerant") -> list[dict[str, Any]]:
        """Retrieve entries TAGGED with any of `topics`, by tag match - the
        ASSOCIATION edge, not vector similarity. The read-side use of the
        topic tags the consolidator already clusters on: it surfaces an entry
        that shares a topic with what you're asking about even when its WORDING
        (e.g. a scar phrased in failure-language) put it far away in vector
        space - exactly the entry similarity search misses.

        Mechanism (deliberately NOT a vector query): chroma's metadata `where`
        can't match a single tag out of a comma-joined topic string, so the
        tags are matched in Python. Each tier's tags are KEPT (self.tags) and
        read again only after that tier is written to: until 3 Dec 2026 every
        call read every row of every tier, documents and all, which on a store
        of 1,200 rows was a quarter of a second before the question was even
        looked at, about three times per federated search. The scan over the
        kept tags is still linear, and for a personal store that is the right
        tool. Documents are fetched for the rows handed back and no others.

        Ranking is by ASSOCIATION STRENGTH, not distance: more shared tags
        first (an entry tagged with two of your topics is a stronger edge than
        one sharing a single tag), then recency. There is no similarity score
        here by design - an edge earns its place by being tagged together, full
        stop. Each hit carries matched_topics + overlap so the caller (and the
        model) can see WHY it surfaced.

        exclude_ids drops entries the caller already has, so an edge join after
        a vector search returns only genuinely NEW context, not duplicates.
        Tier/superseded/completed filtering mirrors /search exactly.

        WITH A QUESTION (`query`, 26 Nov 2026) the tie is broken by how near
        each tagged entry sits to it, and only then by tier and date. A match
        is usually on ONE tag, so nearly everything tied, the date decided
        alone, and short-term, always the newest, won every time: a fact asked
        for the story behind it and got this week's notes that happened to
        carry the tag. The tags still decide WHO is in (this stays an
        association, never a vector search); the question only orders them.
        The three tiers share one embedder and one unit, so their distances
        are fair to set side by side here, as two stores' never are: Memory
        is three vector stores sharing one embedder, so distance is the
        weighting, and the tier (short, near, long) breaks a tie. Each row
        then carries raw_distance (cosine, as /search reports it), and rows
        within a hundredth of each other count as tied. With a question every
        row also carries `strength`: its shared tags weighed by how rare each
        is in this store.

        `order` says how the tagged entries are ranked when there is a question:
          "count"   most shared tags, then the nearest, then short before near
                    before long, then the newest. What shipped in 5.8.0, and
                    the default: a caller that does not ask gets what it got.
          "rarity"  strength times the entry's nearness to the question, so one
                    distinctive tag is not outvoted by three that half the
                    store carries, and a tag on something far off the subject
                    does not lead. Asked for, never imposed (29 Nov 2026):
                    through Probe it came out level with "count", so it is a
                    setting to measure with and not yet a default.
        Without a question it is what it always was: most shared tags, then
        newest.

        `spelling` says what counts as carrying a tag (30 Nov 2026):
          "tolerant"  the default: the tag itself, or the same name spelled
                      another way ("licence" / "license", "satellite" /
                      "satallite", a plural), by the rule the Corpus Callosum
                      uses to say two names agree (tag_names.same_tag). Two
                      names that belong together stay two ("server" /
                      "service"). A slip counts as a match everywhere a match
                      counts (overlap, rarity), and the row says what it
                      matched in `matched_as` (asked tag -> the tag it carries).
          "exact"     the tag itself, case-insensitive: what shipped through
                      5.8.
        """
        wanted = {t.strip().lower() for t in topics if t and t.strip()}
        if not wanted:
            return []
        tolerant = spelling != "exact"
        exclude = set(exclude_ids or ())
        tiers = []
        if include_short:
            tiers.append(("short", self.short))
        if include_near:
            tiers.append(("near", self.near))
        if include_long:
            tiers.append(("long", self.long))

        out: list[dict[str, Any]] = []
        carried: dict[str, int] = {}        # an asked tag -> how many entries here carry it
        population = 0
        for tier, col in tiers:
            for rid, meta, carries in self.tags.of(tier):
                # Same tier filters as /search: skip superseded long-term
                # (unless asked) and completed near-term (history, not active).
                if tier == "long" and not include_satellites and meta.get("kind") == "satellite":
                    continue
                if tier == "long" and not include_superseded and meta.get("superseded_by"):
                    continue
                if tier == "near" and meta.get("completed"):
                    continue
                overlap = wanted & carries
                slips: dict[str, str] = {}
                if tolerant and carries:
                    for w in wanted - overlap:
                        alike = sorted(t for t in carries if same_tag(w, t))
                        if alike:
                            slips[w] = alike[0]
                    overlap |= set(slips)
                population += 1
                for t in overlap:
                    carried[t] = carried.get(t, 0) + 1
                if rid in exclude or not overlap:
                    continue
                hit = {
                    "id": rid,
                    "content": None,            # fetched for the rows handed back: see _with_content
                    "metadata": dict(meta),     # a copy: the kept one is nobody's to change
                    "tier": tier,
                    "matched_topics": sorted(overlap),
                    "overlap": len(overlap),
                }
                if slips:
                    hit["matched_as"] = dict(sorted(slips.items()))
                out.append(hit)

        # Strongest association first (most shared tags), then most recent.
        def _recency(r: dict[str, Any]) -> float:
            m = r["metadata"]
            return float(m.get("ts") or m.get("created_at")
                         or m.get("last_confirmed") or 0)

        def _with_content(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            """The documents of these rows, read now: one read per tier, by id."""
            for tier, col in tiers:
                mine = [r for r in rows if r["tier"] == tier and r["content"] is None]
                if not mine:
                    continue
                got = col.get(ids=[r["id"] for r in mine], include=["documents"])
                text = dict(zip(got.get("ids") or [], got.get("documents") or []))
                for r in mine:
                    r["content"] = text.get(r["id"]) or ""
            return rows

        if not (query and query.strip() and out):
            out.sort(key=lambda r: (r["overlap"], _recency(r)), reverse=True)
            return _with_content(out[:n])

        # Each tagged entry's distance to the question. The stored vector when
        # it can be read; the entry re-embedded when it cannot (an index not on
        # disk yet, the same case _query_brute meets). One embedding function
        # serves all three tiers.
        ef = self.short._embedding_function
        try:
            q_vec = self._question_vector(query)
        except Exception:  # noqa: BLE001 - no embedder, no question: the old order
            out.sort(key=lambda r: (r["overlap"], _recency(r)), reverse=True)
            return _with_content(out[:n])

        def _distances(vectors: list) -> list[float]:
            """Each vector's cosine distance to the question, in one step."""
            import numpy as np
            m = np.asarray(vectors, dtype=float)
            q = np.asarray(q_vec, dtype=float)
            norms = np.linalg.norm(m, axis=1) * np.linalg.norm(q)
            with np.errstate(divide="ignore", invalid="ignore"):
                sims = np.where(norms == 0.0, 0.0, (m @ q) / norms)
            return [float(x) for x in 1.0 - sims]

        for tier, col in tiers:
            mine = [r for r in out if r["tier"] == tier]
            if not mine:
                continue
            vecs: dict[str, Any] = {}
            try:
                got = col.get(ids=[r["id"] for r in mine], include=["embeddings"])
                embs = got.get("embeddings")
                if embs is not None:
                    vecs = {i: e for i, e in zip(got.get("ids") or [], embs) if e is not None}
            except Exception:  # noqa: BLE001 - the index is not on disk yet
                vecs = {}
            lost = [r for r in mine if r["id"] not in vecs]
            if lost:
                try:
                    _with_content(lost)                      # re-embedding needs the words
                    again = ef([_retrieval_text(r["content"] or "", r["metadata"].get("topic")) for r in lost])
                    vecs.update({r["id"]: v for r, v in zip(lost, again)})
                except Exception:  # noqa: BLE001
                    pass
            have = [r for r in mine if vecs.get(r["id"]) is not None]
            for r in mine:
                r["raw_distance"] = None
            if have:
                for r, d in zip(have, _distances([vecs[r["id"]] for r in have])):
                    r["raw_distance"] = round(d, 6)

        # A shared tag counts by how RARE it is here (26 Nov 2026). By the bare
        # count, three tags that half the store carries ("design", "home",
        # "roadmap") outvoted the one tag the question was about ("chess"). A tag
        # on one entry in a thousand is worth about seven; one on half of them,
        # about one. Each store weighs by its own population, like everything
        # else it is held to. `overlap` still says how many matched.
        #
        # And that weight is MULTIPLIED by how near the entry sits to the
        # question (cosine similarity), not sorted ahead of it. Rarity first was
        # tried the same day on a real memory and was no better than the count:
        # whichever tags added up highest took every seat however far off they
        # sat (a question about the night the kitchen was finished led with three
        # notes on other projects at 0.82 and worse; multiplied, it led with
        # three kitchen notes at 0.68). A link has to be specific AND on the subject.
        for r in out:
            r["strength"] = round(sum(math.log(1.0 + population / max(1, carried.get(t, 1)))
                                      for t in r["matched_topics"]), 3)
        rank = {"short": 0, "near": 1, "long": 2}
        if order != "rarity":
            out.sort(key=lambda r: (-r["overlap"],
                                    round(r["raw_distance"], 2) if r.get("raw_distance") is not None else 9.0,
                                    rank.get(r["tier"], 3), -_recency(r)))
            return _with_content(out[:n])

        def pull(r: dict[str, Any]) -> float:
            d = r.get("raw_distance")
            return 0.0 if d is None else round(r["strength"], 1) * round(max(0.0, 1.0 - d), 2)

        out.sort(key=lambda r: (-pull(r), -round(r["strength"], 1), rank.get(r["tier"], 3), -_recency(r)))
        return _with_content(out[:n])

    def counts(self) -> dict[str, int]:
        return {
            "short": self.short.count(),
            "near": self.near.count(),
            "long": self.long.count(),
            "briefs": self.briefs.count(),
            "pruned": self.pruned.count(),
            "drafts": self.drafts.count(),
        }

    # ------------------------------------------------------------------
    #  Maintenance - retroactive distill (re-embed onto the distilled key)
    # ------------------------------------------------------------------
    def reconcile_distill_keys(self, tiers: tuple[str, ...] = ("short", "long"),
                               dry_run: bool = True,
                               batch: int = 256) -> dict[str, Any]:
        """Re-embed existing entries onto the DISTILLED retrieval key, in place.

        The retroactive half of distill. add_short/add_long now embed a
        topic-anchored _retrieval_text key (not the full blob), but entries
        written before that landed still carry full-content vectors - which is
        exactly why old blobs out-cosine one-line facts on fact-queries. This
        recomputes each entry's vector from _retrieval_text(content, topic) and
        writes it back with collection.update(embeddings=...), which swaps ONLY
        the vector and leaves documents + metadata untouched.

        Why this is safe where migrate_store is heavy: the embedder MODEL isn't
        changing (same space, no delete/recreate, no dimension risk). It's
        lossless by construction (content/metadata never touched), idempotent
        (re-running yields the same vectors), and a precompute hiccup on a batch
        skips that batch rather than writing a bad vector.

        Only the searched-and-distilled tiers are touched: short and long. near
        is left alone (intents are one-liners; nothing to distill).

        dry_run=True (default) computes the would-be vectors and reports counts
        WITHOUT writing - run that first, eyeball it, then dry_run=False to
        apply. Take a persist_dir backup before applying; the op is
        non-destructive but a backup is the cheap insurance.
        """
        cols = {"short": self.short, "near": self.near, "long": self.long}
        report: dict[str, Any] = {"dry_run": dry_run, "tiers": {}}
        for tier in tiers:
            col = cols.get(tier)
            if col is None:
                report["tiers"][tier] = {"error": f"unknown/not-distilled tier '{tier}'"}
                continue
            got = col.get(include=["documents", "metadatas"])  # pure SQL, no EF
            ids = got.get("ids", []) or []
            docs = got.get("documents", []) or []
            metas = got.get("metadatas", []) or []
            reembedded = 0
            errors = 0
            for i in range(0, len(ids), batch):
                b_ids = ids[i:i + batch]
                b_docs = docs[i:i + batch]
                b_metas = metas[i:i + batch]
                keys = [_retrieval_text(d or "", (m or {}).get("topic"))
                        for d, m in zip(b_docs, b_metas)]
                try:
                    vecs = col._embedding_function(keys)
                    if not dry_run:
                        col.update(ids=b_ids, embeddings=vecs)
                    reembedded += len(b_ids)
                except Exception:  # noqa: BLE001 - never write a bad vector; skip + count
                    errors += len(b_ids)
            report["tiers"][tier] = {"entries": len(ids),
                                     "reembedded": reembedded,
                                     "errors": errors}
        return report


    # ------------------------------------------------------------------
    #  Purge - the forget flag, executed. A person's voice, with a tombstone
    #  and a cascade; the one true delete of long-term content.
    # ------------------------------------------------------------------
    def purge_long(self, entry_id: str, reason: str, *,
                   purge_backups: bool = True) -> Optional[dict[str, Any]]:
        """Remove a long-term entry and everything that still holds its
        content: its satellites (a core takes its surroundings with it), the
        source short-terms in the pruned tier and in short, drafts that became
        it, the draft operations that produced or touched it (scrubbed, not
        deleted - the verdicts are audit), and - by default - every migration
        backup beside the store, because a backup that keeps the leaked key
        is not a backup, it is the leak. A tombstone (id, kind, reason, time,
        what the cascade removed - never the content) goes to
        <persist_dir>/tombstones.jsonl. Returns the tombstone, or None if
        there was no such entry."""
        import json as _json
        import shutil
        row = self._long_row(entry_id)
        if row is None:
            return None
        meta = row["metadata"]
        kind = meta.get("kind", "core")
        ids = [entry_id]
        rehomed = 0
        if kind == "core":
            # A satellite that also supports another core survives on it
            # (design note, 21 Oct 2026): only what hangs on this core alone goes.
            for s in self.satellites_of(entry_id):
                others = [p for p in satellite_parents(s["metadata"])
                          if p != entry_id and self._long_row(p) is not None]
                if not others:
                    ids.append(s["id"])
                    continue
                smeta = dict(s["metadata"])
                smeta["core_id"], smeta["also_core_ids"] = others[0], others[1:]
                self.long.update(ids=[s["id"]], metadatas=[_clean_meta(smeta)])
                rehomed += 1

        # the short-terms these entries were made from
        sources: list[str] = []
        for i in ids:
            r = self._long_row(i)
            e = (r or {}).get("metadata", {})
            src = e.get("source_short_ids")
            if isinstance(src, str):
                src = _maybe_json(src)
            if isinstance(src, list):
                sources += [str(x) for x in src]
            if e.get("original_short_id"):
                sources.append(str(e["original_short_id"]))
        sources = list(dict.fromkeys(sources))      # a core and its kept episodes cite the same shorts
        pruned_removed = shorts_removed = 0
        if sources:
            for col, counter in ((self.pruned, "pruned"), (self.short, "short")):
                present = list((col.get(ids=sources, include=[]) or {}).get("ids") or [])
                if present:
                    col.delete(ids=present)
                    if counter == "pruned":
                        pruned_removed = len(present)
                    else:
                        shorts_removed = len(present)

        # drafts that became one of these, or carry the same text
        contents = set()
        for i in ids:
            r = self._long_row(i)
            if r:
                contents.add(r["content"])
        dead: list[str] = []
        if self.legacy_drafts is not None:
            olds = _zip_get(self.legacy_drafts.get(include=["documents", "metadatas"]), None)
            dead = [d["id"] for d in olds
                    if d["metadata"].get("long_term_id") in ids or d["content"] in contents]
            if dead:
                self.legacy_drafts.delete(ids=dead)

        # drafts: scrub the operations, keep the verdicts
        scrubbed = 0
        for d in self.list_drafts(limit=100_000):
            changed = False
            for op in d.operations:
                if op.long_term_id in ids or op.target_core_id in ids or op.content in contents:
                    op.content = "[purged]"
                    op.edited_content = None
                    op.restated_content = None
                    op.rationale = None
                    changed = True
            if changed:
                d.summary = "[purged in part]"
                self._save_draft(d)
                scrubbed += 1

        self.long.delete(ids=ids)
        self.hits.forget(ids)                      # a purged satellite's count goes with it
        # a short in orbit around a forgotten core is released, not forgotten:
        # it is working memory, and was never part of the core
        orbits_released = self.release_orbits(ids)
        swept = self.sweep_eidetic(grace=0)             # a purged picture goes now, not in an hour

        persist = self._config.resolved_persist_dir()
        backups = sorted(p for p in persist.parent.glob(persist.name + "_*") if p.is_dir())
        removed = 0
        if purge_backups:
            for b in backups:
                shutil.rmtree(b, ignore_errors=True)
                if not b.exists():
                    removed += 1
        tomb = {
            "id": entry_id, "kind": kind, "reason": reason, "purged_at": time.time(),
            "cascade": {"satellites": len(ids) - 1, "satellites_kept_on_another_core": rehomed,
                        "shorts": shorts_removed, "orbits_released": orbits_released,
                        "pruned": pruned_removed, "legacy_drafts": len(dead),
                        "drafts_scrubbed": scrubbed, "backups_removed": removed,
                        "backups_retained": len(backups) - removed, "eidetic": len(swept)},
        }
        with (persist / "tombstones.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(_json.dumps(tomb) + "\n")
        return tomb

    def list_tombstones(self) -> list[dict[str, Any]]:
        import json as _json
        p = self._config.resolved_persist_dir() / "tombstones.jsonl"
        if not p.is_file():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(_json.loads(line))
                except Exception:  # noqa: BLE001
                    continue
        return out

    def flagged_long(self) -> list[dict[str, Any]]:
        """Long-term entries carrying a forget flag - what the hippocampus
        purges at its next sleep."""
        return [r for r in self.get_long_all() if r["metadata"].get("forget_flag")]

    # ------------------------------------------------------------------
    #  Tidy - the mechanical steps of a sleep, owned by the store so the
    #  hippocampus (or the in-process consolidator) can ask for them over
    #  the API without holding a chroma client.
    # ------------------------------------------------------------------
    def held_short_ids(self) -> set[str]:
        """Short-terms a pending draft or a pending draft operation is built
        from. They are evidence under review: aging them out would leave a
        redraft with nothing to work from (the old consolidator did exactly
        that in the same run it drafted)."""
        held: set[str] = set()
        for d in self.list_drafts(status=DraftStatus.PENDING.value, limit=100_000):
            for op in d.operations:
                if op.status == OpStatus.PENDING:
                    held.update(str(x) for x in op.source_short_ids)
        return held

    def held_for_a_fact(self) -> list[dict[str, Any]]:
        """Short-terms held back from aging out because a reviewed check found
        them saying something different from a fact, and newer than it (17 Dec
        2026). Each is the row, with held_for (the fact, as "store:project/key"),
        held_at and held_by_draft in its metadata."""
        return [r for r in self.get_short_all(limit=None) if (r.get("metadata") or {}).get("held_for")]

    def release_hold(self, entry_id: str) -> bool:
        """The fact has been looked at: the memory ages like any other again.
        True when it was held."""
        rows = [r for r in self.held_for_a_fact() if r["id"] == entry_id]
        if not rows:
            return False
        return self.update_short_metadata(entry_id, {"held_for": None, "held_at": None, "held_by_draft": None})

    # -- a core at odds with a fact (18 Dec 2026) --------------------------------
    # A short-term that disagrees with a fact is held, because it is about to be
    # let go. A core is not going anywhere, so nothing is held: it is MARKED, and
    # the mark is the whole of it. Each mark is {with ("store:project/key"),
    # fact_id, said (the sentence), part, newer, memory_at, at, draft}. The words
    # of the core are never touched from here.
    def mark_at_odds(self, core_id: str, mark: dict[str, Any]) -> bool:
        """Mark a live core as saying something different from a fact. A
        second mark for the same fact and the same words replaces the first.
        False when there is no such live core."""
        got = self.long.get(ids=[core_id], include=["metadatas"])
        if not got.get("ids"):
            return False
        meta = dict(got["metadatas"][0] or {}) if got.get("metadatas") else {}
        if meta.get("kind", "core") != "core" or meta.get("superseded_by"):
            return False

        def which(m: dict[str, Any]) -> tuple:
            return (m.get("with"), m.get("fact_id"), m.get("part") or m.get("said"))

        marks = [m for m in odds_in(meta) if which(m) != which(mark)] + [mark]
        return self._apply_metadata_updates(self.long, core_id, {"at_odds": json.dumps(marks)})

    def cores_at_odds(self) -> list[dict[str, Any]]:
        """Every live core marked as at odds with a fact: the row, with its
        marks beside it as `at_odds`."""
        out: list[dict[str, Any]] = []
        for r in self.get_long_all():
            meta = r.get("metadata") or {}
            if not meta.get("at_odds") or meta.get("kind", "core") != "core" or meta.get("superseded_by"):
                continue
            marks = odds_in(meta)
            if marks:
                out.append({**r, "at_odds": marks})
        return out

    def settle_at_odds(self, core_id: str, fact: Optional[str] = None,
                       part: Optional[str] = None) -> list[dict[str, Any]]:
        """Drop a core's marks: all of them, or the ones against one fact
        ("store:project/key"), or the one about certain words of it (part).
        The marks that were dropped; empty when there were none to drop."""
        got = self.long.get(ids=[core_id], include=["metadatas"])
        if not got.get("ids"):
            return []
        marks = odds_in(dict(got["metadatas"][0] or {}) if got.get("metadatas") else {})
        gone = [m for m in marks if (fact is None or m.get("with") == fact) and (part is None or m.get("part") == part)]
        if not gone:
            return []
        left = [m for m in marks if m not in gone]
        # cleared, not dropped: taking a key off a long-term row means deleting and
        # adding the row again (_replace_metadata), and a mark is not worth that risk
        self._apply_metadata_updates(self.long, core_id, {"at_odds": json.dumps(left) if left else ""})
        return gone

    def aging_short(self, lifetime_seconds: float, within_seconds: float,
                    now: Optional[float] = None) -> list[dict[str, Any]]:
        """The short-terms that reach the end of their lifetime within
        within_seconds from now (already past it included), oldest first:
        what a sleep decides about, and the only ones it touches (design note, 22
        Oct 2026). Pinned ones are in the list - a pin never ages out, but
        at the end of its week it is promoted - and say so; ones a pending
        draft holds are not, and neither are ones held for a fact to be
        looked at (held_for_a_fact)."""
        now = time.time() if now is None else now
        held = self.held_short_ids() | {r["id"] for r in self.held_for_a_fact()}
        line = now + within_seconds - lifetime_seconds
        rows = [r for r in self.get_short_all(limit=None)
                if r["id"] not in held and float(r["metadata"].get("ts", now) or now) <= line]
        rows.sort(key=lambda r: float(r["metadata"].get("ts", 0) or 0))
        return rows

    def age_out_short(self, cutoff_seconds: float, keep_pruned: bool = True) -> int:
        """Archive-then-delete short-term entries older than cutoff that are
        not pinned and not held by a pending draft or draft. Returns how many."""
        rows = self.get_short_all(limit=None)
        now = time.time()
        held = self.held_short_ids() | {r["id"] for r in rows if (r.get("metadata") or {}).get("held_for")}
        stale = [r for r in rows
                 if not r["metadata"].get("pinned")
                 and r["id"] not in held
                 and (now - r["metadata"].get("ts", now)) > cutoff_seconds]
        if not stale:
            return 0
        if keep_pruned:
            self.archive_pruned(stale, {"aged_out": True})
        self.delete_short([r["id"] for r in stale])
        return len(stale)

    def retract_short(self, entry_id: str, reason: str) -> dict[str, Any]:
        """Take back a short-term I wrote: a duplicate, a mistake, a thing
        written in the wrong words. Not forget - nothing long-term is touched
        and no tombstone is needed - and not a scalpel: the entry goes to
        the pruned archive with the reason, readable by id for
        pruned_safety_days, then gone at the sweep. Only an entry no pending
        draft holds, and not a pinned one (unpin it first)."""
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("a retraction needs a reason")
        rows = _zip_get(self.short.get(ids=[entry_id], include=["documents", "metadatas"]), None)
        if not rows:
            where = (self.get_by_id(entry_id) or {}).get("tier")
            raise ValueError(f"'{entry_id}' is not in short-term" +
                             (f" (it is {where}; a long-term memory goes through forget)" if where else ""))
        row = rows[0]
        if row["metadata"].get("pinned"):
            raise ValueError(f"'{entry_id}' is pinned; unpin it before retracting it")
        if entry_id in self.held_short_ids():
            raise ValueError(f"'{entry_id}' is held by a pending draft; decide it there")
        self.archive_pruned([row], {"retracted": reason[:500], "retracted_at": time.time()})
        self.delete_short([entry_id])
        return {"id": entry_id, "content": row["content"], "retracted": reason[:500]}

    def maintain_near(self) -> dict[str, int]:
        """Completed intents become a long-term record and leave near;
        expired ones are dropped."""
        rows = self.get_near_all()
        now = time.time()
        expired_ids: list[str] = []
        completed_ids: list[str] = []
        for r in rows:
            meta = r["metadata"]
            if meta.get("completed"):
                self.add_long(LongTermEntry(
                    content=f"Completed intent: {r['content']}",
                    topic="completed_intents", evidence_count=1,
                    source=Source.CONSOLIDATOR,
                    extra={"eidetic": self.eidetic_in(meta)} if self.eidetic_in(meta) else {}))
                completed_ids.append(r["id"])
                continue
            exp = meta.get("expires_at")
            if isinstance(exp, (int, float)) and exp > 0 and now > exp:
                expired_ids.append(r["id"])
        if completed_ids:
            self.delete_near(completed_ids)
        if expired_ids:
            self.delete_near(expired_ids)
        return {"expired": len(expired_ids), "completed_promoted": len(completed_ids)}


def _zip_get(res: dict[str, Any], limit: Optional[int]) -> list[dict[str, Any]]:
    """Turn a chroma .get() result into a list of {id, content, metadata}
    dicts, decoding any JSON-encoded metadata values back to lists/dicts."""
    ids = res.get("ids", []) or []
    docs = res.get("documents", []) or []
    metas = res.get("metadatas", []) or []
    rows: list[dict[str, Any]] = []
    for i in range(len(ids)):
        meta = {k: _maybe_json(v) for k, v in (metas[i] or {}).items()}
        rows.append({
            "id": ids[i],
            "content": docs[i] if i < len(docs) else "",
            "metadata": meta,
        })
        if limit and len(rows) >= limit:
            break
    return rows
