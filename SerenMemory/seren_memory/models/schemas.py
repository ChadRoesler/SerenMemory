"""
seren_memory.models.schemas
════════════════════════════════════════════════════════════════════════

The data shapes for the three memory tiers. These are the contract - both
the HTTP API and the consolidator agree on these shapes.

THE THREE TIERS (the Halls of Memory):

    ShortTerm  - working memory. ~8 day lifetime. Free read/write. This is
                 the context offloader: stash a thing, retrieve it, drop it.
                 FIFO-ish: oldest ages out unless promoted.

    NearTerm   - open loops. Future-tense intents with trigger conditions.
                 Lives until fulfilled or expired. "Let's do that tomorrow."
                 Free read/write for CREATION; consolidator handles cleanup.

    LongTerm   - consolidated knowledge. Durable. The ONLY gated tier:
                 reads are open, but writes happen exclusively through the
                 consolidator during its periodic window. No surgical edits
                 (the Lacuna Inc. boundary). Supersede, don't delete.

Each entry carries enough metadata for the consolidator to make decisions
without re-deriving everything from the content.
"""
from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def _now() -> float:
    """Wall-clock unix timestamp. Used everywhere a 'when' is needed.

    Wall clock, not monotonic, because these timestamps persist across
    process restarts and need to mean the same thing tomorrow. Monotonic
    clocks reset on reboot - useless for 'how old is this memory.'
    """
    return time.time()


def _new_id() -> str:
    """Fresh UUID4 hex string for an entry id."""
    return uuid.uuid4().hex


# -------------------------------------------------------------------------
#  Provenance - who wrote this, so the consolidator (and the person) can reason
#  about trust. A memory written by the user is a different kind of fact
#  than one the assistant inferred, which is different from one the consolidator
#  synthesized from many short-term entries.
# -------------------------------------------------------------------------
class Source(str, Enum):
    USER = "user"               # the person said this, directly
    ASSISTANT = "assistant"     # the assistant wrote this about the conversation
    CONSOLIDATOR = "consolidator"  # synthesized during consolidation
    AGENT = "agent"             # system/automation wrote it
    BRIEF = "brief"             # came from a daily brief


# -------------------------------------------------------------------------
#  ShortTerm
# -------------------------------------------------------------------------
class ShortTermEntry(BaseModel):
    """A working-memory item. Cheap to write, expected to be transient."""

    content: str = Field(..., description="The memory text itself.")
    topic: Optional[str] = Field(
        None, description="Optional topic tag. Consolidator clusters by this + similarity.")
    source: Source = Field(default=Source.ASSISTANT)
    ts: float = Field(default_factory=_now, description="When written (unix).")
    id: str = Field(default_factory=_new_id)

    # Consolidator hint: if the assistant KNOWS this matters, set it. Pinned entries
    # survive consolidation regardless of clustering. The escape hatch for
    # "this only happened once but it's important."
    pinned: bool = Field(default=False)

    # Free-form extra metadata. Chroma stores flat metadata, so this gets
    # flattened on write (see collections.py). Keep values to str/int/float/bool.
    extra: dict[str, Any] = Field(default_factory=dict)


# -------------------------------------------------------------------------
#  NearTerm - the open loops
# -------------------------------------------------------------------------
class TriggerType(str, Enum):
    """How a near-term intent knows it's time to surface."""
    TIME = "time"          # surface after trigger_value (unix ts)
    EVENT = "event"        # surface when a named event matches (e.g. "mentions:balatro")
    ALWAYS = "always"      # surface on every relevant query (a standing note)


