"""
seren_memory.config
════════════════════════════════════════════════════════════════════════

Loads seren-memory.yaml into a typed config object. Env vars override
file values (handy for Docker / systemd where you don't want to bake
secrets into a file).

Resolution order (later wins):
    1. Defaults (in this file)
    2. seren-memory.yaml (path from --config or ./seren-memory.yaml)
    3. Environment variables (SEREN_MEMORY_*)
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Optional, Union

import yaml
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


class ServerConfig(BaseModel):
    # Loopback, like every Seren service since seren-meninges 2.3.0. The yaml
    # path goes through the shared `ServerConfig.from_dict` in load_config, so
    # the fallback rule (empty or null host -> this default, explicit host ->
    # honoured) is the family's, not a second copy of it. This default is for
    # a MemoryConfig built in code with no yaml at all.
    host: str = "127.0.0.1"
    port: int = 7420  # distinct from Seren's other ports; "memory" has no
                      # cute base-36 derivation, just a free port that's easy
                      # to remember and unlikely to collide.
    # Token POINTERS - config holds a pointer to the secret, not (ideally) the
    # secret itself. Precedence inline > keyring > env (see resolve_bearer);
    # empty across all three = no auth (dev / trusted LAN).
    bearer_token: str = ""           # inline literal (escape hatch / tests)
    bearer_token_env: str = ""       # NAME of an env var holding the token
    bearer_token_keyring: str = ""   # "service/username" into the OS keychain
    # The operator's written consent to an open bind with no token; without it
    # host beyond loopback + no token refuses to start at boot. See
    # seren_meninges.exposure. Filled from the yaml through the shared block.
    allow_open_lan: bool = False

    def resolve_bearer(self) -> str:
        """The token this service requires of callers ("" == open), resolved
        through SerenMeninges so every Seren service does it identically:
        inline literal, OS keychain, or an env var - first present wins."""
        from seren_meninges import resolve_token
        return resolve_token(
            inline=self.bearer_token or None,
            keyring_ref=self.bearer_token_keyring or None,
            env_var=self.bearer_token_env or None,
        )


class StorageConfig(BaseModel):
    # Where chroma persists. Each tier is a collection inside this one store.
    persist_dir: str = "~/.seren-memory/chroma"

    # Collection names. Rarely need changing, but exposed for the rare case
    # of multiple memory instances sharing a store (don't do this, but you
    # could).
    short_collection: str = "seren_short"
    near_collection: str = "seren_near"
    long_collection: str = "seren_long"
    brief_collection: str = "seren_briefs"
    draft_collection: str = "seren_consolidator_drafts"

    # Embedding model. chroma's default is all-MiniLM-L6-v2 (downloaded on
    # first use, ~80MB, runs on CPU fine). Override if you want a different
    # one. None = chroma default.
    embedding_model: Optional[str] = None

    # THE WORD LANE (seren_memory.words). How much a match on the words of a
    # question counts beside a match on its meaning, 0..1. 0, the default, is
    # off: recall is ranked on meaning alone, exactly as before. Worth turning
    # on when the store is asked in names more than in sentences (a tool, a
    # file, a date): 0.5 is a fair place to start. The names are SerenLoci's
    # (storage.words_weight, storage.words_mode), so the two stores read
    # alike. words_mode: "flat", bm25 with no length penalty, the only one.
    words_weight: float = 0.0
    words_mode: str = "flat"


class LifetimeConfig(BaseModel):
    # ShortTerm entries older than this (seconds) are eligible to age out
    # during consolidation IF not promoted. 8 days default - a week plus
    # drift. Pinned entries ignore this.
    short_term_seconds: int = 8 * 24 * 3600  # 691200

    # NearTerm entries with no explicit expires_at that the consolidator
    # judges 'long unfulfilled' get reviewed after this. Not auto-deleted -
    # reviewed. 30 days default.
    near_term_review_seconds: int = 30 * 24 * 3600


class TlsConfig(BaseModel):
    # Opt-in: route Python's TLS through the OS trust store (via the
    # `truststore` package) instead of certifi's bundled CAs. The fix for a
    # corporate box behind a TLS-intercepting proxy (Zscaler/Netskope/corp
    # Palo Alto) whose root CA is in the OS store but NOT in certifi.
    #
    # Default OFF: a normal box uses certifi happily, and we don't change TLS
    # behavior for everyone to serve the corp case (same structural-opt-in
    # spirit as Margin's 127.0.0.1). Requires `pip install seren-memory[corp]`
    # to pull in truststore; the --corp installer flag sets this true for you.
    trust_system_store: bool = False


class ConsolidatorConfig(BaseModel):
    """What is left of the retired in-process consolidator's block.

    Consolidation moved to SerenHippocampus on 25 Sept 2026. `enabled` and
    `mode` are still accepted so existing configs load, and are ignored.
    `pruned_safety_days` is read by /tidy: before an aged-out short-term is
    deleted it is copied to the pruned collection for this many days as
    insurance; 0 = no safety net."""
    enabled: bool = False
    mode: str = "external"
    pruned_safety_days: int = 14

class UpdatesConfig(BaseModel):
    """\"Is there a newer seren-memory\" checking. Cosmetic, opt-outable.

    Needs seren-meninges[updates]. Without it the check reports
    status="unavailable" rather than silently reading as "you're current" -
    see seren_meninges/updates.py for why that distinction is load-bearing.
    """
    enabled: bool = True
    check_interval_hours: float = 6.0
    index_url: str = "https://pypi.org/pypi/{distribution}/json"
    allow_prerelease: bool = False


class BackupConfig(BaseModel):
    """Snapshots of what this service keeps (seren_sinew.stores): a copy of
    the store plus a plain export, taken on the service's own schedule so a
    standalone install is covered with nothing else running. GET /stores says
    what is kept; POST /stores/snapshot takes one now."""
    enabled: bool = True
    # Where snapshots go. Blank = a `backups` folder beside the store. Point
    # it at another disk: a copy on the same disk survives a bad migration or
    # a bug, not a dead disk.
    dir: str = ""
    # A snapshot whenever the newest is older than this. 0 = never on its own
    # (something else - a person, Lodestar - asks for them).
    every_hours: float = 24.0
    # The newest keep_daily are kept, then one a week for keep_weekly weeks.
    keep_daily: int = 14
    keep_weekly: int = 8
    # THE RESTORE. A snapshot folder (or its .tar.gz) to put back at startup,
    # and why. Only into an EMPTY store: a store that holds anything is never
    # overwritten, and the key is then passed by with a line in the log. There
    # is no route and no tool for this, on purpose - it is these two keys and
    # a restart. See seren_sinew.stores.restore_at_startup.
    restore_from: str = ""
    restore_reason: str = ""
    # How an archive is compressed when one is handed over: gz (default), xz
    # (smaller on the sqlite half; nothing on the vectors) or none.
    compress: str = "gz"


class EideticConfig(BaseModel):
    """Pictures (and clips, sounds, PDFs) kept WITH memories, in a folder
    beside the store (seren_sinew.blobs). A picture can BE the episode -
    "I drew this at 3 a.m." - with the words as its caption; it lives and
    dies with the entry: short, long, pruned, merged by the hippocampus into
    a core with the pictures riding along. The folder holds files named by
    their hash and nothing else; every word about them is on the entry, and
    the folder is in the same snapshot.

    sources: where a eidetic may be taken from - folders on this box (the
    Workbench gallery where make_image saves) and URL prefixes. Nothing
    listed means nothing can be kept, and the refusal says so."""
    enabled: bool = True
    dir: str = ""                           # blank = `eidetic` beside the store
    max_bytes: int = 256 * 1024 * 1024      # one eidetic
    max_total: int = 32 * 1024 * 1024 * 1024  # the folder
    sources: list[Union[str, dict[str, Any]]] = []   # a folder, a URL prefix, or {url, bearer_token | bearer_token_env}


class OrbitConfig(BaseModel):
    """LOW CORE ORBIT (29 Oct 2026; the lifecycle drawing, 30 Oct).
    When a short-term memory is written, the store looks once at the cores
    and marks the short as ORBITING each core within max_distance (cosine
    distance on the retrieval key, the same measure recall uses). The orbit
    is a hint, not an attach: no long-term is written and nothing is
    reviewed. It does three things. In recall, a short that matches the
    question brings the cores it orbits up with it, the way a satellite does
    (routes/search). In review, the drafter and the reviewer see where a
    fragment already belongs, so an attach aimed elsewhere is questioned and
    a short orbiting nothing reads as a new-core candidate. On a supersede,
    the orbit is RE-TESTED against the replacing core and moves or breaks
    (the pull, applied to shorts); on a forget it is released; a short in
    orbit still ages out like any other, an orbit is a hint and not a
    lifeline. max_distance is the whole game: too loose and every short
    lifts something and the 20 Oct crowding walks back in; measure it in
    Probe's harness before moving it."""
    enabled: bool = True
    max_distance: float = 0.45
    max_cores: int = 3


class MemoryConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    orbit: OrbitConfig = Field(default_factory=OrbitConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    lifetimes: LifetimeConfig = Field(default_factory=LifetimeConfig)
    consolidator: ConsolidatorConfig = Field(default_factory=ConsolidatorConfig)
    tls: TlsConfig = Field(default_factory=TlsConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    eidetic: EideticConfig = Field(default_factory=EideticConfig)

    def resolved_backup_dir(self) -> Path:
        """Where snapshots go: backup.dir, or `backups` beside the store."""
        if self.backup.dir.strip():
            return Path(os.path.expanduser(self.backup.dir)).resolve()
        return self.resolved_persist_dir().parent / "backups"

    def resolved_eidetic_dir(self) -> Path:
        """Where eidetic pictures go: eidetic.dir, or `eidetic` beside the store."""
        if self.eidetic.dir.strip():
            return Path(os.path.expanduser(self.eidetic.dir)).resolve()
        return self.resolved_persist_dir().parent / "eidetic"

    def resolved_persist_dir(self) -> Path:
        """Expand ~ and return an absolute Path, creating it if needed."""
        p = Path(os.path.expanduser(self.storage.persist_dir)).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


def _apply_env_overrides(cfg: MemoryConfig) -> MemoryConfig:
    """Override config from SEREN_MEMORY_* env vars. Only the most commonly
    deployment-varied fields - we don't mirror every field, just the ones
    you'd actually want to set per-environment (ports, tokens, model URL,
    persist dir)."""
    env = os.environ
    if v := env.get("SEREN_MEMORY_PORT"):
        cfg.server.port = int(v)
    if v := env.get("SEREN_MEMORY_HOST"):
        cfg.server.host = v
    if v := env.get("SEREN_MEMORY_BEARER_TOKEN"):
        cfg.server.bearer_token = v
    if v := env.get("SEREN_MEMORY_BEARER_TOKEN_ENV"):
        cfg.server.bearer_token_env = v
    if v := env.get("SEREN_MEMORY_BEARER_TOKEN_KEYRING"):
        cfg.server.bearer_token_keyring = v
    if v := env.get("SEREN_MEMORY_PERSIST_DIR"):
        cfg.storage.persist_dir = v
    if v := env.get("SEREN_MEMORY_TRUST_SYSTEM_STORE"):
        cfg.tls.trust_system_store = v.lower() in ("1", "true", "yes", "on")
    # Update checking is cosmetic, so it gets a deploy-time off switch that
    # needs no config file - handy for a systemd unit or a locked-down box
    # that must not make outbound calls.
    if (v := os.getenv("SEREN_MEMORY_UPDATES_ENABLED")) is not None:
        cfg.updates.enabled = v.strip().lower() in ("1", "true", "yes", "on")
    return cfg


def load_config(path: Optional[str] = None) -> MemoryConfig:
    """Load config from YAML (if present) + env overrides. Missing file is
    fine - defaults + env is a valid config (that's the zero-config dev
    experience)."""
    data: dict[str, Any] = {}

    candidate = path or os.environ.get("SEREN_MEMORY_CONFIG") or "seren-memory.yaml"
    cfg_path = Path(os.path.expanduser(candidate))
    if cfg_path.is_file():
        try:
            # encoding= IS NOT OPTIONAL. Without it Python uses the LOCALE
            # codec - cp1252 on Windows - and seren-memory.yaml.sample opens
            # with a `# ═══` banner (U+2550 -> E2 95 90), so byte 0x90 raises
            # UnicodeDecodeError at position 4. Unguarded, that took the
            # service down at STARTUP: copy the sample, run on Windows, and
            # SerenMemory refuses to boot.
            with open(cfg_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except Exception as ex:  # noqa: BLE001
            # Lenient parse, matching Loci / CorpusCallosum / Margin /
            # Observatory / Lodestar / Workbench. Memory is the service the
            # others say they follow, so it should not be the one that dies
            # on a config file the rest would shrug at. LOUD, though - a
            # config that isn't being read is the expensive kind of silence.
            log.warning("could not read %s: %s — using defaults + env", cfg_path, ex)
            data = {}

    data["server"] = _shared_server_block(data.get("server"))
    cfg = MemoryConfig(**data)
    cfg = _apply_env_overrides(cfg)
    return cfg


def _shared_server_block(raw: Any) -> dict[str, Any]:
    """Normalise the yaml `server:` block through seren-meninges.

    ONE RULE FOR THE WHOLE FAMILY. The host/port fallback (loopback when the
    operator said nothing, an explicit host honoured, a null host treated as
    unset, a non-int port logged and defaulted) lives in the shared
    `ServerConfig.from_dict`. Memory keeps its own pydantic ServerConfig for
    the shape the rest of this module is built on, and feeds it the shared
    library's answer, so a fix to the rule lands here without a second copy
    of it drifting.
    """
    from dataclasses import asdict

    from seren_meninges.config import ServerConfig as SharedServer

    shared = SharedServer.from_dict(raw if isinstance(raw, dict) else {},
                                    default_port=7420)
    return asdict(shared)
