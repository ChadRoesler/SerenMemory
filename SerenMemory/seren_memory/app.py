"""
seren_memory.app
════════════════════════════════════════════════════════════════════════

The FastAPI application. Wires the store, routes and optional bearer auth.
Consolidation is not done here: SerenHippocampus reads short-terms, submits
drafts to /drafts, and Memory applies what the main model approves. The
in-process consolidator that used to run in this process was retired on
25 Sept 2026, once a hippocampus had slept against a real store.

ENDPOINTS:
    GET  /                      - service info + tier counts
    GET  /health                - liveness
    POST /short                 - add working memory       (free write)
    GET  /short                 - list                     (debug)
    DELETE /short/{id}          - remove                   (free)
    POST /near                  - add open loop            (free write)
    GET  /near                  - list                     (debug)
    GET  /near/due              - what is due: by trigger, not similarity
    POST /near/{id}/complete    - mark intent done
    DELETE /near/{id}           - abandon intent           (free)
    GET  /long                  - list                     (read-open)
    POST /long/{id}/forget      - retire flag; the hippocampus purges it on
                                  its next tick (no user delete, by design)
    POST /search                - unified ranked recall
    POST /by_topic              - association recall (exact topic-tag match, not similarity)
    POST /brief                 - submit a daily brief (opens the hippocampus's next sleep)
    GET  /brief                 - list recent briefs (debug / viewer)
    POST /short/{id}/preserve   - mark for verbatim promotion (next cycle)
    POST /short/{id}/release    - take that mark back off
    POST /short/{id}/promote    - immediate verbatim promotion (skip cycle)
    POST /drafts, GET /drafts, GET /drafts/{id}, GET /drafts/{id}/chain,
    POST /drafts/{id}/review, POST /drafts/{id}/close
                                - the hippocampus's drafts, reviewed per operation
                                  (/drafts/* answers too, a deprecated alias)
    POST /long/{id}/purge       - execute a purge with the cascade; GET /tombstones
    POST /tidy                  - the mechanical steps of a sleep, for the hippocampus
    POST /memory/{id}/eidetic, GET /memory/{id}/eidetic/{digest}
                                - keep a picture with an entry; its bytes
    GET  /eidetic               - every picture once, with what it is attached to
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager, AsyncExitStack
from typing import Optional

from fastapi import FastAPI, Body, Request, HTTPException
from fastapi.responses import JSONResponse, HTMLResponse, StreamingResponse

from .config import MemoryConfig, load_config
from .collections import MemoryStore
from .models.schemas import DailyBrief, EideticCreate
from .routes import short as short_routes
from .routes import near as near_routes
from .routes import long as long_routes
from .routes import search as search_routes
from .routes import drafts as draft_routes
from .routes import tidy as tidy_routes
from .routes import audit as audit_routes

from seren_meninges import get_version
from seren_meninges.updates import updates_payload
from seren_meninges.auth import bearer_auth_middleware
from seren_meninges.viewer import render_from_dir
from seren_sinew.request_log import RequestLoggingMiddleware

# Reported version via the shared helper: the installed wheel's setuptools-scm
# metadata, falling back to the package __version__ for an editable/dev checkout
# where dist metadata may be absent. get_version never raises - a bad lookup
# yields the fallback, not a startup crash.
from . import __version__ as _fallback_version
APP_VERSION = get_version("seren-memory", fallback=_fallback_version)


def safe_mode_middleware(safe_mode_state: dict, allowed_paths: tuple):
    """Memory-only middleware: the embedder-mismatch 503 gate.

    When the store's vector space doesn't match the configured model,
    safe_mode_state["active"] is True and every path OUTSIDE allowed_paths gets a
    503 + the marker the Halls migration modal keys off. This is the one piece
    that can't fold into the shared bearer auth - it's Memory's own concern - so
    it's its own middleware, mounted OUTSIDE bearer (a safe-mode 503 should win
    over a 401: "we're migrating", not "wrong token", when the store is gated).
    Returns a class for app.add_middleware(...), mirroring
    seren_meninges.auth.bearer_auth_middleware.
    """
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request

    class _SafeMode(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            if safe_mode_state["active"] and request.url.path not in allowed_paths:
                return JSONResponse(
                    {"error": "safe_mode",
                     "reason": "embedder_mismatch",
                     "detail": "store embedder changed; migrate or revert via /viewer"},
                    status_code=503)
            return await call_next(request)

    return _SafeMode


def create_app(config: MemoryConfig | None = None, embedding_function=None,
               _allow_store_reset: bool = False,
               embedder_mismatch: dict | None = None,
               config_path: str | None = None) -> FastAPI:
    cfg = config or load_config()
    # Resolve the inbound bearer ONCE at startup (resolve_bearer may hit the OS
    # keyring; per-request would be slow). Shared resolver, same as the rest of
    # the family; the combined middleware below reads this cached value.
    bearer = cfg.server.resolve_bearer()
    # Safe-mode: set when the startup guard found the store was built with a
    # different embedder than the config asks for. While set, memory read/write
    # routes are blocked (they'd touch an incompatible vector space); only the
    # viewer, health, and /migrate/* control endpoints are reachable.
    from .embedder import MigrationProgress
    _safe_mode = {"active": embedder_mismatch is not None,
                  "mismatch": embedder_mismatch}
    _migration_progress = MigrationProgress()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # -- Startup --
        app.state.config = cfg
        app.state._safe_mode = _safe_mode
        app.state._migration_progress = _migration_progress
        # "is there a newer seren-memory" checker. Always constructed - the
        # UpdateChecker itself degrades to status="unavailable" if the
        # [updates] extra (httpx + packaging) isn't installed, so there is
        # no need to probe for the extra here. Leaving app.state.updates
        # unset is what makes updates_payload() report "unavailable" even
        # when the extra IS installed, since it treats a None checker as
        # "never wired up" rather than "not installed".
        from seren_meninges.updates import UpdateChecker
        app.state.updates = UpdateChecker(
            "seren-memory",
            enabled=cfg.updates.enabled,
            index_url=cfg.updates.index_url,
            ttl_seconds=cfg.updates.check_interval_hours * 3600,
            allow_prerelease=cfg.updates.allow_prerelease,
            fallback_version=_fallback_version,
        )
        if _safe_mode["active"]:
            # Mismatch: do NOT build the store (would embed under the wrong
            # model against existing data). Come up reachable-but-gated so the
            # Halls migration modal can drive the fix.
            app.state.store = None
            print("[seren-memory] SAFE-MODE active (embedder mismatch); "
                  "memory ops disabled until migration or revert.")
            yield
            print("[seren-memory] shut down (safe-mode)")
            return
        from .restore import eidetic_store
        store = MemoryStore(cfg, embedding_function=embedding_function,
                            _allow_reset=_allow_store_reset, eidetic=eidetic_store(cfg))
        app.state.store = store
        # The word lane (seren_memory.words): the store's config says whether
        # it is on, every time a store is served; a mode it does not know stops
        # the start with the reason.
        from . import ranking as _ranking
        _ranking.configure(words={"weight": cfg.storage.words_weight, "mode": cfg.storage.words_mode})
        # A restore leaves the tombstones it must replay; nothing pending is
        # the usual case and costs one missing-file check.
        from .restore import replay_tombstones
        replay_tombstones(cfg, store)
        print(f"[seren-memory] store ready at {cfg.resolved_persist_dir()}")
        print(f"[seren-memory] tiers: {store.counts()}")

        # Snapshots, on this service's own schedule (seren_sinew.stores).
        _snap_task = None
        if app.state.stores is not None and cfg.backup.every_hours > 0:
            import asyncio
            from seren_sinew.stores import snapshot_loop
            _snap_task = asyncio.create_task(snapshot_loop(lambda: app.state.stores, cfg.backup.every_hours))
            print(f"[seren-memory] snapshots every {cfg.backup.every_hours:g}h into {app.state.stores.root}")

        # -- Optional MCP server --
        # Mounted ONLY if the [mcp] extras are installed. The import is
        # inside the try block so a missing `mcp` package falls back to
        # pure-HTTP mode without crashing startup. One install option
        # (`pip install seren-memory[mcp]`) enables the MCP route at /mcp
        # alongside the existing HTTP API - same process, same port, same
        # config, one sec-approval surface.
        try:
            from .mcp.server import mount_mcp_routes
            mcp_server = mount_mcp_routes(app)
        except ImportError as exc:
            # `mcp` package not installed - pure HTTP mode. Quiet by
            # design: this is the default install path, not an error.
            mcp_server = None
            print(f"[seren-memory] MCP extras not installed; HTTP-only mode ({exc})")
        except Exception as exc:  # noqa: BLE001
            # SDK installed but mount failed (version drift, transport
            # mismatch, etc.) - log loudly but don't crash the service.
            # HTTP API stays up; operator can investigate.
            mcp_server = None
            print(f"[seren-memory] MCP mount failed: {exc!r} - continuing without MCP")

        # -- Run the MCP session manager's task group (Bug 2 fix) --
        # The streamable-HTTP transport keeps its anyio task group alive in
        # session_manager.run(); without entering it here every MCP request
        # 500s with "Task group is not initialized". A mounted sub-app's own
        # lifespan does NOT fire under Starlette, so this is the only place
        # it can live. AsyncExitStack makes HTTP-only mode (mcp_server is
        # None) a clean no-op - we enter nothing and just yield.
        async with AsyncExitStack() as _mcp_stack:
            session_manager = getattr(mcp_server, "session_manager", None)
            if session_manager is not None:
                await _mcp_stack.enter_async_context(session_manager.run())
                print("[seren-memory] MCP session manager running")
            yield

        # -- Shutdown --
        if _snap_task is not None:
            _snap_task.cancel()
        # Release the ChromaDB client so SQLite handles are closed cleanly.
        try:
            app.state.store.close()
        except Exception:  # noqa: BLE001
            pass
        print("[seren-memory] shut down")

    app = FastAPI(
        title="SerenMemory",
        description="Three-tier LLM memory with consolidation for Seren. The right brain - episodic, time-tiered, dreaming the durable out of the fleeting. The Halls of Memory.",
        version=APP_VERSION,
        lifespan=lifespan,
    )

    # -- Auth + safe-mode + logging stack --
    # Stack, outer->inner: logging -> safe-mode -> bearer -> routes. Register
    # inner-first (Starlette mounts LIFO): bearer, then safe-mode, then logging,
    # so a safe-mode 503 fires before bearer can 401, and logging wraps it all.
    #
    # Bearer is now FOLDED into the family - the constant-time compare + public-
    # paths policy live in SerenMeninges so all four services enforce auth
    # identically (a fix lands everywhere). The Meninges default public set is
    # exactly Memory's ({"/", "/health", "/viewer"}), so no override is needed.
    # The ONE Memory-specific concern - the embedder safe-mode 503 gate - can't
    # fold in, so it's its own middleware mounted OUTSIDE bearer (so "we're
    # migrating" / 503 wins over "wrong token" / 401 when the store is gated).
    _SAFE_MODE_ALLOWED = (
        "/", "/health", "/viewer",
        "/migrate/status", "/migrate/accept", "/migrate/deny", "/migrate/restart",
    )
    app.add_middleware(bearer_auth_middleware(bearer))                        # inner
    app.add_middleware(safe_mode_middleware(_safe_mode, _SAFE_MODE_ALLOWED))  # middle
    app.add_middleware(                                                       # outer
        RequestLoggingMiddleware,
        service_name="seren-memory",
        env_prefix="SEREN_MEMORY",
    )

    # -- Info routes --
    @app.get("/")
    async def root(request: Request):
        if _safe_mode["active"]:
            mm = _safe_mode["mismatch"] or {}
            return JSONResponse({
                "service": "SerenMemory",
                "version": APP_VERSION,
                "safe_mode": True,
                "mismatch": mm,
            }, status_code=503)
        store = request.app.state.store
        return {
            "service": "SerenMemory",
            "version": APP_VERSION,
            "tiers": store.counts(),
            # the pictures kept with entries: how many rows name one, and the
            # folder's size. A count and a size - the viewer's overview stat.
            "eidetic": store.eidetic_totals(),
            "embedding_model": cfg.storage.embedding_model or "all-MiniLM-L6-v2 (default)",
            # Consolidation is SerenHippocampus's; this process only applies
            # the drafts the main model approves.
            "consolidation": "seren-hippocampus",
            "updates": await updates_payload(
                getattr(request.app.state, "updates", None),
                distribution="seren-memory", installed=APP_VERSION),
        }

    # -- What this service keeps, and snapshots of it (seren_sinew.stores) --
    # Declared here so the routes exist even in safe-mode: a snapshot of the
    # raw store is exactly what you want before an embedder migration.
    from seren_sinew.stores import Store, StoreKeeper, add_store_routes

    def _memory_export() -> dict:
        """Text and metadata, tier by tier: readable, and independent of the
        embedder - the vectors are derived and any embedder can rebuild them."""
        store = getattr(app.state, "store", None)
        if store is None:
            return {}
        out = {}
        for name in ("short", "near", "long", "briefs", "pruned", "drafts"):
            col = getattr(store, name, None)
            if col is None:
                continue
            got = col.get(include=["documents", "metadatas"])
            out[f"{name}.jsonl"] = [
                {"id": i, "content": d, "metadata": m}
                for i, d, m in zip(got.get("ids") or [], got.get("documents") or [], got.get("metadatas") or [])]
        out["tombstones.jsonl"] = store.list_tombstones()
        return out

    def _memory_extra() -> dict:
        store = getattr(app.state, "store", None)
        # the name, not None: a snapshot has to say which embedder built its vectors
        return {"version": APP_VERSION, "embedder": cfg.storage.embedding_model or "all-MiniLM-L6-v2 (default)",
                "counts": store.counts() if store is not None else None,
                "eidetic": store.eidetic_totals() if store is not None else None,
                "safe_mode": bool(_safe_mode["active"])}

    def _memory_check(restored, manifest, snapshot_dir) -> dict:
        """A rehearsal's look at a restored COPY (seren_sinew.stores
        rehearse_restore): open it as a MemoryStore, count every tier against
        the manifest and the export, replay the tombstones the LIVE store has
        on the copy (what a purge removed since the snapshot must not come
        back), and ask it one question so the vector index is read. The live
        store is only read for its tombstone list."""
        from seren_sinew.blobs import BlobStore

        from .collections import MemoryStore
        live = getattr(app.state, "store", None)
        ef = embedding_function or getattr(getattr(live, "long", None), "_embedding_function", None)
        cfg2 = cfg.model_copy(deep=True)
        cfg2.storage.persist_dir = str(restored["memory"])
        st = MemoryStore(cfg2, embedding_function=ef, _allow_reset=True,
                         eidetic=BlobStore(restored["eidetic"]) if "eidetic" in restored else None)
        problems: list[str] = []
        try:
            counts = st.counts()
            named = st.referenced_digests()
            lost = [d for d in named if st.eidetic is None or not st.eidetic.has(d)]
            if lost:
                problems.append(f"{len(lost)} of the {len(named)} eidetic picture(s) the entries name are not in the copy")
            for name, n in (manifest.get("exports") or {}).items():
                tier = name.removesuffix(".jsonl")
                if tier in counts and counts[tier] != n:
                    problems.append(f"{tier}: the export has {n} rows, the restored store holds {counts[tier]}")
            tombs = live.list_tombstones() if live is not None else st.list_tombstones()
            replayed = []
            for t in tombs:
                tid = str(t.get("id") or "")
                if tid and st._long_row(tid) is not None:
                    st.purge_long(tid, "rehearsal: replaying a tombstone", purge_backups=False)
                    replayed.append(tid)
            after = st.counts()
            search = "nothing in long-term to ask"
            if after.get("long"):
                got = st.long.query(query_texts=["rehearsal"], n_results=1, include=[])
                search = "ok" if (got.get("ids") or [[]])[0] else "no answer"
                if search != "ok":
                    problems.append("the restored long-term index did not answer a query")
            return {"counts": counts, "tombstones_known": len(tombs), "tombstones_replayed": replayed,
                    "after_replay": after, "search": search, "problems": problems}
        finally:
            client = getattr(st, "_client", None)
            st.close()
            try:                                            # chroma keeps the copy's files open until its client is closed
                client.close()
            except Exception:  # noqa: BLE001 - an older chroma: the scratch is swept at the next rehearsal
                pass

    from .restore import declared_stores
    app.state.stores = StoreKeeper(
        "seren-memory", lambda: declared_stores(cfg),
        cfg.resolved_backup_dir(), export=_memory_export, extra=_memory_extra, check=_memory_check,
        keep_daily=cfg.backup.keep_daily, keep_weekly=cfg.backup.keep_weekly, compress=cfg.backup.compress,
        log=lambda m: print(f"[seren-memory] {m}")) if cfg.backup.enabled else None
    add_store_routes(app, lambda: app.state.stores)

    @app.get("/health")
    async def health():
        # features: what a client may rely on that an older Memory lacks. The
        # hippocampus reads it before sending target_op - an older Memory would
        # drop the field and refuse the whole draft ("needs target_core_id").
        return {"ok": True, "ts": time.time(),
                "features": ["target_op", "restate_guard", "redraft_of", "terminal_edits", "edited_sources",
                             "kept_episodes", "retell",
                             # 22 Oct 2026: the sleep touches only what is aging
                             "aging", "age_out", "support_keeps_episode", "replace_lifecycle",
                             "shared_satellites",
                             # 23 Oct 2026: a satellite can be linked to, or come off, a core after it lands
                             "relink",
                             # 23 Oct 2026: pruned says why, a denied op says where it went, a short-term can be taken back
                             "consumed_by", "redrafted_in", "retract", "prompt_echo_guard", "fold", "review_note",
                             # 23 Oct 2026: the Map - long-term as a constellation
                             "map",
                             # 30 Oct 2026: low core orbit - a short marks the cores it sits near, lifts them
                             # in recall, is re-tested on a supersede and released on a forget
                             "orbit",
                             # 8 Nov 2026: satellite promotion and the recall ledger behind it
                             "promote", "satellite_hits",
                             # 17 Dec 2026: a draft can ask a question about a memory and a fact (check), a
                             # memory newer than a fact it disagrees with is held from aging out, and a
                             # search can be asked not to count in the recall ledger (count: false)
                             "check_ops", "holds", "quiet_search",
                             # 18 Dec 2026: a check can ask about a core; "different" marks the core as at
                             # odds with the fact (GET /long/at-odds), and nothing is held
                             "core_checks",
                             # 20 Dec 2026: a check's answer can say what its label rests on (basis),
                             # kept beside the label for the small model to learn the why from
                             "check_basis",
                             # 22 Dec 2026: and every answer has to say it (a bare approve too)
                             "check_basis_required"]}

    # -- The Halls viewer --
    # Serves the introspection UI same-origin. This isn't just a debug tool -
    # it's the window into the consolidator: are memories clustering sensibly,
    # is near-term filling with stale loops, did a fact actually supersede the
    # old one. Serving it FROM the memory service (rather than opening the
    # file:// directly) also kills the CORS problem - the viewer's fetch calls
    # are same-origin, so the browser doesn't block them.
    @app.get("/viewer")
    async def viewer():
        # The Halls - coral UI, per-tier palette, the draft-review surface and
        # the embedder safe-mode migration modal. Snaps the leaf fragment files
        # in viewer/ui/ onto the shared SerenMeninges baseplate. Public route
        # (the HTML needs no auth); its API calls carry the token. /viewer stays
        # reachable in safe-mode so the migration modal can drive the fix.
        from pathlib import Path
        html = render_from_dir(
            Path(__file__).resolve().parent / "viewer" / "ui",
            title="SerenMemory",
            brand="Seren<b>Memory</b> · Halls of Memory",
            subtitle=f"v{APP_VERSION} · episodic, consolidated, gated",
            accent="#ff6e8a",
        )
        return HTMLResponse(html)

    # The Map's 3D library (3d-force-graph 1.80.0, MIT, vendored: the Halls
    # work on a LAN with no internet). Under /viewer/, so public like the page
    # itself (Meninges treats /viewer/... as public): it is a library, no data.
    _VENDOR = {"3d-force-graph.min.js"}

    @app.get("/viewer/vendor/{name}")
    async def viewer_vendor(name: str):
        from pathlib import Path
        from fastapi.responses import FileResponse
        if name not in _VENDOR:
            raise HTTPException(404, "no such file")
        return FileResponse(Path(__file__).resolve().parent / "viewer" / "vendor" / name,
                            media_type="text/javascript", headers={"Cache-Control": "private, max-age=86400"})

    # -- Brief submission --
    @app.post("/brief")
    async def submit_brief(request: Request, brief: DailyBrief = Body(...)):
        """Submit a daily brief. The main model calls this at the end of a
        cycle. The consolidator reads the latest brief to steer its next
        run. The brief is also itself a long-term candidate (a record of
        'what we worked on')."""
        store = request.app.state.store
        saved = store.add_brief(brief)
        return {"ok": True, "id": saved.id}

    @app.get("/brief")
    async def list_briefs(request: Request, limit: int = 20, include_consumed: bool = False):
        """The open briefs, newest first - what the hippocampus's check sees.
        A brief is the gate of a sleep: one arrives, a sleep drafts on it, and
        it is consumed once that draft's chain has landed. include_consumed
        is the steering history for the Halls viewer."""
        store = request.app.state.store
        rows = store.get_recent_briefs(limit=limit, include_consumed=include_consumed)
        return {"entries": rows, "count": len(rows)}

    @app.post("/brief/{brief_id}/consume")
    async def consume_brief(request: Request, brief_id: str, body: Optional[dict] = Body(None)):
        """Retire a brief after the sleep it steered has landed. The
        hippocampus calls this when it culls; the brief stays as history."""
        store = request.app.state.store
        if store.get_brief(brief_id) is None:
            raise HTTPException(404, f"no brief '{brief_id}'")
        store.consume_brief(brief_id, draft_id=(body or {}).get("draft_id") or (body or {}).get("docket_id"))
        return {"ok": True, "consumed": brief_id}

    # -- Short-term agency endpoints (preserve_verbatim + promote_memory) --
    @app.post("/short/{entry_id}/preserve")
    async def preserve_short_verbatim(request: Request, entry_id: str):
        """Mark a short-term entry to be promoted VERBATIM (no synthesis,
        no fusion) on the next consolidator cycle. Also pins it so it
        survives aging until the cycle runs. Returns 404 if not found."""
        store = request.app.state.store
        ok = store.update_short_metadata(entry_id, {"verbatim": True, "pinned": True})
        if not ok:
            raise HTTPException(
                status_code=404,
                detail=f"short-term entry '{entry_id}' not found")
        return {"ok": True, "id": entry_id, "verbatim": True, "pinned": True}

    @app.post("/short/{entry_id}/release")
    async def release_short_verbatim(request: Request, entry_id: str):
        """Take the verbatim mark back off a short-term entry: the next sleep
        treats it like any other memory. The pin that came with the mark goes
        too, unless ?keep_pinned=true. 404 if not found, 409 if it is not
        marked. Short-term is free read/write; this is not a long-term edit."""
        store = request.app.state.store
        row = store.get_by_id(entry_id)
        if row is None or row.get("tier") != "short":
            raise HTTPException(status_code=404, detail=f"short-term entry '{entry_id}' not found")
        if not (row.get("metadata") or {}).get("verbatim"):
            raise HTTPException(status_code=409, detail=f"short-term entry '{entry_id}' is not marked verbatim")
        keep = str(request.query_params.get("keep_pinned", "")).lower() in ("1", "true", "yes")
        store.update_short_metadata(entry_id, {"verbatim": None, **({} if keep else {"pinned": None})})
        return {"ok": True, "id": entry_id, "verbatim": False, "pinned": bool(keep)}

    @app.post("/short/{entry_id}/promote")
    async def promote_short_immediately(request: Request, entry_id: str):
        """Immediately move a short-term entry to long-term verbatim,
        bypassing the consolidator cycle entirely. The 'I know this is
        durable, don't make me wait' override. Returns 404 if not found, and
        409 while a draft holds the entry: a memory under review lands by its
        verdict there, not around it (see DraftMixin.shorts_under_review)."""
        store = request.app.state.store
        held = store.shorts_under_review().get(entry_id)
        if held:
            raise HTTPException(
                status_code=409,
                detail=f"short-term entry '{entry_id}' is under review in draft {held}: approve or deny its "
                       f"operation there. A memory in review is promoted by the review, not around it.")
        long_id = store.promote_short_to_long(entry_id)
        if long_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"short-term entry '{entry_id}' not found")
        return {"ok": True, "long_term_id": long_id, "removed_short_id": entry_id}

    # -- Migration control (drives the Halls 'embedder changed' modal) --
    @app.get("/migrate/status")
    async def migrate_status(request: Request):
        """Current safe-mode + migration progress. The modal polls this for
        the loading bar and to know when to redirect back to the Halls.
        `supervised` tells the UI whether the restart button can actually
        bounce the service or should show manual instructions instead."""
        from ._supervised import detect_supervised
        return {
            "safe_mode": _safe_mode["active"],
            "mismatch": _safe_mode["mismatch"],
            "migration": _migration_progress.snapshot(),
            "supervised": detect_supervised()["supervised"],
        }

    @app.post("/migrate/accept")
    async def migrate_accept(request: Request):
        """Accept: re-embed the store into a NEW persist_dir under the
        configured model, on a background thread. Old dir is left as rollback.
        On success the operator restarts pointed at the new dir (the response
        tells them where). 409 if not in safe-mode or already running."""
        import asyncio
        from pathlib import Path
        from .embedder import migrate_store, MigrationProgress
        if not _safe_mode["active"]:
            raise HTTPException(409, "not in safe-mode; nothing to migrate")
        if _migration_progress.state == "running":
            raise HTTPException(409, "migration already running")

        mm = _safe_mode["mismatch"] or {}
        live_dir = cfg.resolved_persist_dir()

        coll_names = {
            "short_collection": cfg.storage.short_collection,
            "near_collection": cfg.storage.near_collection,
            "long_collection": cfg.storage.long_collection,
            "brief_collection": cfg.storage.brief_collection,
            "draft_collection": cfg.storage.draft_collection,
        }

        # Reset progress and run migrate_store off the event loop. IN-PLACE:
        # migrate_store re-embeds the LIVE dir (no path change) and keeps a
        # timestamped backup as rollback. Args are POSITIONAL and must match
        # embedder.migrate_store(persist_dir, old_model, new_model,
        # collection_names, progress[, device]).
        prog = app.state._migration_progress
        prog.__init__()  # reset to idle
        asyncio.get_event_loop().run_in_executor(
            None, migrate_store,
            live_dir,                              # persist_dir (live, in place)
            mm.get("stamped_model") or None,       # old_model
            mm.get("configured_model") or None,    # new_model
            coll_names,                            # collection_names
            prog)                                  # progress
        return {"ok": True, "started": True,
                "note": "Migration running in place (live store re-embedded, "
                        "timestamped backup kept). Poll /migrate/status; when "
                        "done, restart to load the migrated store."}

    @app.post("/migrate/deny")
    async def migrate_deny(request: Request):
        """Deny: revert the config's embedding_model back to the stamped value
        so the mismatch is resolved permanently, then ask the operator to
        restart. We rewrite the yaml if we know its path; otherwise we return
        the value to set. 409 if not in safe-mode."""
        import yaml
        from pathlib import Path
        if not _safe_mode["active"]:
            raise HTTPException(409, "not in safe-mode; nothing to revert")
        mm = _safe_mode["mismatch"] or {}
        stamped = mm.get("stamped_model") or ""
        target = stamped or None  # '' default -> null in yaml

        rewritten = False
        if config_path:
            p = Path(config_path).expanduser()
            if p.is_file():
                data = yaml.safe_load(p.read_text()) or {}
                data.setdefault("storage", {})
                data["storage"]["embedding_model"] = target
                p.write_text(yaml.safe_dump(data, default_flow_style=False,
                                            sort_keys=False))
                rewritten = True
        return {
            "ok": True,
            "reverted_to": target,
            "config_rewritten": rewritten,
            "detail": ("Config reverted; restart the service to resume normally."
                       if rewritten else
                       "No writable config path known; set storage.embedding_model "
                       f"to {target!r} yourself, then restart."),
        }

    @app.post("/migrate/restart")
    async def migrate_restart(request: Request):
        """Restart the service so a migrated/reverted store loads. GATED: only
        self-exits when we're confident a manager will bring us back (our
        SEREN_SUPERVISED flag, or systemd's INVOCATION_ID). Otherwise returns
        manual instructions - never kill a process with nothing to revive it.

        The exit is scheduled AFTER the response is sent (a background task on
        a short delay), so the HTTP call completes before the process goes.
        """
        from ._supervised import detect_supervised
        import os, sys, asyncio, platform

        sup = detect_supervised()
        if not sup["supervised"]:
            # Build a best-effort manual hint for the platform.
            if platform.system() == "Windows":
                hint = "Restart the SerenMemory service (e.g. `nssm restart SerenMemory`), or stop and re-run it."
            else:
                hint = "Restart the service: `sudo systemctl restart seren-memory` (or re-run however you started it)."
            return {
                "ok": True,
                "action": "manual_restart_required",
                "detail": "Migration is complete, but this process isn't under "
                          "a manager that auto-restarts it. Restart SerenMemory "
                          "yourself to load the migrated store.",
                "hint": hint,
                "signals": sup["signals"],
            }

        async def _exit_soon():
            # Let the response flush, then exit. The manager restarts us.
            await asyncio.sleep(0.5)
            # os._exit avoids running atexit/cleanup that could hang; the
            # manager's restart policy handles bringing us back fresh.
            os._exit(0)

        asyncio.create_task(_exit_soon())
        return {
            "ok": True,
            "action": "restarting",
            "detail": "Service is supervised; exiting now so the manager "
                      "restarts it with the migrated store.",
        }

    # -- Pointer dereference (hydrate one memory by id) --
    @app.get("/memory/{entry_id}")
    async def get_memory(request: Request, entry_id: str):
        """Hydrate a single memory by id across the recall tiers. The
        dereference for a pointer handed back by /search: search gives you
        the id, this returns the whole entry (content + metadata + which
        tier it lives in) so an idea can be inspected closer or its
        surrounding context pulled, instead of re-searching. 404 if no
        recall tier holds that id. Read-only; gated in safe-mode like any
        recall."""
        store = request.app.state.store
        row = store.get_by_id(entry_id)
        if row is None:
            raise HTTPException(404, f"no memory '{entry_id}' in short/near/long")
        return {"ok": True, **row}

    # -- Eidetic: pictures kept with entries (seren_sinew.blobs) --
    @app.post("/memory/{entry_id}/eidetic")
    async def keep_with_memory(request: Request, entry_id: str, body: EideticCreate = Body(...)):
        """Keep a picture with an entry in short, near or long. `source` is a
        path or URL under eidetic.sources. 404 with no such entry, 400 when
        it may not be taken from there or is not something Memory keeps."""
        from seren_sinew.blobs import BlobStoreFull, BlobTooLarge, SourceRefused, fetch
        store = request.app.state.store
        ks = request.app.state.config.eidetic
        try:
            data = await asyncio.to_thread(fetch, body.source, ks.sources, ks.max_bytes)
            k = await asyncio.to_thread(store.keep_with, entry_id, data, body.caption, body.source)
        except (SourceRefused, BlobTooLarge, BlobStoreFull, ValueError) as e:
            raise HTTPException(400, str(e))
        if k is None:
            raise HTTPException(404, f"no memory '{entry_id}' in short/near/long")
        return {"ok": True, "id": entry_id, "eidetic": k}

    @app.get("/eidetic")
    async def eidetic_gallery(request: Request, include_pruned: bool = False, limit: int = 200, offset: int = 0):
        """Every picture kept, once each, newest first, with what it is attached
        to: the viewer's Eidetic hall. The words come back like any listing
        route's; the bytes stay behind GET /memory/{id}/eidetic/{digest}, which
        each picture's `via` names. include_pruned brings the archive's in."""
        store = request.app.state.store
        pics = await asyncio.to_thread(store.eidetic_gallery, include_pruned)
        limit, offset = max(1, min(int(limit), 1000)), max(0, int(offset))
        return {"ok": True, "enabled": store.eidetic is not None, "count": len(pics),
                "bytes": store.eidetic.total_bytes() if store.eidetic is not None else 0,
                "pictures": pics[offset:offset + limit]}

    @app.get("/memory/{entry_id}/eidetic/{digest}")
    async def get_eidetic(request: Request, entry_id: str, digest: str):
        """One picture's bytes, served as what they are and nothing more:
        nosniff, a sandbox CSP, inline under the picture's own name. Only
        through an entry that keeps it."""
        got = request.app.state.store.open_eidetic(entry_id, digest)
        if got is None:
            raise HTTPException(404, f"no eidetic '{digest}' on memory '{entry_id}'")
        k, fh = got

        def body():
            with fh:
                while chunk := fh.read(1 << 20):
                    yield chunk
        return StreamingResponse(body(), media_type=k.get("mime") or "application/octet-stream", headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src data:; media-src data:",
            "Content-Disposition": f'inline; filename="{k.get("file", digest)}"',
            "Content-Length": str(k.get("bytes", "")), "Cache-Control": "private, max-age=86400"})

    @app.delete("/memory/{entry_id}/eidetic/{digest}")
    async def drop_from_memory(request: Request, entry_id: str, digest: str):
        if not request.app.state.store.drop_from(entry_id, digest):
            raise HTTPException(404, f"no eidetic '{digest}' on memory '{entry_id}'")
        return {"ok": True, "id": entry_id, "digest": digest, "dropped": True}

    # -- Distill reconcile (re-embed existing entries onto the distilled key) --
    @app.post("/reconcile/distill")
    async def reconcile_distill(request: Request, apply: bool = False):
        """Re-embed existing short+long entries onto the distilled retrieval key
        (see MemoryStore.reconcile_distill_keys). The retroactive half of
        distill: add_short/add_long embed a topic-anchored key for NEW writes;
        this fixes entries written before that landed so old blobs stop out-
        cosining one-line facts. Lossless (only the vector changes; documents +
        metadata untouched), idempotent, same embedder. DRY-RUN by default -
        POST ?apply=true to commit. Take a persist_dir backup first; the op is
        non-destructive but backup is cheap insurance. Runs in-process (off the
        event loop) so there's no dual-client conflict with the live service."""
        store = request.app.state.store
        report = await asyncio.to_thread(
            store.reconcile_distill_keys, dry_run=not apply)
        return {"ok": True, **report}

    # -- Tier routes --
    app.include_router(short_routes.router)
    app.include_router(near_routes.router)
    app.include_router(long_routes.router)
    app.include_router(search_routes.router)
    app.include_router(draft_routes.router, prefix="/drafts")
    app.include_router(draft_routes.router, prefix="/dockets", deprecated=True, include_in_schema=False)
    app.include_router(tidy_routes.router)
    app.include_router(audit_routes.router)

    @app.get("/tombstones")
    async def tombstones(request: Request):
        """What has been purged: id, kind, reason, time, and what the
        cascade removed. Never the content."""
        rows = request.app.state.store.list_tombstones()
        return {"count": len(rows), "entries": rows}

    return app