class NearTermEntry(BaseModel):
    """A future-tense intent. 'Do X later' / 'bring up Y next time.'"""

    intent: str = Field(..., description="What should happen / be remembered.")
    topic: Optional[str] = Field(None)
    source: Source = Field(default=Source.ASSISTANT)

    trigger_type: TriggerType = Field(default=TriggerType.TIME)
    # For TIME: a unix ts after which this is 'due'.
    # For EVENT: a match string like "mentions:balatro" or "service_down:llama".
    # For ALWAYS: ignored.
    trigger_value: Optional[str] = Field(None)

    created_at: float = Field(default_factory=_now)
    # Auto-drop after this unix ts even if never fulfilled. None = no expiry
    # (the consolidator will still review long-unfulfilled intents and may
    # let them go, but it won't auto-delete on a clock).
    expires_at: Optional[float] = Field(None)

    # Set true when the intent has been ACTED ON (not merely referenced).
    # Consolidator promotes completed intents to LongTerm as a record.
    completed: bool = Field(default=False)
    completed_at: Optional[float] = Field(None)

    id: str = Field(default_factory=_new_id)
    extra: dict[str, Any] = Field(default_factory=dict)


# -------------------------------------------------------------------------
#  LongTerm - consolidated, durable, gated
# -------------------------------------------------------------------------
class LongTermEntry(BaseModel):
    """A consolidated fact. Written ONLY by the consolidator."""

    content: str = Field(..., description="The durable, consolidated statement.")
    topic: Optional[str] = Field(None)

    # How many short-term entries supported this consolidation. Higher =
    # more confident. Used as a recall-ranking multiplier so well-evidenced
    # facts outrank one-offs.
    evidence_count: int = Field(default=1)

    created_at: float = Field(default_factory=_now)
    # Bumped each time the consolidator sees fresh evidence reinforcing this.
    last_confirmed: float = Field(default_factory=_now)

    # Supersession (the non-destructive update path). When a fact changes
    # ("favorite color blue -> yellow"), the consolidator writes a NEW entry
    # and sets the old one's superseded_by to the new id. Default recall
    # filters out superseded entries; history queries can still find them.
    superseded_by: Optional[str] = Field(None)

    # A core and its surroundings (settled 23 Sept 2026). A CORE is what
    # recall returns: the durable statement with the lesson in it. A
    # SATELLITE is a supporting episode attached to a core (core_id): the
    # evidence with its date, pulled by the draft around a hit, never
    # ranked on its own. A core's own source episodes are kept under it
    # as satellites when it lands (extra.kept_episode), so the core can be
    # the retelling. A core that was replaced (supersede) becomes a satellite
    # of the core that replaced it (was_core), its own satellites move under
    # the new core as history (moved_from), and superseded_by still points
    # forward - the trail of what was wrong and what fixed it stays together.
    kind: str = Field(default="core", description='"core" | "satellite"')
    core_id: Optional[str] = Field(None, description="For a satellite: the core it supports.")
    # One episode can support two stories (22 Oct 2026): core_id stays the
    # satellite's first home, and these are the others. Every reader that asks
    # for a core's satellites sees it under each of them.
    also_core_ids: list[str] = Field(default_factory=list, description="For a satellite: other cores it also supports.")
    # The forget flag: a person's voice. It means PURGE - executed with a
    # tombstone and a cascade (MemoryStore.purge_long), by the hippocampus at
    # its next sleep or immediately for an emergency. Demotion is not this;
    # demotion is supersession, which arrives through a draft.
    forget_flag: Optional[str] = Field(None, description="Reason a purge was requested.")

    source: Source = Field(default=Source.CONSOLIDATOR)
    id: str = Field(default_factory=_new_id)
    extra: dict[str, Any] = Field(default_factory=dict)


# -------------------------------------------------------------------------
#  The draft - what a consolidation pass proposes (see seren_memory.draft).
#
#  Replaces "one draft becomes one long-term entry" with a LIST of
#  operations on long-term, each reviewed on its own by the main model.
#  SerenHippocampus writes these; Memory applies what is approved. (Called
#  a docket until 25 Sept 2026 - in Probe and the Callosum a docket is the
#  briefing packet a search returns, so here it is a draft.)
# -------------------------------------------------------------------------
class DraftOpKind(str, Enum):
    NEW_CORE = "new_core"      # a durable statement: a lesson, or just the fun
    ATTACH = "attach"          # support (the episode becomes a satellite of a core), or refine (and the core is reworded)
    SUPERSEDE = "supersede"    # replace: the old core was wrong; it becomes the new core's satellite, its trail moves too
    VERBATIM = "verbatim"      # one episode kept word for word as its own core
    RETELL = "retell"          # the core's wording becomes the retelling; the old wording hangs under it as its episode
    AGE_OUT = "age_out"        # a short-term at the end of its week, let go: archived to pruned, nothing written to long
    PROMOTE = "promote"        # a satellite recalled on its own, again and again, becomes a core; it stays shared under the core it grew under
    CHECK = "check"            # a question, not a change: does this sentence of a memory say the same as a fact, something different, or neither


# What a check is answered with (DraftOperation.check, the review's "label").
CHECK_LABELS = ("same", "different", "neither")


class OpStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"


class DraftStatus(str, Enum):
    PENDING = "pending"        # at least one operation awaits a verdict
    REVIEWED = "reviewed"      # every operation has one; approved ones are applied
    CLOSED = "closed"          # the chain has landed: the hippocampus culled it after writing to long


class DraftOperation(BaseModel):
    """One proposed change to long-term, with its own verdict."""
    index: int = Field(default=0, description="Position in the draft; set on submit.")
    kind: DraftOpKind
    content: str = Field(default="", description="The core's statement, the satellite's episode, or the verbatim text.")
    topic: Optional[str] = Field(None)
    target_core_id: Optional[str] = Field(None, description="attach / supersede: the existing core.")
    target_op: Optional[int] = Field(None, description="attach / supersede, instead of target_core_id: the index of a "
                                     "new_core operation in this same draft - the core it creates once approved.")
    target_satellite_id: Optional[str] = Field(None, description="promote: the satellite that becomes a core of its own.")
    restated_content: Optional[str] = Field(None, description="attach: new wording for the core, if the evidence changes it.")
    also_target_core_ids: list[str] = Field(default_factory=list, description="attach: other cores the same episode "
                                            "also supports; its satellite hangs under each of them.")
    contradicts: Optional[str] = Field(None, description="supersede: the sentence of the target core this proves wrong, "
                                       "quoted from it - what a replace has to show.")
    source_short_ids: list[str] = Field(default_factory=list, description="The short-terms this operation consumes (archived on approval).")
    left_short_ids: list[str] = Field(default_factory=list, description="Short-terms the operation cited but whose every "
                                      "sentence its text does not carry: they stay in short-term unless the reviewer "
                                      "names them in edited_source_short_ids.")
    evidence_count: int = Field(default=1)
    rationale: Optional[str] = Field(None, description="The small model's why - shown to the reviewer.")
    redraft_of: Optional[int] = Field(None, description="On a redraft: the index of the denied operation in the previous "
                                      "attempt that this one replaces - how a reviewer sees every version of it.")
    check: Optional[dict[str, Any]] = Field(None, description="check: what is set against what. memory_id (the "
                                            "short-term or the live core whose sentence `content` is; `tier` says "
                                            "which, set on submit), store / project / key / fact_id "
                                            "(the fact, in the store that keeps it), value (the fact as it read), "
                                            "newer ('memory' or 'fact': which of the two is the later word), guess (the "
                                            "small model's label, when there is a model), part (the asker's own mark "
                                            "for the words it asked about, so other words of the same memory are "
                                            "another question), and after review: label, label_from ('guess' when a "
                                            "bare approval took it), basis (what the reviewer said the label rests "
                                            "on, when said), held (a short-term) and marked (a core).")
    # review
    status: OpStatus = Field(default=OpStatus.PENDING)
    critique: Optional[str] = Field(None, description="On deny: what to fix.")
    note: Optional[str] = Field(None)
    edited_content: Optional[str] = Field(None, description="On a terminal draft only: the reviewer's revision, applied instead of content.")
    review_edits: dict[str, Any] = Field(default_factory=dict, description="What the reviewer changed on approval "
                                         "(kind, target, restate, sources): the drafted values, kept for the audit.")
    long_term_id: Optional[str] = Field(None, description="What this operation became or touched.")
    linked_satellite_ids: list[str] = Field(default_factory=list, description="Existing satellites the reviewer "
                                            "also hung under this operation's core on approval (link_satellite_ids).")
    reviewed_at: Optional[float] = Field(None)


class Draft(BaseModel):
    """A consolidation pass's proposals, reviewed per operation."""
    id: str = Field(default_factory=_new_id)
    summary: str = Field(default="", description="What this draft is about - the embedded text and the viewer's line.")
    operations: list[DraftOperation] = Field(default_factory=list)
    # chain: a denied operation comes back as a new draft with the same
    # cluster_id, attempt+1; terminal=true on the last permitted attempt,
    # which is the only time an approval may carry edited_content.
    cluster_id: Optional[str] = Field(None)
    attempt: int = Field(default=1)
    terminal: bool = Field(default=False)
    previous_draft_ids: list[str] = Field(default_factory=list)
    brief_id_used: Optional[str] = Field(None)
    created_at: float = Field(default_factory=_now)
    reviewed_at: Optional[float] = Field(None)
    status: DraftStatus = Field(default=DraftStatus.PENDING)
    source: Source = Field(default=Source.CONSOLIDATOR)
    extra: dict[str, Any] = Field(default_factory=dict)


class DailyBrief(BaseModel):
    """Main model's end-of-cycle summary. Steers consolidation."""

    # Free-text summary of the period. The consolidator reads this for
    # 'what to look for' in short-term.
    summary: str = Field(...)

    # Intents the main model marked as completed this cycle. The
    # consolidator promotes these from NearTerm to LongTerm.
    completed_intents: list[str] = Field(default_factory=list)

    # Topics/phrases the main model flags as worth promoting. The
    # consolidator weights short-term entries matching these higher.
    promote_hints: list[str] = Field(default_factory=list)

    # Topics the main model flags as noise (don't promote even if frequent).
    noise_hints: list[str] = Field(default_factory=list)

    created_at: float = Field(default_factory=_now)
    id: str = Field(default_factory=_new_id)


# -------------------------------------------------------------------------
#  Unified search - query across all three tiers, ranked.
# -------------------------------------------------------------------------
class EideticCreate(BaseModel):
    """Input shape for POST /memory/{id}/eidetic: where the picture is now
    (a path under eidetic.sources, or a URL under one of its prefixes) and
    a line about it. The row it becomes rides on the entry's metadata under
    `eidetic`: {digest, bytes, mime, caption, source, kept_at, file}."""
    source: str
    caption: Optional[str] = None


class SearchRequest(BaseModel):
    query: str
    # le was 50 until 24 Nov 2026. A reader that packs a PAGE (the Corpus
    # Callosum's budget_tokens) wants candidates by the token, not by the row:
    # a 4,000-token page asks for 250 and was handed 50. The default is
    # unchanged, and a caller that knew the old ceiling still asks under it.
    n_results: int = Field(default=5, ge=1, le=200)
    # Which tiers to search. Default all three.
    include_short: bool = True
    include_near: bool = True
    include_long: bool = True
    # Filter out superseded long-term entries (the usual case). Set false
    # for "what did they USED to think" history queries.
    include_superseded: bool = False
    # Satellites are the surroundings, not the answer: off unless asked.
    include_satellites: bool = False
    # Bring a core hit's surroundings along inline: its most recent satellites
    # and the core it superseded. The counts ride on every core hit regardless.
    with_surroundings: bool = False
    # How many satellites ride inline per core, and which. "recent" (the
    # default, and what every Memory before 24 Nov 2026 did): the newest, with
    # the episode the core was found through moved to the front. "match": the
    # episodes that matched THIS question first, nearest first, each carrying
    # its raw_distance, then the newest to fill. Any other word reads as
    # "recent", so a caller from the future never gets a 422 for a mode this
    # Memory has not learned.
    surroundings_n: int = Field(default=3, ge=0, le=50)
    surroundings_by: str = "recent"
    # Whether this search counts in the recall ledger (17 Dec 2026). Every search
    # counted until then, the hippocampus's own while drafting included, and the
    # ledger is what proposes promoting a satellite: a machine's lookups were being
    # read as the inhabitant recalling things. False for a caller that is looking
    # something up for its own work and not remembering.
    count: bool = True


class SearchHit(BaseModel):
    tier: str                      # "short" | "near" | "long"
    content: str
    topic: Optional[str]
    score: float                   # final ranked score (higher = more relevant)
    raw_distance: float            # cosine distance from chroma (lower = closer)
    id: str
    metadata: dict[str, Any]
    # A core's surroundings, so a hit says there is a story behind it instead
    # of hiding it: {"satellites": n, "latest_satellite_at": ts|None,
    # "supersedes": id|None, "superseded_by": id|None} on every long-tier core,
    # plus "recent": [{id, content, created_at}] (newest first, a few; with
    # surroundings_by "match", best match first and a raw_distance on every
    # row, None where the episode did not match) and "supersedes_entry" when
    # the search asked with_surroundings.
    surroundings: Optional[dict[str, Any]] = None
    # When a core is in the packet because one of its SATELLITES matched the
    # query (a core is as near as its nearest episode): that satellite - id,
    # content, created_at, raw_distance - so the hit says why it is here.
    matched_via: Optional[dict[str, Any]] = None


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
    searched_tiers: list[str]


# -------------------------------------------------------------------------
#  Topic recall - the ASSOCIATION edge. Retrieve entries TAGGED with a topic,
#  by tag match (a name spelled two ways counts), NOT vector similarity. Surfaces the entry that shares a
#  topic with what you're asking about even when its wording put it far away in
#  vector space (the scar phrased in failure-language). See
#  MemoryStore.query_by_topic.
# -------------------------------------------------------------------------
class TopicSearchRequest(BaseModel):
    topics: list[str] = Field(
        ..., description="Tags to match (any-of), case-insensitive. A tag spelled another "
                         "way counts unless spelling is \"exact\".")
    n_results: int = Field(default=5, ge=1, le=50)
    include_short: bool = True
    include_near: bool = True
    include_long: bool = True
    include_superseded: bool = False
    # Satellites are the surroundings, not the answer: off unless asked.
    include_satellites: bool = False
    # Entry ids to omit - e.g. the vector hits a caller already has, so an edge
    # join after a /search returns only genuinely NEW context, not duplicates.
    exclude_ids: list[str] = Field(default_factory=list)
    # The question being asked, when there is one: the tags still decide who is
    # in, and the question orders them (nearest first, then tier, then date).
    # Left out, the order is what it always was: most shared tags, then newest.
    query: Optional[str] = None
    # How the tagged entries are ranked when a question came along: "count" (most
    # shared tags, then nearest: what shipped) or "rarity" (the tags weighed by
    # how rare each is, times nearness). Anything else reads as "count".
    order: str = "count"
    # What counts as carrying a tag: "tolerant" (the tag, or the same name spelled
    # another way: licence / license, a plural; see seren_memory.tag_names) or
    # "exact" (the tag itself, what shipped through 5.8). Anything else is tolerant.
    spelling: str = "tolerant"


class TopicHit(BaseModel):
    tier: str                      # "short" | "near" | "long"
    content: str
    topic: Optional[str]
    matched_topics: list[str]      # which requested tags this entry carries
    overlap: int                   # how many requested tags matched (association strength)
    matched_as: Optional[dict[str, str]] = None   # a requested tag -> the tag it carries, when spelled another way
    raw_distance: Optional[float] = None   # cosine distance to the question, when one was given
    strength: Optional[float] = None       # the matched tags weighed by how rare each is here, when a question was given
    id: str
    metadata: dict[str, Any]


class TopicSearchResponse(BaseModel):
    topics: list[str]
    hits: list[TopicHit]
    searched_tiers: list[str]
